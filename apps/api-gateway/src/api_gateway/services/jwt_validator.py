"""Validador de JWT con JWKS cache.

En producción el api-gateway valida cada request verificando la firma
del JWT emitido por Keycloak. El JWKS (JSON Web Key Set) del realm se
cachea en memoria con TTL configurable.

Flujo:
  1. Extraer bearer token del header Authorization
  2. Parsear header sin verificar para obtener `kid` (key id)
  3. Buscar la llave en JWKS cache; si no está o es stale, refrescar
     (como mucho un pedido al proveedor por intervalo, ver `JWKSCache`)
  4. Verificar firma con la llave correcta
  5. Validar claims: exp, iss, aud
  6. Extraer `sub`, `email`, `realm_access.roles`, `tenant_id` custom claim
  7. Inyectar como headers X-* a servicios downstream

Errores → 401 con mensaje descriptivo.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from api_gateway.services.membresia_docente import MembresiaDocente

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ValidatedPrincipal:
    """Principal validado extraído del JWT."""

    user_id: str
    tenant_id: str
    email: str
    roles: frozenset[str]
    realm: str
    raw_claims: dict[str, Any]
    # ANV5-AUTH-002: si el email sirve para vincular o autorizar. Es el
    # resultado ya resuelto (claim + `email_verified_required`), no el claim
    # crudo. Viaja firmado a los servicios en `X-User-Email-Verified`.
    email_verified: bool = False


@dataclass
class JWTValidatorConfig:
    issuer: str  # ej "http://keycloak:8080/realms/demo_uni"
    audience: str  # ej "platform-backend"
    jwks_uri: str  # ej "http://keycloak:8080/realms/demo_uni/protocol/openid-connect/certs"
    jwks_cache_ttl_seconds: int = 300  # 5 min default
    # Mínimo entre dos pedidos del JWKS al proveedor (ANV5-GW-002).
    jwks_min_refresh_interval_seconds: float = 30.0
    # Cuánto se recuerda un `kid` que el JWKS confirmó ausente, y cuántos.
    jwks_unknown_kid_ttl_seconds: float = 60.0
    jwks_unknown_kid_max_entries: int = 1024
    leeway_seconds: int = 10  # tolerancia de clock skew
    allow_insecure_debug: bool = False  # solo dev/CI
    # ANV5-AUTH-002: claim que dice si el email del token está verificado, y si
    # su ausencia cuenta como "no verificado" (ver `_email_verificado`).
    email_verified_claim: str = "email_verified"
    email_verified_required: bool = False


class JWTValidationError(Exception):
    """Excepción base para fallos de validación."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.status_code = status_code


class JWKSCache:
    """Cache de JWKS con TTL y refresco acotado ante un `kid` desconocido.

    Un `kid` que no está en la caché puede ser una llave nueva (el proveedor
    rotó) o un valor inventado por quien llama. Para que la rotación siga
    andando sin que cada token con `kid` inventado cueste un pedido al
    proveedor (ANV5-GW-002):

      - Se pide el JWKS como mucho una vez cada
        `jwks_min_refresh_interval_seconds`, cuente o no como forzado y haya
        salido bien o mal. Dentro de ese intervalo un `kid` ausente se rechaza
        con lo que ya hay en memoria.
      - Un `kid` que un JWKS recién pedido confirmó ausente queda anotado
        `jwks_unknown_kid_ttl_seconds`: mientras dure no dispara refrescos.
        La lista tiene tamaño acotado y descarta la entrada más vieja.
      - Los pedidos se serializan con un lock: varios tokens a la vez con
        `kid` desconocido producen un solo fetch.

    Si el proveedor no responde se sigue usando el JWKS anterior. Un `kid` que
    tampoco está ahí sale como 503, no como 500.
    """

    # Un `kid` más largo que esto no se anota como desconocido: lo elige quien
    # llama y la lista quedaría acotada en entradas pero no en memoria.
    _KID_MAX_ANOTABLE = 256

    def __init__(self, config: JWTValidatorConfig) -> None:
        self.config = config
        self._cache: dict[str, Any] = {}
        self._fetched_at: float = 0.0
        self._lock = asyncio.Lock()
        # Reloj monotónico: no lo mueve un ajuste de hora del sistema.
        self._ultimo_intento: float = float("-inf")
        self._ultimo_intento_fallo = False
        # kid -> instante (monotónico) en que deja de valer la anotación.
        self._kids_desconocidos: OrderedDict[str, float] = OrderedDict()

    async def get_key(self, kid: str) -> Any:
        """Obtiene la llave pública para el kid dado, refrescando si hace falta."""
        if not self._is_stale():
            if kid in self._cache:
                return self._cache[kid]
            if self._es_desconocido_vigente(kid):
                raise JWTValidationError(f"Firmado con kid desconocido: {kid}")

        async with self._lock:
            # Otro pedido pudo refrescar mientras este esperaba el lock: se
            # vuelve a mirar antes de decidir si hace falta un fetch.
            necesita_fetch = self._is_stale() or (
                kid not in self._cache and not self._es_desconocido_vigente(kid)
            )
            refrescado = False
            if necesita_fetch and self._puede_pedir():
                refrescado = await self._refresh(force=True)

            if kid in self._cache:
                return self._cache[kid]

            if not refrescado and self._ultimo_intento_fallo:
                # El último pedido al proveedor falló: no se sabe si el `kid`
                # existe, así que no se contesta que es desconocido.
                raise JWTValidationError("Servicio de autenticación no disponible", status_code=503)
            if refrescado:
                # Solo se anota lo que un JWKS recién pedido confirmó ausente.
                # Un rechazo por intervalo no se anota: si era una llave nueva,
                # el próximo refresco permitido la encuentra.
                self._anotar_desconocido(kid)
            raise JWTValidationError(f"Firmado con kid desconocido: {kid}")

    def _is_stale(self) -> bool:
        return (time.time() - self._fetched_at) > self.config.jwks_cache_ttl_seconds

    def _puede_pedir(self) -> bool:
        transcurrido = time.monotonic() - self._ultimo_intento
        return transcurrido >= self.config.jwks_min_refresh_interval_seconds

    def _es_desconocido_vigente(self, kid: str) -> bool:
        vence = self._kids_desconocidos.get(kid)
        if vence is None:
            return False
        if time.monotonic() >= vence:
            del self._kids_desconocidos[kid]
            return False
        return True

    def _anotar_desconocido(self, kid: str) -> None:
        maximo = self.config.jwks_unknown_kid_max_entries
        ttl = self.config.jwks_unknown_kid_ttl_seconds
        if maximo <= 0 or ttl <= 0 or len(kid) > self._KID_MAX_ANOTABLE:
            return
        self._kids_desconocidos.pop(kid, None)
        self._kids_desconocidos[kid] = time.monotonic() + ttl
        while len(self._kids_desconocidos) > maximo:
            self._kids_desconocidos.popitem(last=False)

    async def _fetch_jwks(self) -> dict[str, Any]:
        """Pide el JWKS al proveedor. Separado para poder contarlo en tests."""
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(self.config.jwks_uri)
            r.raise_for_status()
            jwks: dict[str, Any] = r.json()
            return jwks

    async def _refresh(self, force: bool = False) -> bool:
        """Refresca el JWKS. Devuelve False si el proveedor no respondió bien.

        Ante un fallo se conserva el JWKS anterior y el intento cuenta igual
        para el intervalo mínimo: un proveedor caído no recibe un pedido por
        request.
        """
        if not force and not self._is_stale() and self._cache:
            return True

        self._ultimo_intento = time.monotonic()
        try:
            jwks = await self._fetch_jwks()
            claves = jwks.get("keys", [])
        except Exception as e:
            logger.warning("No se pudo refrescar el JWKS: %s", e)
            self._ultimo_intento_fallo = True
            return False
        self._ultimo_intento_fallo = False

        from jwt.algorithms import RSAAlgorithm

        new_cache: dict[str, Any] = {}
        for key_data in claves:
            kid = key_data.get("kid")
            kty = key_data.get("kty")
            if not kid or kty != "RSA":
                continue
            try:
                key = RSAAlgorithm.from_jwk(key_data)
                new_cache[kid] = key
            except Exception as e:
                logger.warning("Failed to parse JWK kid=%s: %s", kid, e)

        self._cache = new_cache
        self._fetched_at = time.time()
        # Una llave que ahora sí está deja de figurar como desconocida.
        for kid in new_cache:
            self._kids_desconocidos.pop(kid, None)
        logger.debug("JWKS refreshed: %d keys cached", len(new_cache))
        return True


class JWTValidator:
    """Valida JWTs emitidos por Keycloak."""

    def __init__(self, config: JWTValidatorConfig, jwks_cache: JWKSCache | None = None) -> None:
        self.config = config
        self.jwks_cache = jwks_cache or JWKSCache(config)

    async def validate(self, token: str) -> ValidatedPrincipal:
        """Valida un token y devuelve el principal.

        Raises:
            JWTValidationError con detalle del fallo.
        """
        # 1. Parsear header sin verificar para obtener kid y alg
        try:
            unverified_header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as e:
            # No filtrar el detalle de decodificacion al cliente; loguear server-side.
            logger.warning("JWT header malformado: %s", e)
            raise JWTValidationError("Token inválido") from e

        kid = unverified_header.get("kid")
        alg = unverified_header.get("alg", "")
        if not kid:
            raise JWTValidationError("Token sin 'kid' en header")
        if alg != "RS256":
            raise JWTValidationError(f"Algoritmo no permitido: {alg}")

        # 2. Obtener llave pública del JWKS
        key = await self.jwks_cache.get_key(kid)

        # 3. Verificar firma + claims estándar
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                audience=self.config.audience,
                issuer=self.config.issuer,
                leeway=self.config.leeway_seconds,
                options={
                    "require": ["exp", "iat", "iss", "sub"],
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_iss": True,
                    "verify_aud": True,
                    "verify_signature": True,
                },
            )
        except jwt.ExpiredSignatureError:
            raise JWTValidationError("Token expirado")
        except jwt.InvalidAudienceError:
            # No revelar la audience esperada al cliente; loguear server-side.
            logger.warning("JWT audience inválida; se esperaba %s", self.config.audience)
            raise JWTValidationError("Token inválido")
        except jwt.InvalidIssuerError:
            # No revelar el issuer esperado al cliente; loguear server-side.
            logger.warning("JWT issuer inválido; se esperaba %s", self.config.issuer)
            raise JWTValidationError("Token inválido")
        except jwt.InvalidTokenError as e:
            logger.warning("JWT inválido: %s", e)
            raise JWTValidationError("Token inválido") from e

        # 4. Extraer claims custom
        principal = self._build_principal(claims)
        self._exigir_email_verificado(principal.email_verified)
        return principal

    # El aviso de "falta el claim de email verificado" sale una vez por proceso.
    _aviso_claim_ausente: bool = False

    def _email_verificado(self, claims: dict) -> bool:
        """Resuelve si el email del token sirve para vincular o autorizar.

        - claim presente y verdadero => sí.
        - claim presente y falso => no.
        - claim AUSENTE => lo decide `email_verified_required`: apagado (default)
          se comporta como antes de ANV5-AUTH-002 (sí) y avisa una vez por
          proceso; prendido, ausente equivale a no verificado.

        El nombre del claim es configurable (`email_verified_claim`).
        """
        valor = claims.get(self.config.email_verified_claim)
        if valor is None:
            if self.config.email_verified_required:
                return False
            if not self._aviso_claim_ausente:
                self._aviso_claim_ausente = True
                logger.warning(
                    "El token no trae el claim '%s': el email se toma como verificado. "
                    "Agregar el claim en el proveedor de identidad y prender "
                    "EMAIL_VERIFIED_REQUIRED.",
                    self.config.email_verified_claim,
                )
            return True
        if isinstance(valor, str):
            return valor.strip().lower() == "true"
        return valor is True

    def _exigir_email_verificado(self, verificado: bool) -> None:
        """Con `email_verified_required` prendido, sin email verificado no se entra."""
        if self.config.email_verified_required and not verificado:
            logger.warning(
                "JWT rechazado: EMAIL_VERIFIED_REQUIRED prendido y el claim '%s' "
                "falta o no es verdadero.",
                self.config.email_verified_claim,
            )
            raise JWTValidationError("Email sin verificar")

    def _build_principal(self, claims: dict) -> ValidatedPrincipal:
        # Keycloak pone los roles del realm en `realm_access.roles`
        realm_access = claims.get("realm_access") or {}
        roles = frozenset(realm_access.get("roles", []))

        # tenant_id es un claim custom que configura el admin al onboarding
        # (el mapper en Keycloak agrega claim "tenant_id" al token).
        tenant_id = claims.get("tenant_id")
        if not tenant_id:
            raise JWTValidationError("Token sin claim 'tenant_id' (tenant not onboarded?)")

        return ValidatedPrincipal(
            user_id=claims["sub"],
            tenant_id=tenant_id,
            email=claims.get("email", ""),
            roles=roles,
            realm=claims.get("iss", "").rstrip("/").split("/")[-1],
            raw_claims=claims,
            email_verified=self._email_verificado(claims),
        )


class ClerkJWTValidator(JWTValidator):
    """Valida JWTs emitidos por Clerk (en vez de Keycloak).

    Diferencias con el validator base (Keycloak):
      - NO verifica audience (Clerk no setea `aud` por defecto en el session
        token; la confianza viene de issuer + firma JWKS).
      - El `user_id` interno se DERIVA del `sub` de Clerk con UUID v5 y el
        MISMO namespace que usa el frontend (`clerkIdToUuid`). Asi el user_id
        del backend coincide con el student_pseudonym que genera el front.
      - `tenant_id` es fijo (el piloto es un solo tenant) — no viene del token.
      - `roles` base configurable. La distincion real docente/alumno la da
        `usuarios_comision`/`inscripciones` por identidad (no el token). Con
        `membresia_docente` (flag `DOCENTE_POR_MEMBRESIA`) el rol `docente` no
        es base: lo recibe solo quien tiene una asignacion vigente.
      - Requiere el claim `email` (configurado en Clerk → Customize session
        token). Es la clave del matching docente y debe venir del token
        validado (no del body, que seria falsificable).
    """

    # MISMO namespace que apps/web-student/src/auth.ts::CLERK_PSEUDONYM_NAMESPACE.
    # Si cambia uno, cambiar el otro — sino el user_id del backend deja de
    # coincidir con el pseudonym del front y el docente no ve sus datos.
    CLERK_PSEUDONYM_NAMESPACE = uuid.UUID("8f9d2c4a-7b1e-5d3f-9a8c-1e2b3c4d5e6f")

    def __init__(
        self,
        config: JWTValidatorConfig,
        fixed_tenant_id: str,
        base_roles: frozenset[str],
        jwks_cache: JWKSCache | None = None,
        admin_emails: frozenset[str] = frozenset(),
        membresia_docente: MembresiaDocente | None = None,
    ) -> None:
        super().__init__(config, jwks_cache)
        self.fixed_tenant_id = fixed_tenant_id
        self.base_roles = base_roles
        # Emails (lowercase) a los que se les concede rol admin además del base.
        # Clerk solo provee `email`; este allowlist permite tener superadmins sin
        # depender de la metadata por-usuario de Clerk (que el validator ignora).
        self.admin_emails = admin_emails
        # ANV5-AUTH-001 (`DOCENTE_POR_MEMBRESIA`). None = apagado: los roles
        # base salen tal cual de `base_roles`. Con un resolvedor, `docente`
        # deja de ser rol base y lo recibe solo quien tiene una asignación
        # vigente en `usuarios_comision`.
        self.membresia_docente = membresia_docente

    async def validate(self, token: str) -> ValidatedPrincipal:
        try:
            unverified_header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as e:
            # No filtrar el detalle de decodificacion al cliente; loguear server-side.
            logger.warning("JWT header malformado (clerk): %s", e)
            raise JWTValidationError("Token inválido") from e

        kid = unverified_header.get("kid")
        alg = unverified_header.get("alg", "")
        if not kid:
            raise JWTValidationError("Token sin 'kid' en header")
        if alg != "RS256":
            raise JWTValidationError(f"Algoritmo no permitido: {alg}")

        key = await self.jwks_cache.get_key(kid)

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=["RS256"],
                issuer=self.config.issuer,
                leeway=self.config.leeway_seconds,
                options={
                    "require": ["exp", "iat", "iss", "sub"],
                    "verify_exp": True,
                    "verify_iat": True,
                    "verify_iss": True,
                    "verify_aud": False,  # Clerk no setea `aud` por defecto
                    "verify_signature": True,
                },
            )
        except jwt.ExpiredSignatureError:
            raise JWTValidationError("Token expirado")
        except jwt.InvalidIssuerError:
            # No revelar el issuer esperado al cliente; loguear server-side.
            logger.warning("JWT issuer inválido (clerk); se esperaba %s", self.config.issuer)
            raise JWTValidationError("Token inválido")
        except jwt.InvalidTokenError as e:
            logger.warning("JWT inválido (clerk): %s", e)
            raise JWTValidationError("Token inválido") from e

        clerk_sub = claims["sub"]
        email = claims.get("email")
        if not email:
            raise JWTValidationError(
                "Token de Clerk sin claim 'email' (configurar Customize session token)"
            )
        derived_user_id = str(uuid.uuid5(self.CLERK_PSEUDONYM_NAMESPACE, clerk_sub))

        email_verified = self._email_verificado(claims)
        self._exigir_email_verificado(email_verified)

        # Roles base + admin si el email está en el allowlist (panel /admin/).
        # Un email sin verificar no recibe los roles de admin (ANV5-AUTH-002):
        # el allowlist autoriza por email, y un email sin verificar lo puede
        # haber escrito cualquiera.
        roles = self.base_roles
        if self.membresia_docente is not None:
            # `docente` por membresía, no por rol base. Vale para toda cuenta,
            # también las del allowlist de admins: `superadmin` y
            # `docente_admin` ya cubren todo lo que habilita `docente`, así que
            # un admin sin asignación no lo necesita. Si el academic-service no
            # responde, `es_staff` devuelve False y el pedido sigue sin el rol.
            roles = roles - {"docente"}
            if await self.membresia_docente.es_staff(derived_user_id, self.fixed_tenant_id):
                roles = roles | {"docente"}
        if email.lower() in self.admin_emails:
            if email_verified:
                roles = roles | {"superadmin", "docente_admin"}
            else:
                logger.warning(
                    "Email del allowlist de admins sin verificar: no recibe roles de admin "
                    "(user_id=%s)",
                    derived_user_id,
                )

        return ValidatedPrincipal(
            user_id=derived_user_id,
            tenant_id=self.fixed_tenant_id,
            email=email,
            roles=roles,
            realm="clerk",
            raw_claims=claims,
            email_verified=email_verified,
        )


def extract_bearer_token(authorization_header: str | None) -> str:
    """Extrae el token del header Authorization."""
    if not authorization_header:
        raise JWTValidationError("Falta header Authorization")
    parts = authorization_header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise JWTValidationError("Formato de Authorization debe ser: Bearer <token>")
    return parts[1]
