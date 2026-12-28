"""Lock por episodio para la clasificación (ANV5-AI-007).

Sin esto, dos clasificaciones simultáneas del mismo episodio (el POST del
alumno y sus reintentos, el barrido, una reclasificación) pasaban las dos el
chequeo de idempotencia antes de que ninguna guardara su fila, y las dos
llamaban al juez: dos llamadas pagas y, como el juez no es determinista, dos
veredictos que podían no coincidir. El índice único resolvía cuál se guardaba,
pero no evitaba la segunda llamada.

`lock_de_episodio` serializa por episodio. `clasificar_episodio` lo toma
después de saber que hay algo que clasificar y, ya adentro, vuelve a mirar la
base: quien esperó encuentra la fila que dejó el anterior y sale por el camino
idempotente de siempre.

Cómo está hecho, y por qué así:

- **Advisory lock de Postgres de SESIÓN** (`pg_try_advisory_lock`), con una
  clave de 64 bits derivada de forma estable del tenant y del episodio
  (`clave_de_lock`). Vale entre procesos y réplicas del servicio, y no pide
  tabla ni migración. Si el proceso muere, Postgres cierra la conexión y el
  lock se libera solo: no hay vencimiento que calibrar.
- **De sesión y no de transacción.** Un `pg_advisory_xact_lock` obligaría a
  dejar una transacción abierta mientras dura la llamada al juez (un POST con
  60 s de timeout y hasta dos reintentos), y a que cada uno que espera retenga
  otra conexión bloqueada. Acá la conexión del que clasifica queda ociosa y
  fuera de transacción, y el que espera no retiene nada: prueba, suelta la
  conexión, duerme y vuelve a probar.
- **Conexión dedicada, de un pool aparte** (`db.get_lock_engine`,
  `clasificacion_lock_conexiones`). El pool de trabajo tiene 8 conexiones en
  total; si el lock saliera de ahí, ocho cierres simultáneos dejarían al
  servicio sin base mientras el juez responde. El pool aparte acota además
  cuántas clasificaciones corren a la vez en un proceso.
- **Falla segura.** Si el lock no se consigue dentro de
  `clasificacion_lock_espera_segundos` (otro lo tiene, no hay conexión libre o
  la base no responde) el contexto entrega `False` y el llamador NO clasifica:
  responde 202 y el episodio queda para el barrido. Nunca se clasifica sin
  lock.

No cambia el nivel de aislamiento del engine ni toca `submit_review`: el lock
no abre transacciones sobre tablas, y la relectura bajo lock es un SELECT
común en READ COMMITTED, que ve lo que el anterior ya confirmó.

Límite: si la conexión que retiene el lock se cae en medio de la llamada al
juez (reinicio de Postgres), el lock se pierde y otro puede entrar. El índice
único `(episode_id, classifier_config_hash, eventos_vistos)` sigue impidiendo
dos filas iguales; en ese caso raro puede haber una llamada de más al juez.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from classifier_service import db
from classifier_service.config import settings

logger = logging.getLogger(__name__)

# Cada cuánto vuelve a probar quien espera el lock.
INTERVALO_REINTENTO_SEGUNDOS = 0.5

_TOMAR = text("SELECT pg_try_advisory_lock(CAST(:k AS bigint))")
_SOLTAR = text("SELECT pg_advisory_unlock(CAST(:k AS bigint))")


def clave_de_lock(tenant_id: UUID, episode_id: UUID) -> int:
    """Clave de 64 bits con signo, estable para un tenant y un episodio.

    Los primeros 8 bytes del SHA-256 de un texto con prefijo propio, para no
    coincidir con otro uso de advisory locks en `classifier_db`. Una colisión
    entre dos episodios solo haría que uno espere al otro.
    """
    digest = hashlib.sha256(f"classifier:clasificar_episodio:{tenant_id}:{episode_id}".encode())
    return int.from_bytes(digest.digest()[:8], "big", signed=True)


async def _intentar(clave: int) -> AsyncConnection | None:
    """Una conexión que ya tiene el lock, o None si no se pudo ahora."""
    try:
        conn = await db.get_lock_engine().connect()
    except (SQLAlchemyError, OSError) as exc:
        # Pool de locks lleno (TimeoutError de SQLAlchemy) o base caída.
        logger.warning("lock_episodio_sin_conexion", extra={"error": str(exc)})
        return None
    try:
        tomado = bool((await conn.execute(_TOMAR, {"k": clave})).scalar())
        # Cierra la transacción implícita: el lock es de sesión y sobrevive, y
        # la conexión no queda «idle in transaction» mientras responde el juez.
        await conn.commit()
    except BaseException as exc:
        # No se sabe si el lock quedó tomado: se descarta la conexión (al
        # cerrarse, Postgres lo libera) en vez de devolverla al pool.
        await _descartar(conn)
        if not isinstance(exc, (SQLAlchemyError, OSError)):
            raise
        logger.warning("lock_episodio_error_al_tomar", extra={"error": str(exc)})
        return None
    if not tomado:
        await conn.close()
        return None
    return conn


async def _descartar(conn: AsyncConnection) -> None:
    """Cierra la conexión de verdad, sin devolverla al pool."""
    try:
        await conn.invalidate()
    finally:
        await conn.close()


async def _soltar(conn: AsyncConnection, clave: int) -> None:
    try:
        await conn.execute(_SOLTAR, {"k": clave})
        await conn.commit()
        await conn.close()
    except BaseException as exc:
        # Una conexión que vuelve al pool con el lock tomado lo retendría para
        # siempre: si no se pudo soltar, se la cierra.
        await _descartar(conn)
        if not isinstance(exc, (SQLAlchemyError, OSError)):
            raise
        logger.warning("lock_episodio_error_al_soltar", extra={"error": str(exc)})


@asynccontextmanager
async def lock_de_episodio(
    tenant_id: UUID, episode_id: UUID, espera_segundos: float | None = None
) -> AsyncIterator[bool]:
    """Toma el lock del episodio. Entrega True si lo tiene, False si no.

    Espera hasta `espera_segundos` (default `clasificacion_lock_espera_segundos`)
    probando cada `INTERVALO_REINTENTO_SEGUNDOS`. Con False el llamador no
    debe clasificar. El lock se suelta al salir del bloque, también con error.
    """
    espera = (
        settings.clasificacion_lock_espera_segundos if espera_segundos is None else espera_segundos
    )
    clave = clave_de_lock(tenant_id, episode_id)
    limite = time.monotonic() + espera
    conn = await _intentar(clave)
    while conn is None:
        resta = limite - time.monotonic()
        if resta <= 0:
            break
        await asyncio.sleep(min(INTERVALO_REINTENTO_SEGUNDOS, resta))
        conn = await _intentar(clave)
    if conn is None:
        logger.info(
            "lock_episodio_no_obtenido",
            extra={"episode_id": str(episode_id), "espera_segundos": espera},
        )
    try:
        yield conn is not None
    finally:
        if conn is not None:
            # `shield`: si cancelan el pedido, el lock igual se suelta.
            await asyncio.shield(_soltar(conn, clave))


__all__ = ["INTERVALO_REINTENTO_SEGUNDOS", "clave_de_lock", "lock_de_episodio"]
