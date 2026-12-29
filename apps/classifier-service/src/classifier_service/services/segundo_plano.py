"""Clasificaciones que corren después de responder el pedido.

El `POST /classify_episode/{id}` anota el episodio en
`clasificaciones_pendientes`, lanza acá la clasificación y responde 202. La
garantía de que ningún episodio se pierde es esa anotación, no esta cola: vive
en memoria, y si el proceso se reinicia el barrido retoma los pendientes.

- Corren hasta `clasificacion_lock_conexiones` a la vez por proceso (una
  conexión de lock cada una). El resto espera turno sin vencimiento.
- Un episodio que ya está en la cola no se vuelve a lanzar. Entre procesos lo
  resuelve el lock por episodio (`services/lock_episodio.py`).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from classifier_service.config import settings

logger = logging.getLogger(__name__)

_tareas: dict[tuple[UUID, UUID], asyncio.Task[None]] = {}
_turnos: asyncio.Semaphore | None = None


def lanzar(tenant_id: UUID, episode_id: UUID, trabajo: Callable[[], Awaitable[None]]) -> bool:
    """Encola `trabajo` para el episodio. False si ya estaba en curso."""
    global _turnos
    clave = (tenant_id, episode_id)
    if clave in _tareas:
        return False
    if not _tareas:
        # Con la cola vacía nadie lo está usando: toma el tope vigente.
        _turnos = asyncio.Semaphore(settings.clasificacion_lock_conexiones)
    assert _turnos is not None
    tarea = asyncio.create_task(
        _correr(_turnos, episode_id, trabajo), name=f"classifier.clasificar.{episode_id}"
    )
    _tareas[clave] = tarea
    tarea.add_done_callback(lambda _t: _tareas.pop(clave, None))
    return True


async def _correr(
    turnos: asyncio.Semaphore, episode_id: UUID, trabajo: Callable[[], Awaitable[None]]
) -> None:
    async with turnos:
        try:
            await trabajo()
        except Exception:
            # Queda 'pendiente' en la base: lo retoma el barrido.
            logger.exception(
                "clasificacion_en_segundo_plano_fallo", extra={"episode_id": str(episode_id)}
            )


def en_curso(tenant_id: UUID, episode_id: UUID) -> bool:
    return (tenant_id, episode_id) in _tareas


async def esperar_todas() -> None:
    """Espera a que la cola se vacíe (pruebas)."""
    while _tareas:
        await asyncio.gather(*_tareas.values(), return_exceptions=True)


async def cancelar_todas() -> None:
    """Apagado del servicio: lo que no terminó queda pendiente en la base."""
    for tarea in list(_tareas.values()):
        tarea.cancel()
    await esperar_todas()


__all__ = ["cancelar_todas", "en_curso", "esperar_todas", "lanzar"]
