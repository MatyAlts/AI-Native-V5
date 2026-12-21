"""Endpoints de liveness y readiness del execution-service.

- /health/live  → siempre 200 si el proceso corre
- /health/ready → 200 si las dependencias criticas responden; 503 si no
- /health       → alias de readiness por compatibilidad

Criticos: `redis` y `runner`.

`redis` es critico porque las cuotas de ejecucion **fallan cerradas** (D5 del
design): sin contador no se ejecuta nada, asi que un Redis caido deja al
servicio incapaz de cumplir su funcion. Es lo contrario del criterio del resto
del sistema, donde el rate-limit degrada abierto a proposito.

`runner` es critico porque es el motor de ejecucion (ADR-060): este proceso no
tiene el cliente de Docker ni el socket, y todo `docker run` lo hace el
execution-runner. Por eso el check consulta el `/health/live` del runner en vez
de correr `docker version` aca (que fallaba siempre y dejaba el readiness en
503 con el servicio sano). Su caida NO bloquea el episodio del alumno: el
editor degrada al estado explicito de "ejecucion no disponible" y el tutor
sigue funcionando.
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from platform_observability.health import (
    HealthResponse,
    assemble_readiness,
    check_http,
    check_redis,
)

from execution_service.config import settings

router = APIRouter(prefix="/health", tags=["health"])

VERSION = "0.1.0"


@router.get("", response_model=HealthResponse)
@router.get("/ready", response_model=HealthResponse)
async def ready(response: Response) -> HealthResponse:
    checks = {
        "redis": await check_redis(settings.redis_url),
        "runner": await check_http(f"{settings.runner_url.rstrip('/')}/health/live"),
    }
    health, http_code = assemble_readiness(
        service=settings.service_name,
        version=VERSION,
        checks=checks,
        critical={"redis", "runner"},
    )
    response.status_code = http_code
    return health


@router.get("/live", status_code=status.HTTP_200_OK)
async def live() -> dict[str, str]:
    return {"status": "alive"}
