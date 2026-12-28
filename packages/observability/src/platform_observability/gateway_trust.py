"""Firma HMAC del api-gateway para defensa en profundidad cross-service.

CONTEXTO ARQUITECTÓNICO (invariante del sistema):
    El api-gateway es el ÚNICO source of truth de identidad. Los servicios
    internos confían en los headers ``X-Tenant-Id`` / ``X-User-Id`` /
    ``X-User-Roles`` que inyecta el gateway tras validar el JWT — NO
    re-verifican el JWT aguas abajo (ver CLAUDE.md "Propiedades críticas").

Este módulo NO viola ese invariante: agrega una firma HMAC-SHA256
(``X-Gateway-Signature``) que **prueba** que esos headers fueron emitidos por
el gateway (que comparte un secreto con los servicios), en vez de venir
forjados por un cliente que pega directo a un servicio interno expuesto.

No se re-valida identidad: solo se valida procedencia. Va detrás de un flag
``REQUIRE_GATEWAY_SIGNATURE`` (default OFF) en cada servicio, de modo que con
el flag apagado el comportamiento runtime es idéntico al actual.

Hay dos versiones del mensaje firmado (orden fijo, separado por ``\\n``), y
cada una viaja en su propio header:

  - versión 1, en ``X-Gateway-Signature``: ``f"{user_id}\\n{tenant_id}\\n{roles}\\n{ts}"``
  - versión 2 (ANV5-AUTH-002), en ``X-Gateway-Signature-V2``:
    ``f"v2\\n{user_id}\\n{tenant_id}\\n{roles}\\n{ts}\\n{email}\\n{verificado}"``

donde ``roles`` es exactamente el string que inyecta el gateway (roles
ordenados, unidos por coma), ``ts`` es el epoch int del momento de la firma
(anti-replay), ``email`` es el valor de ``X-User-Email`` y ``verificado`` es
``1`` o ``0`` según ``X-User-Email-Verified`` (el resultado que ya resolvió el
gateway, no el claim crudo del token).

Durante la transición el gateway manda las dos, así un servicio con código
viejo sigue verificando la versión 1 en el header de siempre. El verificador
nuevo: si viene la versión 2, manda ella (y si es inválida rechaza, aunque la
versión 1 sea válida); si no viene, acepta la versión 1 solo con
``accept_legacy``.

La versión 1 no cubre el email: quien tenga una firma v1 válida puede cambiar
``X-User-Email`` sin invalidarla. Por eso, cuando se acepta sola, el resultado
dice que el email NO está cubierto, y el código que vincula o autoriza por
email tiene que tratarlo como ausente.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass

__all__ = [
    "EMAIL_VERIFIED_HEADER",
    "SERVICE_TOKEN_HEADER",
    "SIGNATURE_V2_HEADER",
    "FirmaGateway",
    "email_respaldado_por_firma",
    "service_token_headers",
    "sign_headers",
    "sign_headers_v2",
    "valid_service_token",
    "verificar_firma_gateway",
    "verify_gateway_signature",
]

# Header de la firma versión 2 (la que cubre el email). La versión 1 sigue
# viajando en ``X-Gateway-Signature``.
SIGNATURE_V2_HEADER = "X-Gateway-Signature-V2"
# Header que dice si el email sirve para vincular ("true" o "false"). Lo
# escribe el gateway con el resultado ya resuelto y entra en la firma v2.
EMAIL_VERIFIED_HEADER = "X-User-Email-Verified"

# Header del token de service-account para las llamadas DIRECTAS entre
# servicios (las que no pasan por el api-gateway y por eso no llevan su firma).
# Con ``REQUIRE_GATEWAY_SIGNATURE`` prendido, cada servicio acepta como
# procedencia la firma del gateway O este token (``INTERNAL_SERVICE_TOKEN``,
# mismo valor en todos los servicios). El api-gateway lo descarta de las
# requests de los clientes: solo lo ponen los servicios.
SERVICE_TOKEN_HEADER = "X-Internal-Service-Token"


def _canonical_message(user_id: str, tenant_id: str, roles: str, ts: int) -> bytes:
    """Construye el mensaje canónico a firmar.

    El orden y los separadores son parte del contrato: emisor (gateway) y
    verificadores (servicios) DEBEN coincidir bit-a-bit o la firma no valida.
    """
    return f"{user_id}\n{tenant_id}\n{roles}\n{ts}".encode()


def _canonical_message_v2(
    user_id: str, tenant_id: str, roles: str, ts: int, email: str, email_verified: bool
) -> bytes:
    """Mensaje canónico de la versión 2: suma el email y si está verificado.

    El prefijo ``v2`` separa los dominios: ningún mensaje v2 puede coincidir
    con uno v1 (cuya primera línea es el ``user_id``).
    """
    verificado = "1" if email_verified else "0"
    return f"v2\n{user_id}\n{tenant_id}\n{roles}\n{ts}\n{email}\n{verificado}".encode()


def sign_headers_v2(
    secret: str,
    user_id: str,
    tenant_id: str,
    roles: str,
    ts: int,
    email: str,
    email_verified: bool,
) -> str:
    """Firma versión 2: identidad + email + si el email está verificado.

    Viaja en ``X-Gateway-Signature-V2``, junto con ``X-User-Email-Verified``
    con el mismo valor que se firmó.
    """
    message = _canonical_message_v2(user_id, tenant_id, roles, ts, email, email_verified)
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign_headers(secret: str, user_id: str, tenant_id: str, roles: str, ts: int) -> str:
    """Firma versión 1 (vieja): NO cubre el email. El gateway ya no la emite.

    Firma los headers de identidad con HMAC-SHA256.

    Args:
        secret: secreto compartido gateway↔servicios (``GATEWAY_SHARED_SECRET``).
        user_id: valor de ``X-User-Id`` que inyecta el gateway.
        tenant_id: valor de ``X-Tenant-Id``.
        roles: valor de ``X-User-Roles`` (roles ordenados, join por coma).
        ts: epoch int del momento de la firma.

    Returns:
        El hexdigest de la firma HMAC-SHA256.
    """
    message = _canonical_message(user_id, tenant_id, roles, ts)
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class FirmaGateway:
    """Resultado de verificar la firma del gateway.

    ``email_cubierto`` es True solo con una firma versión 2 válida: recién ahí
    ``X-User-Email`` es el que firmó el gateway. ``email_verificado`` es lo que
    el gateway firmó sobre la verificación del email; sin ``email_cubierto``
    siempre es False.
    """

    valida: bool
    version: int = 0
    email_cubierto: bool = False
    email_verificado: bool = False

    @property
    def email_confiable(self) -> bool:
        """El email sirve para vincular o autorizar: firmado y verificado."""
        return self.valida and self.email_cubierto and self.email_verificado


_FIRMA_INVALIDA = FirmaGateway(valida=False)


def _texto_de_header(valor: str) -> str:
    """Deshace la lectura latin-1 de un header que se escribió en UTF-8.

    El gateway escribe los headers en UTF-8 y Starlette los lee como latin-1:
    un email con caracteres no ASCII llega cambiado y la firma no coincidiría.
    Para texto ASCII (el caso normal) es la identidad.
    """
    try:
        return valor.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return valor


def _es_verdadero(valor: str | None) -> bool:
    return isinstance(valor, str) and valor.strip().lower() == "true"


def verificar_firma_gateway(
    secret: str,
    user_id: str,
    tenant_id: str,
    roles: str,
    ts: int,
    signature: str,
    *,
    signature_v2: str | None = None,
    email: str = "",
    email_verified: str | None = None,
    accept_legacy: bool = True,
    max_age_seconds: int = 300,
) -> FirmaGateway:
    """Verifica la firma del gateway y dice qué cubre.

    - Si viene la versión 2 (``signature_v2``, el header
      ``X-Gateway-Signature-V2``), manda ella: válida deja el email cubierto;
      inválida rechaza el pedido aunque la versión 1 sea válida.
    - Si no viene, la versión 1 (``signature``) se acepta solo con
      ``accept_legacy=True`` (la transición de despliegue) y nunca deja el
      email como cubierto.

    Compara con ``hmac.compare_digest`` (constant-time). Rechaza un ``ts`` más
    viejo que ``max_age_seconds`` (anti-replay) o adelantado más que ese
    margen. No lanza excepciones: una entrada inválida devuelve firma inválida.

    Args:
        secret: secreto compartido gateway↔servicios.
        user_id: valor de ``X-User-Id`` recibido.
        tenant_id: valor de ``X-Tenant-Id`` recibido.
        roles: valor de ``X-User-Roles`` recibido.
        ts: epoch int recibido en ``X-Gateway-Ts``.
        signature: hexdigest recibido en ``X-Gateway-Signature`` (versión 1).
        signature_v2: hexdigest recibido en ``X-Gateway-Signature-V2``.
        email: valor de ``X-User-Email`` recibido.
        email_verified: valor de ``X-User-Email-Verified`` recibido.
        accept_legacy: si se acepta la versión 1 cuando no viene la 2.
        max_age_seconds: ventana anti-replay (default 300s = 5 min).
    """
    trae_v2 = isinstance(signature_v2, str) and signature_v2 != ""
    recibida = signature_v2 if trae_v2 else signature
    if not secret or not recibida or not (trae_v2 or accept_legacy):
        return _FIRMA_INVALIDA

    try:
        ts_int = int(ts)
    except (TypeError, ValueError):
        return _FIRMA_INVALIDA

    now = int(time.time())
    # Anti-replay: rechazar firmas viejas. Tolerar un poco de skew de reloj
    # hacia el futuro (mismo margen que la ventana), no firmas arbitrariamente
    # adelantadas.
    if ts_int < now - max_age_seconds or ts_int > now + max_age_seconds:
        return _FIRMA_INVALIDA

    if trae_v2:
        verificado = _es_verdadero(email_verified)
        email = email if isinstance(email, str) else ""
        expected = sign_headers_v2(
            secret, user_id, tenant_id, roles, ts_int, _texto_de_header(email), verificado
        )
        resultado = FirmaGateway(
            valida=True, version=2, email_cubierto=True, email_verificado=verificado
        )
    else:
        expected = sign_headers(secret, user_id, tenant_id, roles, ts_int)
        resultado = FirmaGateway(valida=True, version=1)

    try:
        coincide = hmac.compare_digest(expected, recibida)
    except (TypeError, ValueError):
        coincide = False
    return resultado if coincide else _FIRMA_INVALIDA


def verify_gateway_signature(
    secret: str,
    user_id: str,
    tenant_id: str,
    roles: str,
    ts: int,
    signature: str,
    *,
    max_age_seconds: int = 300,
    signature_v2: str | None = None,
    email: str = "",
    email_verified: str | None = None,
    accept_legacy: bool = True,
) -> bool:
    """True si la firma del gateway es válida (procedencia de los headers).

    Es ``verificar_firma_gateway(...).valida``. Sirve a los servicios que solo
    necesitan saber si el pedido viene del gateway. Quien usa el email para
    vincular o autorizar llama a ``email_respaldado_por_firma``, que dice si el
    email quedó cubierto y verificado.
    """
    return verificar_firma_gateway(
        secret,
        user_id,
        tenant_id,
        roles,
        ts,
        signature,
        signature_v2=signature_v2,
        email=email,
        email_verified=email_verified,
        accept_legacy=accept_legacy,
        max_age_seconds=max_age_seconds,
    ).valida


def email_respaldado_por_firma(
    secret: str,
    user_id: str,
    tenant_id: str,
    roles: str,
    ts: int | str | None,
    signature_v2: str | None,
    *,
    email: str,
    email_verified: str | None,
    max_age_seconds: int = 300,
) -> bool:
    """True si ``email`` viene en una firma v2 válida y el gateway lo dio por verificado.

    Es la única prueba de que ``X-User-Email`` es el que validó el gateway. La
    versión 1 sola, un token de servicio o la ausencia de firma dan False,
    tenga el servicio prendido o no ``REQUIRE_GATEWAY_SIGNATURE``.
    """
    if not email or not isinstance(email, str):
        return False
    return verificar_firma_gateway(
        secret,
        user_id,
        tenant_id,
        roles,
        ts,  # type: ignore[arg-type]  # verificar maneja None y no numéricos
        "",
        signature_v2=signature_v2,
        email=email,
        email_verified=email_verified,
        accept_legacy=False,
        max_age_seconds=max_age_seconds,
    ).email_confiable


def valid_service_token(expected: str, received: str | None) -> bool:
    """True si ``received`` coincide con el token de service-account configurado.

    Comparación constant-time. Con ``expected`` vacío el camino queda
    deshabilitado (siempre False), para que un token vacío no sea un bypass.
    """
    if not expected or not received:
        return False
    try:
        return hmac.compare_digest(expected.encode("utf-8"), received.encode("utf-8"))
    except (TypeError, ValueError, AttributeError):
        return False


def service_token_headers(token: str) -> dict[str, str]:
    """Header de procedencia para una llamada directa entre servicios.

    Token vacío => ``{}``: la request queda igual que sin token configurado.
    """
    return {SERVICE_TOKEN_HEADER: token} if token else {}
