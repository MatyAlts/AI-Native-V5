"""Límite de pedidos por IP, antes de validar el token (ANV5-GW-002).

Los otros dos limitadores cuentan por el usuario del token y corren después
del `JWTMiddleware`: un pedido que termina en 401 no les cuenta. Este corre
antes y cuenta todo, así que un cliente sin sesión no puede hacer trabajar al
validador sin tope.

Usa el mismo contador en Redis (`RateLimiter`) y la misma política que el
límite por path: si Redis falla, deja pasar.

El tope es alto a propósito: detrás de una misma IP puede haber un aula
entera. No reemplaza a los límites por usuario.
"""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from starlette.responses import JSONResponse

from api_gateway.services.rate_limit import RateLimitConfig, RateLimiter, _RedisLike
from api_gateway.services.redis_con_pausa import registrar_falla

logger = logging.getLogger(__name__)

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]

# El aviso de despliegue mal configurado se escribe una sola vez por proceso.
_aviso_cadena_corta = False

_EXEMPT_PATHS = ("/health", "/metrics", "/", "/docs", "/openapi.json", "/redoc")


def _ip_valida(valor: str) -> str | None:
    try:
        return str(ipaddress.ip_address(valor.strip()))
    except ValueError:
        return None


def ip_del_cliente(
    forwarded_for: list[str],
    peer: str | None,
    trusted_proxy_count: int,
) -> str:
    """IP del cliente según cuántos proxies propios hay delante del gateway.

    Cada proxy agrega a la derecha de `X-Forwarded-For` la IP de quien se le
    conectó. Con N proxies confiables, la cadena `X-Forwarded-For` + la IP de
    la conexión tiene a la derecha N direcciones de proxies propios, y la que
    sigue hacia la izquierda es la del cliente, anotada por el proxy más
    externo. Todo lo que quede más a la izquierda lo mandó el cliente y no se
    usa.

    `forwarded_for` son los valores del header, uno por línea recibida. Con
    N = 0 se ignora el header. Sin header, o si el valor no es una IP, se usa
    la IP de la conexión.

    Si el header trae menos entradas que N, hay menos proxies que los
    configurados. Ahí se toma la entrada más a la izquierda: usar la IP de la
    conexión pondría a todos los usuarios en el contador del proxy. Esa
    entrada puede escribirla el cliente, así que `TRUSTED_PROXY_COUNT` tiene
    que coincidir con el despliegue; el caso se avisa en el log.
    """
    conexion = peer or "unknown"
    if trusted_proxy_count <= 0:
        return conexion
    cadena = [parte.strip() for linea in forwarded_for for parte in linea.split(",")]
    cadena = [parte for parte in cadena if parte]
    # cadena[-1] la anotó el proxy conectado al gateway, cadena[-2] el anterior…
    # El cliente es la entrada N contando desde la derecha.
    if not cadena:
        return conexion
    if len(cadena) < trusted_proxy_count:
        global _aviso_cadena_corta
        if not _aviso_cadena_corta:
            _aviso_cadena_corta = True
            logger.warning(
                "X-Forwarded-For trae %d entradas y TRUSTED_PROXY_COUNT es %d: "
                "revisar cuantos proxies hay delante del gateway",
                len(cadena),
                trusted_proxy_count,
            )
        return _ip_valida(cadena[0]) or conexion
    return _ip_valida(cadena[-trusted_proxy_count]) or conexion


class IPRateLimitMiddleware:
    """Corta con 429 cuando una IP pasa de `max_per_minute` pedidos por minuto."""

    def __init__(
        self,
        app: Callable[[Scope, Receive, Send], Awaitable[None]],
        redis_client: _RedisLike,
        max_per_minute: int,
        trusted_proxy_count: int = 0,
    ) -> None:
        self.app = app
        # Prefijo propio: no comparte clave con el límite por path, que también
        # usa el principal `ip:` para los anónimos.
        self.limiter = RateLimiter(redis_client, key_prefix="ratelimit-ip")
        self.config = RateLimitConfig(window_seconds=60, max_requests=max_per_minute)
        self.trusted_proxy_count = trusted_proxy_count

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        if path in _EXEMPT_PATHS or path.startswith("/health"):
            await self.app(scope, receive, send)
            return

        forwarded_for = [
            valor.decode("latin-1")
            for nombre, valor in scope.get("headers", [])
            if nombre.lower() == b"x-forwarded-for"
        ]
        cliente = scope.get("client")
        ip = ip_del_cliente(
            forwarded_for,
            cliente[0] if cliente else None,
            self.trusted_proxy_count,
        )

        try:
            result = await self.limiter.check(f"ip:{ip}", self.config)
        except Exception as exc:
            # Misma política que el límite por path: si Redis falla, no
            # bloquear pedidos legítimos.
            registrar_falla(logger, "ip_rate_limiter_failed", exc)
            await self.app(scope, receive, send)
            return

        if not result.allowed:
            logger.warning("ip_rate_limit_excedido ip=%s actual=%s", ip, result.current)
            retry = result.retry_after_seconds or self.config.window_seconds
            response = JSONResponse(
                status_code=429,
                content={
                    "detail": "Demasiados pedidos desde esta dirección",
                    "retry_after_seconds": retry,
                },
                headers={"Retry-After": str(retry)},
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)
