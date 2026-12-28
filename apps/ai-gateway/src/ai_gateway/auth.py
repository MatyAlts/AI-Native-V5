"""Auth cross-service del ai-gateway (A0.1, ANV5-AI-002).

El ai-gateway vive en la red interna y tiene dos superficies con controles
distintos:

  - ``/api/v1/byok/*`` (lo expone el api-gateway, ADR-038/039): lleva
    ``require_gateway_auth``. Con ``require_gateway_signature`` prendido exige
    procedencia probada, por firma HMAC del gateway o por token de
    service-account; apagado es un no-op. Reusa
    ``platform_observability.verify_gateway_signature`` y no re-verifica el JWT:
    el api-gateway sigue siendo el unico source of truth de identidad. Quien
    puede gestionar claves lo decide despues el chequeo de rol de la ruta.

  - el proxy de LLM (``/api/v1/complete``, ``/stream``, ``/budget``): lleva
    ``require_service_token``. Solo lo llaman otros servicios, asi que exige
    ``X-Internal-Service-Token`` y la firma del gateway no alcanza.
"""

from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, status
from platform_observability import verify_gateway_signature
from platform_observability.arranque import es_desarrollo

from ai_gateway.config import settings

# Nombre del header del token de service-account. Los callers internos directos
# (tutor-service en el LLM proxy) deben mandarlo para autenticarse con el flag ON.
INTERNAL_SERVICE_TOKEN_HEADER = "X-Internal-Service-Token"


def _valid_service_token(token: str | None) -> bool:
    """True si ``token`` coincide con el service-account configurado.

    Comparación constant-time (evita timing oracle). Si no hay token
    configurado, este camino queda deshabilitado (siempre False) para no abrir
    un bypass con string vacío.
    """
    if not settings.internal_service_token or not token:
        return False
    return hmac.compare_digest(settings.internal_service_token, token)


async def require_gateway_auth(
    x_tenant_id: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
    x_gateway_signature_version: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
) -> None:
    """Dependency de auth para los endpoints de BYOK.

    Con ``require_gateway_signature=False`` (default) es un no-op total.

    Con el flag ON, exige procedencia probada por firma del gateway O por token
    de service-account. Sin ninguna de las dos => 401.
    """
    if not settings.require_gateway_signature:
        return

    # Camino (b): service-account directo (tutor-service y otros callers
    # internos que no pasan por el gateway).
    if _valid_service_token(x_internal_service_token):
        return

    # Camino (a): firma HMAC del gateway sobre los headers de identidad.
    ok = verify_gateway_signature(
        settings.gateway_shared_secret,
        x_user_id or "",
        x_tenant_id or "",
        x_user_roles or "",
        x_gateway_ts,  # type: ignore[arg-type]
        x_gateway_signature or "",
        version=x_gateway_signature_version,
        email=x_user_email or "",
        email_verified=x_user_email_verified,
        accept_legacy=settings.gateway_signature_accept_legacy,
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firma del gateway ausente o invalida y token de servicio ausente o invalido",
        )


async def require_service_token(
    x_internal_service_token: str | None = Header(default=None),
) -> None:
    """Dependency del proxy de LLM: solo entra otro servicio de la plataforma.

    `/complete`, `/stream` y `/budget` no son para personas: los llaman el
    tutor, el academic, el evaluation y el classifier, cada uno con su
    `X-Internal-Service-Token`. La firma del gateway NO alcanza aca (ANV5-AI-002):
    prueba que el pedido paso por el gateway, y por el gateway pasa cualquier
    cuenta. Tampoco depende de `require_gateway_signature`.

    Unica excepcion: en desarrollo y sin token configurado no se exige nada,
    para que el stack local y el smoke corran sin secretos. Fuera de desarrollo
    el servicio no arranca sin token (`config.py`), asi que ese camino no existe
    en produccion.
    """
    if not settings.internal_service_token and es_desarrollo(settings.environment):
        return
    if not _valid_service_token(x_internal_service_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de servicio ausente o invalido",
        )
