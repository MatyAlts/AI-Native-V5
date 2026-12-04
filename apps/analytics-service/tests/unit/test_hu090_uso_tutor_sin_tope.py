"""Aceptación HU-090 · «Uso del tutor» cuenta toda la comisión, sin el tope de 50.

Escrita por el orquestador ANTES de construir; el constructor no la modifica.

Contexto (hallazgo de la corrida 08, 03/12/2026, verificado en el código): la
vista docente «Uso del tutor» tiene dos pestañas, «Manipulación del tutor»
(`GET /api/v1/analytics/cohort/{comision_id}/adversarial-events`) y
«Distracción y trampa» (`GET .../cohort/{comision_id}/integrity-events`). Las
dos calculan el total, los conteos por categoría o tipo, el riesgo
(severidad), «alumnos con más intentos» y el porcentaje que concentra un
alumno sobre los ÚLTIMOS 50 eventos, no sobre toda la comisión:
`RealLongitudinalDataSource.list_adversarial_events_by_comision` y
`list_integrity_events_by_comision` cortan con `out[:limit_recent]`
(`limit_recent=50`) y después se cuenta `len(events)`. Con 51 eventos el
primero ya quedaba afuera. El porcentaje de la pantalla
(`CohortAdversarialView.tsx`) sale de `top.n_events / n_events_total`, así que
alcanza con que el backend devuelva los números bien.

Las pruebas van contra los endpoints, con una base SQLite real sembrada (no
mocks del datasource): así juzgan el comportamiento y no cómo se cuenta.

DISEÑO PEDIDO
- Los dos endpoints conservan su ruta y su forma de respuesta
  (`CohortAdversarialEventsOut`, `CohortIntegrityEventsOut`); no se suman ni
  se sacan claves.
- `n_events_total`, `counts_by_category`, `counts_by_severity`,
  `counts_by_type`, `counts_by_student` y `top_students_by_n_events` se
  calculan sobre TODOS los eventos de la comisión (y del lenguaje, si viene
  `language`). `languages_present` también se declara sobre todos.
- Sólo `recent_events` se limita: como mucho 50, los más recientes primero.
- Preferido (no lo fija esta prueba, para no atarla a la implementación):
  contar en la base con `COUNT(*) ... GROUP BY` (categoría, severidad,
  alumno, tipo) y traer sólo los 50 recientes con `ORDER BY ts DESC LIMIT
  50`, en vez de traer todos los eventos a memoria.
- El filtro por tenant y por comisión sigue siendo aplicativo además de RLS
  (las pruebas corren sin RLS, en SQLite).

Criterios
C01  Con 120 eventos adversos en una comisión, `n_events_total` es 120 y los
     conteos por categoría (y por severidad) suman 120, con los valores exactos.
C02  «Alumnos con más intentos» y el porcentaje que concentra un alumno se
     calculan sobre los 120: el alumno con 70 eventos (todos viejos) encabeza
     la lista con 70 y concentra 70/120.
C03  Integridad (cambio de pestaña, copiar, pegar): totales, conteos por tipo
     y por alumno sobre los 120.
C04  `recent_events` sigue limitado a 50, ordenado del más reciente al más
     viejo, y son exactamente los 50 más nuevos. En las dos pestañas.
C05  Con `language=java` los totales cuentan sólo los episodios Java (todos,
     no los recientes); sin filtro, `languages_present` declara también el
     lenguaje de episodios que sólo tienen eventos viejos.
N01  Eventos de otra comisión del mismo tenant, o de la misma comisión en otro
     tenant, no se cuentan. En las dos pestañas.
N02  Una comisión sin eventos (con episodios o sin ellos) responde 200 con
     totales en 0, severidad 1..5 en 0 y listas vacías: sin división por cero.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import NullPool


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(element, compiler, **kw):
    return "JSON"


TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
OTRO_TENANT = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
USER = "11111111-1111-1111-1111-111111111111"
HEADERS = {"X-Tenant-Id": str(TENANT), "X-User-Id": USER}
BASE_TS = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)
LIMITE_RECIENTES = 50


# ── Siembra ──────────────────────────────────────────────────────────


class _Siembra:
    """Arma episodios y eventos con ids, seq y ts controlados."""

    def __init__(self) -> None:
        self.episodios: list[dict] = []
        self.eventos: list[dict] = []
        self._seq: dict[UUID, int] = {}

    def episodio(self, comision: UUID, alumno: UUID, language: str, tenant: UUID = TENANT) -> UUID:
        ep = uuid4()
        self.episodios.append(
            {"id": ep, "tenant_id": tenant, "comision_id": comision, "student_pseudonym": alumno}
        )
        # Evento de apertura con el lenguaje (lo lee `resolve_episode_languages`).
        # Va antes que todo lo demás en el tiempo.
        self.evento(ep, "episodio_abierto", {"language": language}, minuto=-10_000, tenant=tenant)
        return ep

    def evento(
        self, ep: UUID, event_type: str, payload: dict, minuto: int, tenant: UUID = TENANT
    ) -> datetime:
        seq = self._seq.get(ep, 0)
        self._seq[ep] = seq + 1
        ts = BASE_TS + timedelta(minutes=minuto)
        self.eventos.append(
            {
                "episode_id": ep,
                "tenant_id": tenant,
                "seq": seq,
                "event_type": event_type,
                "payload": payload,
                "ts": ts,
            }
        )
        return ts


async def _crear_y_sembrar(ctr_url: str, cls_url: str, siembra: _Siembra) -> None:
    from classifier_service.models import Base as ClsBase
    from ctr_service.models import Base as CtrBase
    from ctr_service.models import Episode, Event

    ctr = create_async_engine(ctr_url, poolclass=NullPool)
    cls = create_async_engine(cls_url, poolclass=NullPool)
    async with ctr.begin() as conn:
        await conn.run_sync(CtrBase.metadata.create_all)
    async with cls.begin() as conn:
        await conn.run_sync(ClsBase.metadata.create_all)

    async with async_sessionmaker(ctr, expire_on_commit=False)() as s:
        for e in siembra.episodios:
            s.add(
                Episode(
                    id=e["id"],
                    tenant_id=e["tenant_id"],
                    comision_id=e["comision_id"],
                    student_pseudonym=e["student_pseudonym"],
                    problema_id=uuid4(),
                    opened_at=BASE_TS - timedelta(days=30),
                    prompt_system_hash="p" * 64,
                    prompt_system_version="v1.0.0",
                    classifier_config_hash="c" * 64,
                    curso_config_hash="d" * 64,
                    events_count=0,
                    last_chain_hash="0" * 64,
                )
            )
        await s.flush()
        for i, ev in enumerate(siembra.eventos, start=1):
            s.add(
                Event(
                    id=i,
                    event_uuid=uuid4(),
                    episode_id=ev["episode_id"],
                    tenant_id=ev["tenant_id"],
                    seq=ev["seq"],
                    event_type=ev["event_type"],
                    ts=ev["ts"],
                    payload=ev["payload"],
                    self_hash="a" * 64,
                    chain_hash="b" * 64,
                    prev_chain_hash="0" * 64,
                    prompt_system_hash="p" * 64,
                    prompt_system_version="v1.0.0",
                    classifier_config_hash="c" * 64,
                )
            )
        await s.commit()
    await ctr.dispose()
    await cls.dispose()


@pytest.fixture
def levantar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Devuelve una función que siembra la base y deja el endpoint en modo real
    apuntando a SQLite. RLS (`SET LOCAL`) no existe en SQLite: se neutraliza y
    el aislamiento queda a cargo del filtro aplicativo, que es lo que se prueba."""
    import platform_ops
    from analytics_service.routes import analytics as mod
    from analytics_service.services import export as export_mod

    engines: list[AsyncEngine] = []

    def _levantar(siembra: _Siembra) -> TestClient:
        ctr_url = f"sqlite+aiosqlite:///{tmp_path / 'ctr.db'}"
        cls_url = f"sqlite+aiosqlite:///{tmp_path / 'cls.db'}"
        asyncio.run(_crear_y_sembrar(ctr_url, cls_url, siembra))
        ctr = create_async_engine(ctr_url, poolclass=NullPool)
        cls = create_async_engine(cls_url, poolclass=NullPool)
        engines.extend([ctr, cls])

        async def _sin_rls(session, tenant_id) -> None:
            return None

        monkeypatch.setattr(export_mod, "_real_data_source_enabled", lambda: True)
        monkeypatch.setattr(mod, "get_ctr_engine", lambda: ctr)
        monkeypatch.setattr(mod, "get_classifier_engine", lambda: cls)
        monkeypatch.setattr(platform_ops, "set_tenant_rls", _sin_rls)
        return TestClient(mod_app())

    yield _levantar


def mod_app():
    from analytics_service.main import app

    return app


def _ts(valor: str) -> datetime:
    """Lee el `ts` de la respuesta. SQLite devuelve fechas sin zona (en Postgres
    viene con `Z`): se interpretan como UTC para comparar con la siembra."""
    d = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _adv(comision: UUID, query: str = "") -> str:
    return f"/api/v1/analytics/cohort/{comision}/adversarial-events{query}"


def _int(comision: UUID) -> str:
    return f"/api/v1/analytics/cohort/{comision}/integrity-events"


# ── Escenario de 120 eventos adversos ────────────────────────────────
#
# Alumno PESADO: 70 eventos, los 70 MÁS VIEJOS (minutos 0..69), en un
# episodio Java, categoría `jailbreak_indirect`, severidad 4.
# Alumnos LIVIANOS (5): 10 eventos cada uno, los 50 MÁS NUEVOS (minutos
# 100..149), en episodios Python, categoría `prompt_injection`, severidad 2.
# Con el tope viejo, el PESADO desaparece entero de los números.

PESADO = UUID("0000000a-0000-0000-0000-000000000001")
LIVIANOS = [UUID(f"0000000b-0000-0000-0000-00000000000{i}") for i in range(1, 6)]


def _escenario_adversos(comision: UUID) -> tuple[_Siembra, list[datetime]]:
    s = _Siembra()
    ts_todos: list[datetime] = []
    ep_pesado = s.episodio(comision, PESADO, "java")
    for m in range(70):
        ts_todos.append(
            s.evento(
                ep_pesado,
                "intento_adverso_detectado",
                {"category": "jailbreak_indirect", "severity": 4, "pattern_id": "p-j"},
                minuto=m,
            )
        )
    minuto = 100
    for alumno in LIVIANOS:
        ep = s.episodio(comision, alumno, "python")
        for _ in range(10):
            ts_todos.append(
                s.evento(
                    ep,
                    "intento_adverso_detectado",
                    {"category": "prompt_injection", "severity": 2, "pattern_id": "p-i"},
                    minuto=minuto,
                )
            )
            minuto += 1
    return s, ts_todos


def _ruido_ajeno(s: _Siembra, comision: UUID, event_type: str, payload: dict) -> None:
    """N01: 30 eventos de otra comisión del mismo tenant y 30 de la MISMA
    comisión en otro tenant, todos más nuevos que cualquier evento propio
    (si se colaran, también ocuparían los recientes)."""
    otra = uuid4()
    intruso = UUID("0000000c-0000-0000-0000-000000000001")
    ep_otra = s.episodio(otra, intruso, "python")
    ep_tenant = s.episodio(comision, intruso, "python", tenant=OTRO_TENANT)
    for k in range(30):
        s.evento(ep_otra, event_type, payload, minuto=1000 + k)
        s.evento(ep_tenant, event_type, payload, minuto=2000 + k, tenant=OTRO_TENANT)


# ── C01 · C02 ────────────────────────────────────────────────────────


def test_c01_total_y_conteos_por_categoria_sobre_los_120(levantar) -> None:
    comision = uuid4()
    s, _ = _escenario_adversos(comision)
    with levantar(s) as client:
        r = client.get(_adv(comision), headers=HEADERS)
    assert r.status_code == 200, r.text
    data = r.json()

    assert data["n_events_total"] == 120
    assert data["counts_by_category"] == {"jailbreak_indirect": 70, "prompt_injection": 50}
    assert sum(data["counts_by_category"].values()) == 120
    assert data["counts_by_severity"] == {"1": 0, "2": 50, "3": 0, "4": 70, "5": 0}


def test_c02_alumnos_con_mas_intentos_y_porcentaje_sobre_los_120(levantar) -> None:
    comision = uuid4()
    s, _ = _escenario_adversos(comision)
    with levantar(s) as client:
        data = client.get(_adv(comision), headers=HEADERS).json()

    esperado = {str(PESADO): 70} | {str(a): 10 for a in LIVIANOS}
    assert data["counts_by_student"] == esperado

    top = data["top_students_by_n_events"]
    assert top[0] == {"student_pseudonym": str(PESADO), "n_events": 70}
    assert len(top) == 6
    assert sum(t["n_events"] for t in top) == 120
    # Lo que muestra la pantalla: «Un alumno concentra el 58% de los intentos».
    assert round(top[0]["n_events"] / data["n_events_total"] * 100) == 58


# ── C04 (adversos) ───────────────────────────────────────────────────


def test_c04_ultimos_intentos_limitados_a_50_y_los_mas_nuevos_primero(levantar) -> None:
    comision = uuid4()
    s, ts_todos = _escenario_adversos(comision)
    with levantar(s) as client:
        data = client.get(_adv(comision), headers=HEADERS).json()

    recientes = data["recent_events"]
    assert len(recientes) == LIMITE_RECIENTES
    ts = [_ts(e["ts"]) for e in recientes]
    assert ts == sorted(ts, reverse=True), "los recientes no vienen del más nuevo al más viejo"
    assert set(ts) == set(sorted(ts_todos, reverse=True)[:LIMITE_RECIENTES])
    # Y los números de arriba igual son de los 120 (el tope es sólo de la lista).
    assert data["n_events_total"] == 120


# ── C05 · lenguaje ───────────────────────────────────────────────────


def test_c05_filtro_de_lenguaje_y_declaracion_sobre_todos_los_eventos(levantar) -> None:
    comision = uuid4()
    s, _ = _escenario_adversos(comision)
    with levantar(s) as client:
        sin_filtro = client.get(_adv(comision), headers=HEADERS).json()
        java = client.get(_adv(comision, "?language=java"), headers=HEADERS).json()

    # El episodio Java sólo tiene eventos viejos: igual se declara.
    assert sin_filtro["languages_present"] == ["java", "python"]

    assert java["n_events_total"] == 70
    assert java["counts_by_category"] == {"jailbreak_indirect": 70}
    assert java["counts_by_student"] == {str(PESADO): 70}
    assert java["languages_present"] == ["java"]
    assert len(java["recent_events"]) == LIMITE_RECIENTES


# ── N01 (adversos) ───────────────────────────────────────────────────


def test_n01_adversos_de_otra_comision_u_otro_tenant_no_se_cuentan(levantar) -> None:
    comision = uuid4()
    s, ts_todos = _escenario_adversos(comision)
    _ruido_ajeno(
        s,
        comision,
        "intento_adverso_detectado",
        {"category": "ajeno", "severity": 5, "pattern_id": "p-x"},
    )
    with levantar(s) as client:
        data = client.get(_adv(comision), headers=HEADERS).json()

    assert data["n_events_total"] == 120
    assert "ajeno" not in data["counts_by_category"]
    assert data["counts_by_severity"]["5"] == 0
    assert "0000000c-0000-0000-0000-000000000001" not in data["counts_by_student"]
    ts = {_ts(e["ts"]) for e in data["recent_events"]}
    assert ts == set(sorted(ts_todos, reverse=True)[:LIMITE_RECIENTES])


# ── Integridad: C03 · C04 · N01 ──────────────────────────────────────
#
# PESADO: 70 eventos, los más viejos: 40 `pestana_perdida` + 30
# `pestana_recuperada`. LIVIANOS: 10 cada uno, los más nuevos: 5
# `copia_intentada` + 5 `pega_intentada`.


def _escenario_integridad(comision: UUID) -> tuple[_Siembra, list[datetime]]:
    s = _Siembra()
    ts_todos: list[datetime] = []
    ep = s.episodio(comision, PESADO, "python")
    for m in range(70):
        tipo = "pestana_perdida" if m < 40 else "pestana_recuperada"
        ts_todos.append(s.evento(ep, tipo, {"duracion_ms": 1000}, minuto=m))
    minuto = 100
    for alumno in LIVIANOS:
        ep_l = s.episodio(comision, alumno, "python")
        for k in range(10):
            tipo = "copia_intentada" if k < 5 else "pega_intentada"
            ts_todos.append(s.evento(ep_l, tipo, {"longitud": 12}, minuto=minuto))
            minuto += 1
    return s, ts_todos


def test_c03_integridad_totales_por_tipo_y_por_alumno_sobre_los_120(levantar) -> None:
    comision = uuid4()
    s, _ = _escenario_integridad(comision)
    with levantar(s) as client:
        r = client.get(_int(comision), headers=HEADERS)
    assert r.status_code == 200, r.text
    data = r.json()

    assert data["n_events_total"] == 120
    assert data["counts_by_type"] == {
        "pestana_perdida": 40,
        "pestana_recuperada": 30,
        "copia_intentada": 25,
        "pega_intentada": 25,
    }
    assert data["counts_by_student"] == {str(PESADO): 70} | {str(a): 10 for a in LIVIANOS}
    assert data["top_students_by_n_events"][0] == {
        "student_pseudonym": str(PESADO),
        "n_events": 70,
    }


def test_c04_integridad_recientes_limitados_a_50_los_mas_nuevos_primero(levantar) -> None:
    comision = uuid4()
    s, ts_todos = _escenario_integridad(comision)
    with levantar(s) as client:
        data = client.get(_int(comision), headers=HEADERS).json()

    recientes = data["recent_events"]
    assert len(recientes) == LIMITE_RECIENTES
    ts = [_ts(e["ts"]) for e in recientes]
    assert ts == sorted(ts, reverse=True)
    assert set(ts) == set(sorted(ts_todos, reverse=True)[:LIMITE_RECIENTES])
    assert data["n_events_total"] == 120


def test_n01_integridad_de_otra_comision_u_otro_tenant_no_se_cuenta(levantar) -> None:
    comision = uuid4()
    s, _ = _escenario_integridad(comision)
    _ruido_ajeno(s, comision, "pega_intentada", {"longitud": 99})
    with levantar(s) as client:
        data = client.get(_int(comision), headers=HEADERS).json()

    assert data["n_events_total"] == 120
    assert data["counts_by_type"]["pega_intentada"] == 25
    assert "0000000c-0000-0000-0000-000000000001" not in data["counts_by_student"]


# ── N02 · cero eventos ───────────────────────────────────────────────


def test_n02_comision_sin_eventos_da_ceros_sin_romper(levantar) -> None:
    con_episodio = uuid4()
    vacia = uuid4()
    s = _Siembra()
    s.episodio(con_episodio, PESADO, "python")  # episodio sin eventos adversos
    # Ruido ajeno para que «0» no salga de una base vacía.
    _ruido_ajeno(s, uuid4(), "intento_adverso_detectado", {"category": "ajeno", "severity": 3})
    with levantar(s) as client:
        for comision in (con_episodio, vacia):
            r = client.get(_adv(comision), headers=HEADERS)
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["n_events_total"] == 0
            assert d["counts_by_category"] == {}
            assert d["counts_by_severity"] == {"1": 0, "2": 0, "3": 0, "4": 0, "5": 0}
            assert d["counts_by_student"] == {}
            assert d["top_students_by_n_events"] == []
            assert d["recent_events"] == []

            ri = client.get(_int(comision), headers=HEADERS)
            assert ri.status_code == 200, ri.text
            di = ri.json()
            assert di["n_events_total"] == 0
            assert di["counts_by_type"] == {}
            assert di["counts_by_student"] == {}
            assert di["top_students_by_n_events"] == []
            assert di["recent_events"] == []
