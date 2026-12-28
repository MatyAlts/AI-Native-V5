"""DB session del classifier-service con tenant RLS."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from classifier_service.config import settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_lock_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            settings.classifier_db_url,
            # Pool chico: ~10 servicios sobre Postgres max_connections=100.
            pool_size=2,
            max_overflow=6,
            pool_pre_ping=True,
            echo=settings.db_echo,
            # NO fijado explícitamente (hallazgo de QA, 2026-09-27, ronda 5,
            # punto 2): corre bajo el default de Postgres, READ COMMITTED.
            # `services/review.py::submit_review` depende de esa semántica
            # exacta para su concurrencia optimista — ver el docstring de esa
            # función ANTES de agregar `isolation_level=` acá.
        )
    return _engine


def get_lock_engine() -> AsyncEngine:
    """Engine aparte para los locks por episodio (`services/lock_episodio.py`).

    Quien clasifica un episodio retiene UNA conexión de este engine mientras
    dura la llamada al juez (segundos, hasta minutos con reintentos). Sale de
    un pool propio y no del de `get_engine()` para que una ráfaga de cierres
    no deje sin conexiones al resto del servicio (lecturas, cola de revisión,
    estudio): el pool de trabajo tiene 8 en total.

    `max_overflow=0`: el tope de conexiones retenidas es exactamente
    `clasificacion_lock_conexiones`. `pool_timeout` corto: quien no consigue
    conexión no espera acá, reintenta desde `lock_de_episodio` hasta su plazo.
    No se usan transacciones sobre tablas: no hace falta `set_config` de RLS.
    """
    global _lock_engine
    if _lock_engine is None:
        _lock_engine = create_async_engine(
            settings.classifier_db_url,
            pool_size=settings.clasificacion_lock_conexiones,
            max_overflow=0,
            pool_timeout=1.0,
            pool_pre_ping=True,
            echo=settings.db_echo,
        )
    return _lock_engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


@asynccontextmanager
async def tenant_session(tenant_id: UUID) -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant_id)},
        )
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


__all__ = ["get_engine", "get_lock_engine", "get_session_factory", "tenant_session"]
