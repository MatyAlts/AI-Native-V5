"""El lock por episodio contra Postgres de verdad (ANV5-AI-007).

`test_lock_por_episodio.py` prueba la lógica con un engine falso. Esto prueba
lo que un doble no puede: que `pg_try_advisory_lock` serializa entre sesiones,
que el lock sobrevive al commit, que la conexión que lo retiene queda ociosa
(no dentro de una transacción) y que se libera al salir.

No necesita tablas, solo una conexión a `classifier_db`: por eso vive en
`tests/unit/`, que es lo que corre el CI (con Postgres en 127.0.0.1:5432 y
`classifier_user` creado por `init-dbs.sql`). Sin Postgres se saltea en local
y FALLA en el CI: un salteo silencioso ahí dejaría el lock sin probar.
"""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from classifier_service import db as db_module
from classifier_service.config import settings
from classifier_service.services.lock_episodio import clave_de_lock

# La función real: `tests/conftest.py` reemplaza el atributo del módulo.
from classifier_service.services.lock_episodio import lock_de_episodio as lock_real
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

DB_URL = os.environ.get(
    "CLASSIFIER_TEST_DB_URL",
    "postgresql+asyncpg://classifier_user:classifier_pass@127.0.0.1:5432/classifier_db",
)
TENANT = UUID("00000000-0000-0000-0000-000000000001")
CONEXIONES = 3


def _hay_postgres() -> bool:
    partes = urlsplit(DB_URL)
    try:
        with socket.create_connection((partes.hostname, partes.port or 5432), timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture
async def otra_sesion(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncEngine]:
    """Apunta el pool de locks a la base de pruebas y entrega un engine aparte
    (otra sesión de Postgres) para mirar los locks desde afuera."""
    if not _hay_postgres():
        donde = urlsplit(DB_URL).netloc.split("@")[-1]
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail(f"Sin Postgres en {donde}: el lock por episodio quedaría sin probar.")
        pytest.skip(f"Postgres de pruebas no disponible en {donde}")
    monkeypatch.setattr(settings, "classifier_db_url", DB_URL)
    monkeypatch.setattr(settings, "clasificacion_lock_conexiones", CONEXIONES)
    monkeypatch.setattr(db_module, "_lock_engine", None)
    testigo = create_async_engine(DB_URL)
    try:
        yield testigo
    finally:
        await testigo.dispose()
        if db_module._lock_engine is not None:
            await db_module._lock_engine.dispose()


async def _libre(testigo: AsyncEngine, clave: int) -> bool:
    """¿Otra sesión puede tomar el lock ahora? (Lo suelta enseguida.)"""
    async with testigo.connect() as conn:
        r = await conn.execute(
            text("SELECT pg_try_advisory_lock(CAST(:k AS bigint))"), {"k": clave}
        )
        tomado = bool(r.scalar())
        if tomado:
            await conn.execute(text("SELECT pg_advisory_unlock(CAST(:k AS bigint))"), {"k": clave})
        await conn.commit()
        return tomado


async def _sesiones_con_el_lock(testigo: AsyncEngine, clave: int) -> list[Any]:
    """Estado (`pg_stat_activity.state`) de las sesiones que retienen la clave."""
    sin_signo = clave & 0xFFFFFFFFFFFFFFFF
    async with testigo.connect() as conn:
        r = await conn.execute(
            text(
                "SELECT a.state FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
                "WHERE l.locktype = 'advisory' AND l.granted "
                "AND CAST(l.classid AS bigint) = CAST(:alto AS bigint) "
                "AND CAST(l.objid AS bigint) = CAST(:bajo AS bigint)"
            ),
            {"alto": sin_signo >> 32, "bajo": sin_signo & 0xFFFFFFFF},
        )
        return [fila[0] for fila in r.all()]


async def test_el_lock_serializa_entre_sesiones_y_se_libera(otra_sesion: AsyncEngine) -> None:
    ep = uuid4()
    clave = clave_de_lock(TENANT, ep)
    assert await _libre(otra_sesion, clave)

    async with lock_real(TENANT, ep, 0) as primero:
        assert primero is True
        assert not await _libre(otra_sesion, clave)
        # Otra clasificación del mismo episodio no entra...
        async with lock_real(TENANT, ep, 0) as segundo:
            assert segundo is False
        # ...y no le soltó el lock a la primera.
        assert not await _libre(otra_sesion, clave)
        # Otro episodio no espera a este.
        async with lock_real(TENANT, uuid4(), 0) as otro:
            assert otro is True

    assert await _libre(otra_sesion, clave)
    async with lock_real(TENANT, ep, 0) as despues:
        assert despues is True


async def test_la_conexion_que_retiene_el_lock_queda_ociosa(otra_sesion: AsyncEngine) -> None:
    """Fuera de transacción mientras «responde el juez»: ni `idle in
    transaction` ni una transacción abierta durante la llamada al modelo."""
    ep = uuid4()
    clave = clave_de_lock(TENANT, ep)
    async with lock_real(TENANT, ep, 0) as tomado:
        assert tomado is True
        assert await _sesiones_con_el_lock(otra_sesion, clave) == ["idle"]
    assert await _sesiones_con_el_lock(otra_sesion, clave) == []


async def test_el_que_espera_entra_cuando_el_otro_termina(otra_sesion: AsyncEngine) -> None:
    ep = uuid4()
    orden: list[str] = []

    async def _primero() -> None:
        async with lock_real(TENANT, ep, 0) as ok:
            assert ok is True
            orden.append("entra 1")
            await asyncio.sleep(0.4)
            orden.append("sale 1")

    async def _segundo() -> None:
        await asyncio.sleep(0.1)
        async with lock_real(TENANT, ep, 10) as ok:
            assert ok is True
            orden.append("entra 2")

    await asyncio.gather(_primero(), _segundo())
    assert orden == ["entra 1", "sale 1", "entra 2"]


async def test_el_lock_se_libera_aunque_el_bloque_falle(otra_sesion: AsyncEngine) -> None:
    ep = uuid4()
    with pytest.raises(RuntimeError):
        async with lock_real(TENANT, ep, 0):
            raise RuntimeError("el juez explotó")
    assert await _libre(otra_sesion, clave_de_lock(TENANT, ep))


async def test_con_el_pool_de_locks_lleno_no_se_obtiene_y_despues_si(
    otra_sesion: AsyncEngine,
) -> None:
    """El pool acota cuántas clasificaciones corren a la vez. La que no entra
    no consigue lock (y por eso no clasifica); cuando una termina, entra."""
    ep = uuid4()
    async with (
        lock_real(TENANT, uuid4(), 0) as a,
        lock_real(TENANT, uuid4(), 0) as b,
    ):
        assert a and b
        async with lock_real(TENANT, uuid4(), 0) as c:
            assert c is True  # las tres conexiones del pool, retenidas
            async with lock_real(TENANT, ep, 0) as cuarto:
                assert cuarto is False
        async with lock_real(TENANT, ep, 5) as ahora:
            assert ahora is True
    assert await _libre(otra_sesion, clave_de_lock(TENANT, ep))
