"""Regresion del append-only de `events` en la base (ADR-010).

Aplica el SQL real de la migracion `20261221_0003` sobre un Postgres de
testcontainers y comprueba, con un rol de aplicacion NO dueno y tambien con
el dueño, que UPDATE, DELETE y TRUNCATE sobre `events` fallan, mientras que
INSERT y el UPDATE de `episodes` (marca `integrity_compromised`, rotacion de
`student_pseudonym`) siguen funcionando.

Requiere Docker. Skip automatico si no esta disponible.
"""

from __future__ import annotations

import importlib.util
import itertools
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from .conftest import requires_docker

pytestmark = [pytest.mark.integration, requires_docker]

_MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic"
    / "versions"
    / "20261221_0003_events_append_only.py"
)

_SEQ = itertools.count()

_EVENT_INSERT = text(
    """
    INSERT INTO events (event_uuid, tenant_id, episode_id, seq, event_type, ts,
        payload, self_hash, chain_hash, prev_chain_hash, prompt_system_hash,
        prompt_system_version, classifier_config_hash, persisted_at)
    VALUES (:u, :t, :e, :q, 'episodio_abierto', now(), '{}'::jsonb, :h, :h, :h,
        :h, 'v1', :h, now())
    """
)


def _migracion():
    spec = importlib.util.spec_from_file_location("migracion_events_append_only", _MIGRATION)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def entorno(pg_container):
    """Schema creado por un dueño con la migracion aplicada + rol de runtime."""
    from ctr_service.models import Base

    admin_url = pg_container.get_connection_url()
    admin = create_engine(admin_url, future=True)
    mig = _migracion()
    with admin.begin() as conn:
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        conn.execute(text("CREATE ROLE ctr_owner_t NOLOGIN"))
        conn.execute(
            text(
                "CREATE ROLE ctr_app_t LOGIN PASSWORD 'ctr_app_t' NOSUPERUSER "
                "NOBYPASSRLS NOCREATEDB NOCREATEROLE"
            )
        )
        conn.execute(text("GRANT ALL ON SCHEMA public TO ctr_owner_t"))
        conn.execute(text("GRANT USAGE ON SCHEMA public TO ctr_app_t"))
        Base.metadata.create_all(conn)
        for tabla in ("episodes", "events", "dead_letters"):
            conn.execute(text(f"ALTER TABLE {tabla} OWNER TO ctr_owner_t"))
        conn.execute(text(mig.CREATE_FUNCTION_SQL))
        conn.execute(text(mig.CREATE_ROW_TRIGGER_SQL))
        conn.execute(text(mig.CREATE_TRUNCATE_TRIGGER_SQL))
        conn.execute(text("GRANT SELECT, INSERT ON events, dead_letters TO ctr_app_t"))
        conn.execute(text("GRANT SELECT, INSERT, UPDATE ON episodes TO ctr_app_t"))
        conn.execute(text("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ctr_app_t"))

    tenant, episodio = uuid4(), uuid4()
    with admin.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO episodes (id, tenant_id, comision_id, student_pseudonym,
                    problema_id, prompt_system_hash, prompt_system_version,
                    classifier_config_hash, curso_config_hash, estado, opened_at,
                    events_count, last_chain_hash, integrity_compromised, meta)
                VALUES (:e, :t, :c, :s, :p, :h, 'v1', :h, :h, 'open', now(), 0, :h,
                    false, '{}'::jsonb)
                """
            ),
            {"e": episodio, "t": tenant, "c": uuid4(), "s": uuid4(), "p": uuid4(), "h": "a" * 64},
        )

    app_url = admin_url.replace("test:test@", "ctr_app_t:ctr_app_t@")
    app = create_engine(app_url, future=True)
    yield {"admin": admin, "app": app, "tenant": tenant, "episodio": episodio}
    app.dispose()
    admin.dispose()


def _insertar_evento(engine, entorno) -> None:
    with engine.begin() as conn:
        conn.execute(
            _EVENT_INSERT,
            {
                "u": uuid4(),
                "t": entorno["tenant"],
                "e": entorno["episodio"],
                "q": next(_SEQ),
                "h": "b" * 64,
            },
        )


def test_insert_en_events_sigue_funcionando(entorno) -> None:
    _insertar_evento(entorno["app"], entorno)


@pytest.mark.parametrize(
    "sentencia",
    [
        "UPDATE events SET payload = '{\"x\": 1}'::jsonb",
        "DELETE FROM events",
        "TRUNCATE events",
    ],
)
@pytest.mark.parametrize("quien", ["app", "admin"])
def test_events_rechaza_update_delete_truncate(entorno, sentencia, quien) -> None:
    """El rol de aplicacion y tambien el dueño/superusuario quedan bloqueados."""
    _insertar_evento(entorno["admin"], entorno)
    with pytest.raises(DBAPIError) as exc, entorno[quien].begin() as conn:
        conn.execute(text(sentencia))
    # Para el rol de app puede fallar antes por privilegios; en ambos casos
    # el mensaje es de permiso insuficiente y la fila sigue intacta.
    assert "insufficient" in str(exc.value).lower() or "permission denied" in str(exc.value).lower()
    with entorno["admin"].connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM events")).scalar_one() >= 1


def test_trigger_bloquea_aunque_el_rol_tenga_privilegios(entorno) -> None:
    """Con UPDATE/DELETE concedidos, el trigger sigue frenando (el GRANT no alcanza)."""
    with entorno["admin"].begin() as conn:
        conn.execute(text("GRANT UPDATE, DELETE, TRUNCATE ON events TO ctr_app_t"))
    try:
        for sentencia in ("UPDATE events SET seq = seq", "DELETE FROM events", "TRUNCATE events"):
            with pytest.raises(DBAPIError) as exc, entorno["app"].begin() as conn:
                conn.execute(text(sentencia))
            assert "append-only" in str(exc.value)
    finally:
        with entorno["admin"].begin() as conn:
            conn.execute(text("REVOKE UPDATE, DELETE, TRUNCATE ON events FROM ctr_app_t"))


def test_episodes_sigue_permitiendo_update_de_la_marca_y_el_pseudonimo(entorno) -> None:
    with entorno["app"].begin() as conn:
        res = conn.execute(
            text(
                "UPDATE episodes SET integrity_compromised = true, events_count = 1, "
                "student_pseudonym = :s WHERE id = :e"
            ),
            {"s": uuid4(), "e": entorno["episodio"]},
        )
        assert res.rowcount == 1


def test_episodes_no_se_puede_borrar_con_el_rol_de_app(entorno) -> None:
    with pytest.raises(DBAPIError), entorno["app"].begin() as conn:
        conn.execute(text("DELETE FROM episodes"))
