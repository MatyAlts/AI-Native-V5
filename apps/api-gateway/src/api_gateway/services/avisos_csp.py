"""Avisos de la política de contenido (CSP) de los frontends.

El navegador arma el aviso y pone la dirección completa de la página, que puede
llevar el `studentId`. Acá se arma otro solo con los campos permitidos y se
reenvía a Sentry: un campo que no está en la lista no sale.

La ruta no pide sesión, porque el navegador no agrega el Bearer a los avisos.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from api_gateway.services.rate_limit import RateLimitConfig, RateLimiter, _RedisLike

logger = logging.getLogger(__name__)

RUTA_AVISOS_CSP = "/api/v1/avisos-csp"

# Un aviso igual a otro se reenvía una vez por este período.
_PERIODO_REPETIDOS = 3600
_TIMEOUT_SENTRY = 3.0

# Como en scripts/generar-csp.sh, y ademas http y puerto para probar en local.
_DSN = re.compile(r"(https?)://([A-Za-z0-9]+)@([A-Za-z0-9.-]+(?::\d+)?)/(\d+)")
# Misma regla que `limpiarUrl` en packages/ui/src/sentry.ts.
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_DIRECTIVA = re.compile(r"[a-z]+(?:-[a-z]+)+")

_DIRECCIONES = ("document-uri", "blocked-uri", "source-file")
_ENTEROS = ("line-number", "column-number", "status-code")
# Lo que manda el navegador cuando no hay una dirección. Los de extensiones
# sirven para separar los avisos que no son de la plataforma.
_SIN_DIRECCION = frozenset(
    {
        "about",
        "blob",
        "chrome-extension",
        "data",
        "eval",
        "inline",
        "moz-extension",
        "safari-web-extension",
        "self",
        "trusted-types-policy",
        "trusted-types-sink",
        "wasm-eval",
    }
)


def es_aviso_csp(metodo: str, path: str) -> bool:
    """Lo único que entra sin sesión: `POST` a la ruta exacta."""
    return metodo == "POST" and path == RUTA_AVISOS_CSP


def _limpiar_direccion(valor: Any, host_propio: str) -> str | None:
    if not isinstance(valor, str):
        return None
    if valor in _SIN_DIRECCION:
        return valor
    try:
        partes = urlsplit(valor)
        host = partes.hostname
    except ValueError:
        return None
    if partes.scheme not in ("http", "https"):
        return _UUID.sub(":id", partes.scheme) or None
    if not host:
        return None
    limpia = f"{partes.scheme}://{partes.netloc.rpartition('@')[2]}"
    # De un sitio ajeno queda solo el origen: la ruta también puede traer datos.
    if host == host_propio.lower():
        limpia += partes.path
    return _UUID.sub(":id", limpia)


def limpiar_aviso(cuerpo: Any, host_propio: str) -> dict[str, str | int] | None:
    """Arma el aviso que puede salir, o `None` si `cuerpo` no es un aviso.

    `host_propio` es el sitio que recibió el pedido, sin puerto.
    """
    informe = cuerpo.get("csp-report") if isinstance(cuerpo, dict) else None
    if not isinstance(informe, dict):
        return None
    limpio: dict[str, str | int] = {}
    for campo in _DIRECCIONES:
        direccion = _limpiar_direccion(informe.get(campo), host_propio)
        if direccion is not None:
            limpio[campo] = direccion
    for campo in ("effective-directive", "violated-directive"):
        valor = informe.get(campo)
        # `violated-directive` puede traer la directiva entera, con sus orígenes.
        nombre = valor.split(maxsplit=1)[:1] if isinstance(valor, str) else []
        if nombre and _DIRECTIVA.fullmatch(nombre[0]):
            limpio[campo] = nombre[0]
    if "effective-directive" not in limpio and "violated-directive" not in limpio:
        return None
    if informe.get("disposition") in ("report", "enforce"):
        limpio["disposition"] = informe["disposition"]
    for campo in _ENTEROS:
        if type(informe.get(campo)) is int:
            limpio[campo] = informe[campo]
    return limpio


def url_de_sentry(dsn: str) -> str | None:
    """Endpoint de seguridad del proyecto, o `None` si el DSN no sirve."""
    partes = _DSN.fullmatch(dsn.strip())
    if partes is None:
        return None
    esquema, clave, host, proyecto = partes.groups()
    return f"{esquema}://{host}/api/{proyecto}/security/?sentry_key={clave}"


class ReenvioAvisosCsp:
    """Manda a Sentry los avisos ya limpios, sin repetir y con un tope."""

    def __init__(self, dsn: str, redis: _RedisLike, max_por_minuto: int) -> None:
        self._url = url_de_sentry(dsn)
        if dsn and self._url is None:
            logger.warning("CSP_AVISOS_SENTRY_DSN no tiene el formato esperado: no se reenvia")
        self._redis = redis
        self._tope = RateLimiter(redis, key_prefix="avisos-csp")
        self._config = RateLimitConfig(window_seconds=60, max_requests=max_por_minuto)

    async def reenviar(
        self, aviso: dict[str, str | int], cliente: httpx.AsyncClient, user_agent: str
    ) -> None:
        """Nunca falla: perder un aviso no afecta a nadie.

        Los errores se anotan con un texto fijo. El original puede citar el
        pedido, y el gateway manda sus errores a Sentry.
        """
        if self._url is None:
            return
        try:
            if not await self._admitir(aviso):
                return
            respuesta = await cliente.post(
                self._url,
                content=json.dumps({"csp-report": aviso}).encode(),
                # En bytes: httpx no acepta un texto fuera de ASCII.
                headers={
                    b"Content-Type": b"application/csp-report",
                    b"User-Agent": user_agent.encode("latin-1", "replace"),
                },
                timeout=_TIMEOUT_SENTRY,
            )
            enviado = respuesta.is_success
        except Exception:
            enviado = False
        if not enviado:
            logger.warning("aviso_csp_no_reenviado")

    async def _admitir(self, aviso: dict[str, str | int]) -> bool:
        """True si no salió otro igual en la última hora y queda lugar."""
        igual = [
            aviso.get(c)
            for c in ("effective-directive", "violated-directive", "blocked-uri", "document-uri")
        ]
        huella = hashlib.sha256(json.dumps(igual).encode()).hexdigest()
        clave = f"avisos-csp:visto:{int(time.time()) // _PERIODO_REPETIDOS}:{huella}"
        if await self._redis.ttl(clave) != -2:  # -2: la clave no existe
            return False
        # El tope va antes de anotar la huella: así acota también las claves
        # que un cliente puede crear en Redis.
        if not (await self._tope.check("total", self._config)).allowed:
            return False
        if await self._redis.incr(clave) > 1:
            return False
        await self._redis.expire(clave, _PERIODO_REPETIDOS)
        return True
