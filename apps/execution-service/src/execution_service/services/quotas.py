"""Cuotas de ejecucion por alumno — FALLAN CERRADAS (D5 del design).

Es lo contrario del criterio del resto del sistema. El rate-limit del chat y el
de invitaciones degradan ABIERTO a proposito: si Redis no responde, dejan pasar,
porque bloquear el tutor por un problema de infraestructura es peor que servir
unos mensajes de mas.

Acá no. Cada ejecucion consume CPU y dinero reales en el sandbox. Si el contador
se cae y las cuotas se desactivan, un alumno puede saturarlo sin techo. **Sin
contador, no se ejecuta.**

Es la segunda de las dos capas del ADR-059. La primera son los limites por
corrida del propio sandbox (CPU, memoria, procesos), que no dependen de ningun
almacen externo y siguen aplicando aunque esta capa este caida.

Hay DOS contadores por `(tenant, user)`, con la misma ventana (HU-108):

- El de siempre, `exec:quota:{tenant}:{user}`, con
  `execution_quota_max_per_window` (30). Es el del editor del alumno y el panel
  de prueba del docente.
- El de la correccion con IA, `exec:quota-correccion:{tenant}:{user}`, con
  `execution_quota_correccion_max_per_window` (150). La correccion corre una
  ejecucion por ejercicio con la identidad del docente: con el cupo de 30, un
  TP de 6 a 10 ejercicios cortaba el lote a las 3 a 5 entregas (piloto
  08/12/2026).

El segundo se elige por el rol interno `correccion_ia` (`ROL_CORRECCION_IA`),
que solo agrega el evaluation-service al pedir la corrida. **No se separa por
rol de staff**: con Clerk TODA cuenta trae `estudiante,docente`
(`clerk_base_roles` del api-gateway), asi que un cupo grande para "docente" se
lo daria a cualquier alumno. `correccion_ia` no puede venir de afuera porque el
api-gateway pisa `X-User-Roles` con los roles del token.

Los dos fallan cerrados igual: sin contador, tampoco corrige.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import redis.asyncio as redis

from execution_service.config import settings

_KEY_PREFIX = "exec:quota"
_KEY_PREFIX_CORRECCION = "exec:quota-correccion"

# Rol interno que pide el cupo de la correccion con IA. Lo agrega SOLO el
# evaluation-service (ver el docstring del modulo); no es un rol de staff y no
# habilita nada mas.
ROL_CORRECCION_IA = "correccion_ia"


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    remaining: int
    reason: str = ""


class QuotaUnavailableError(RuntimeError):
    """El contador no respondio.

    NO se traduce a "permitido": es el fallo cerrado. El caller devuelve 503.
    """


def _key(tenant_id: UUID, user_id: UUID, *, correccion: bool = False) -> str:
    prefijo = _KEY_PREFIX_CORRECCION if correccion else _KEY_PREFIX
    return f"{prefijo}:{tenant_id}:{user_id}"


async def check_and_consume(
    *,
    tenant_id: UUID,
    user_id: UUID,
    correccion: bool = False,
    client: redis.Redis | None = None,
) -> QuotaDecision:
    """Consume una unidad de cuota si queda disponible.

    Ventana fija por clave con TTL: mas barata que una ventana deslizante y
    suficiente acá — el objetivo es acotar el costo, no repartir con precision.

    Con `correccion=True` consume del contador de la correccion con IA (tope
    `execution_quota_correccion_max_per_window`) y no toca el de siempre; sin
    el, al reves. Misma ventana para los dos.

    Raises:
        QuotaUnavailableError: Redis no respondio. **No se ejecuta nada.**
    """
    r = client or redis.from_url(settings.redis_url, decode_responses=True)
    key = _key(tenant_id, user_id, correccion=correccion)
    limite = (
        settings.execution_quota_correccion_max_per_window
        if correccion
        else settings.execution_quota_max_per_window
    )

    try:
        # INCR + EXPIRE en pipeline: si la clave es nueva, arranca la ventana.
        async with r.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, settings.execution_quota_window_seconds, nx=True)
            usados, _ = await pipe.execute()
    except Exception as exc:
        raise QuotaUnavailableError(
            f"contador de cuota no disponible: {type(exc).__name__}"
        ) from exc

    usados = int(usados)
    if usados > limite:
        minutos = settings.execution_quota_window_seconds // 60
        reason = (
            (
                f"La correccion con IA alcanzo el limite de {limite} ejecuciones cada "
                f"{minutos} minutos. Espera unos minutos y volve a corregir."
            )
            if correccion
            else (
                f"Alcanzaste el limite de {limite} ejecuciones cada {minutos} minutos. "
                f"Podes seguir escribiendo codigo y consultando al tutor."
            )
        )
        return QuotaDecision(allowed=False, remaining=0, reason=reason)

    return QuotaDecision(allowed=True, remaining=max(0, limite - usados))
