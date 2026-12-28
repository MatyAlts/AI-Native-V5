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

from fastapi import Header, HTTPException, status
from platform_observability import comprobar_procedencia, verificar_token_interno
from platform_observability.arranque import es_desarrollo
from platform_observability.identidad_servicios import tiene_token_interno

from ai_gateway.config import settings

# Nombre del header del token de service-account. Los callers internos directos
# (tutor-service en el LLM proxy) deben mandarlo para autenticarse con el flag ON.
INTERNAL_SERVICE_TOKEN_HEADER = "X-Internal-Service-Token"


async def require_gateway_auth(
    x_tenant_id: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
    x_gateway_signature_v2: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
    x_internal_service_name: str | None = Header(default=None),
) -> None:
    """Dependency de auth para los endpoints de BYOK.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total.

    Con el flag ON, exige procedencia probada por firma del gateway O por token
    de service-account. Sin ninguna de las dos => 401.
    """
    # La comprobación es la misma en todos los servicios (ANV5-AUTH-003): no se
    # exige nada si la firma no está exigida; si lo está, entra un token interno
    # válido (dentro de lo que su emisor puede declarar) o la firma del gateway.
    rechazo = comprobar_procedencia(
        settings,
        user_id=x_user_id,
        tenant_id=x_tenant_id,
        roles=x_user_roles,
        ts=x_gateway_ts,
        signature=x_gateway_signature,
        signature_v2=x_gateway_signature_v2,
        email=x_user_email,
        email_verified=x_user_email_verified,
        token=x_internal_service_token,
        emisor=x_internal_service_name,
    )
    if rechazo is not None:
        raise HTTPException(status_code=rechazo.status, detail=rechazo.detalle)


async def require_service_token(
    x_internal_service_token: str | None = Header(default=None),
    x_internal_service_name: str | None = Header(default=None),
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
    if not tiene_token_interno(settings) and es_desarrollo(settings.environment):
        return
    # Token del emisor si el pedido dice quién es y acá está cargado su token;
    # si no, el compartido mientras siga habilitado (ANV5-AUTH-003).
    interno = verificar_token_interno(
        settings,
        token=x_internal_service_token,
        emisor=x_internal_service_name,
        # El proxy no mira roles: los emisores mandan tenant y `X-Caller`.
        roles=None,
    )
    if interno.rechazo:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=interno.rechazo)
    if not interno.aceptado:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token de servicio ausente o invalido",
        )
