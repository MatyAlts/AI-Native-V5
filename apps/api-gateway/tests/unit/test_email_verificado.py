"""ANV5-AUTH-002: el email del token solo vale si está verificado.

El gateway resuelve si el email sirve para vincular o autorizar y manda ese
resultado, firmado, a los servicios:

  - claim presente y verdadero => confiable.
  - claim presente y falso => no confiable (no da admin por el allowlist).
  - claim ausente => apagado `EMAIL_VERIFIED_REQUIRED` (default) se comporta
    como antes.
  - con `EMAIL_VERIFIED_REQUIRED` prendido, un token sin el claim o con el claim
    falso no entra.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from typing import Any

import jwt
import pytest
from api_gateway.middleware.jwt_auth import JWTMiddleware
from api_gateway.services.jwt_validator import (
    ClerkJWTValidator,
    JWTValidationError,
    JWTValidator,
    JWTValidatorConfig,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from platform_observability import verificar_firma_gateway
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

ISSUER = "https://clerk.test.local"
TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ADMIN = "coordinacion@utn.edu.ar"
SECRETO = "gateway-secret-para-tests"
ROLES_ADMIN = {"superadmin", "docente_admin"}
SIN_CLAIM = object()


@pytest.fixture(scope="module")
def par_rsa() -> dict[str, Any]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return {
        "private_pem": key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode(),
        "public_pem": key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode(),
    }


class _CacheFalsa:
    def __init__(self, public_pem: str) -> None:
        self._pem = public_pem

    async def get_key(self, kid: str):
        from cryptography.hazmat.primitives.serialization import load_pem_public_key

        return load_pem_public_key(self._pem.encode())


def _token(par_rsa: dict[str, Any], *, verificado: Any, claim: str = "email_verified") -> str:
    ahora = int(time.time())
    claims: dict[str, Any] = {
        "sub": "user_x",
        "email": ADMIN,
        "iss": ISSUER,
        "iat": ahora,
        "exp": ahora + 300,
        "tenant_id": TENANT,
    }
    if verificado is not SIN_CLAIM:
        claims[claim] = verificado
    return jwt.encode(claims, par_rsa["private_pem"], algorithm="RS256", headers={"kid": "k1"})


def _clerk(
    par_rsa: dict[str, Any], *, requerido: bool = False, claim: str = "email_verified"
) -> ClerkJWTValidator:
    return ClerkJWTValidator(
        config=JWTValidatorConfig(
            issuer=ISSUER,
            audience="",
            jwks_uri=f"{ISSUER}/.well-known/jwks.json",
            email_verified_claim=claim,
            email_verified_required=requerido,
        ),
        fixed_tenant_id=TENANT,
        base_roles=frozenset({"estudiante", "docente"}),
        admin_emails=frozenset({ADMIN}),
        jwks_cache=_CacheFalsa(par_rsa["public_pem"]),  # type: ignore[arg-type]
    )


@pytest.mark.parametrize("valor", [True, "true"])
async def test_claim_verdadero_es_confiable_y_da_admin(par_rsa: dict[str, Any], valor: Any) -> None:
    principal = await _clerk(par_rsa, requerido=True).validate(_token(par_rsa, verificado=valor))
    assert principal.email_verified is True
    assert principal.roles >= ROLES_ADMIN


@pytest.mark.parametrize("valor", [False, "false", 0, "si"])
async def test_claim_falso_con_el_setting_apagado_entra_sin_admin(
    par_rsa: dict[str, Any], valor: Any
) -> None:
    """Con el claim presente manda su valor: la cuenta entra, sin confianza en el email."""
    principal = await _clerk(par_rsa, requerido=False).validate(_token(par_rsa, verificado=valor))
    assert principal.email_verified is False
    assert not (principal.roles & ROLES_ADMIN)
    assert principal.roles == frozenset({"estudiante", "docente"})


async def test_claim_ausente_y_setting_apagado_se_comporta_como_antes(
    par_rsa: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    validador = _clerk(par_rsa, requerido=False)
    with caplog.at_level("WARNING"):
        principal = await validador.validate(_token(par_rsa, verificado=SIN_CLAIM))
        await validador.validate(_token(par_rsa, verificado=SIN_CLAIM))
    assert principal.email_verified is True
    assert principal.roles >= ROLES_ADMIN
    avisos = [r for r in caplog.records if "EMAIL_VERIFIED_REQUIRED" in r.getMessage()]
    assert len(avisos) == 1, "el aviso de claim ausente sale una sola vez"
    assert ADMIN not in avisos[0].getMessage()


@pytest.mark.parametrize("valor", [SIN_CLAIM, False, "false"])
async def test_con_el_setting_prendido_sin_email_verificado_no_entra(
    par_rsa: dict[str, Any], valor: Any
) -> None:
    with pytest.raises(JWTValidationError):
        await _clerk(par_rsa, requerido=True).validate(_token(par_rsa, verificado=valor))


async def test_el_nombre_del_claim_es_configurable(par_rsa: dict[str, Any]) -> None:
    validador = _clerk(par_rsa, requerido=True, claim="correo_verificado")
    si = await validador.validate(_token(par_rsa, verificado=True, claim="correo_verificado"))
    assert si.email_verified is True
    with pytest.raises(JWTValidationError):
        await validador.validate(_token(par_rsa, verificado=True, claim="email_verified"))


async def test_validador_keycloak_resuelve_igual(par_rsa: dict[str, Any]) -> None:
    validador = JWTValidator(
        config=JWTValidatorConfig(
            issuer=ISSUER, audience="", jwks_uri="x", email_verified_required=True
        ),
        jwks_cache=_CacheFalsa(par_rsa["public_pem"]),  # type: ignore[arg-type]
    )
    assert validador._build_principal({"sub": "s", "tenant_id": TENANT}).email_verified is False
    assert (
        validador._build_principal(
            {"sub": "s", "tenant_id": TENANT, "email_verified": True}
        ).email_verified
        is True
    )


async def test_validador_keycloak_con_el_setting_prendido_no_deja_entrar(
    par_rsa: dict[str, Any],
) -> None:
    def validador(requerido: bool) -> JWTValidator:
        return JWTValidator(
            config=JWTValidatorConfig(
                issuer=ISSUER,
                audience="platform-backend",
                jwks_uri="x",
                email_verified_required=requerido,
            ),
            jwks_cache=_CacheFalsa(par_rsa["public_pem"]),  # type: ignore[arg-type]
        )

    def token(**extra: Any) -> str:
        ahora = int(time.time())
        claims = {"sub": "s", "tenant_id": TENANT, "iss": ISSUER, "aud": "platform-backend"}
        claims |= {"iat": ahora, "exp": ahora + 300} | extra
        return jwt.encode(claims, par_rsa["private_pem"], algorithm="RS256", headers={"kid": "k1"})

    assert (await validador(False).validate(token())).email_verified is True
    assert (await validador(True).validate(token(email_verified=True))).email_verified is True
    with pytest.raises(JWTValidationError):
        await validador(True).validate(token())


@pytest.mark.parametrize(("verificado", "status"), [(SIN_CLAIM, 401), (True, 200)])
def test_por_http_con_el_setting_prendido(
    par_rsa: dict[str, Any], verificado: Any, status: int
) -> None:
    app = Starlette(routes=[Route("/eco", _eco)])
    app.add_middleware(JWTMiddleware, validator=_clerk(par_rsa, requerido=True))
    token = _token(par_rsa, verificado=verificado)
    resp = TestClient(app).get("/eco", headers={"authorization": f"Bearer {token}"})
    assert resp.status_code == status


# ── Lo que viaja a los servicios ──────────────────────────────────────────


@dataclass(frozen=True)
class _Principal:
    user_id: str = "b1b1b1b1-0001-0001-0001-000000000001"
    tenant_id: str = TENANT
    email: str = ADMIN
    roles: frozenset[str] = frozenset({"docente", "estudiante"})
    realm: str = "clerk"
    email_verified: bool = False


class _ValidadorFijo:
    def __init__(self, principal: _Principal) -> None:
        self.principal = principal

    async def validate(self, token: str) -> _Principal:
        return self.principal


async def _eco(request):
    return JSONResponse({k.lower(): v for k, v in request.headers.items()})


def _headers_que_llegan(
    principal: _Principal, *, emitir_vieja: bool = True, **del_cliente: str
) -> dict[str, str]:
    app = Starlette(routes=[Route("/eco", _eco)])
    app.add_middleware(
        JWTMiddleware,
        validator=_ValidadorFijo(principal),
        gateway_shared_secret=SECRETO,
        emit_legacy_signature=emitir_vieja,
    )
    resp = TestClient(app).get("/eco", headers={"authorization": "Bearer t", **del_cliente})
    assert resp.status_code == 200
    return resp.json()


def _verificar(h: dict[str, str], *, accept_legacy: bool = False, **cambios: str):
    datos = {**h, **cambios}
    return verificar_firma_gateway(
        SECRETO,
        datos["x-user-id"],
        datos["x-tenant-id"],
        datos["x-user-roles"],
        datos["x-gateway-ts"],  # type: ignore[arg-type]
        datos.get("x-gateway-signature", ""),
        signature_v2=datos.get("x-gateway-signature-v2"),
        email=datos["x-user-email"],
        email_verified=datos.get("x-user-email-verified"),
        accept_legacy=accept_legacy,
    )


@pytest.mark.parametrize("verificado", [True, False])
def test_el_gateway_firma_v2_con_el_email_y_el_resultado(verificado: bool) -> None:
    h = _headers_que_llegan(_Principal(email_verified=verificado))
    assert h["x-user-email-verified"] == ("true" if verificado else "false")
    firma = _verificar(h)
    assert firma.valida and firma.version == 2 and firma.email_cubierto
    assert firma.email_confiable is verificado


def test_en_transicion_manda_tambien_la_firma_vieja_igual_que_antes() -> None:
    """Un servicio con el verificador viejo (mensaje viejo sobre
    `X-Gateway-Signature`) sigue aceptando lo que emite el gateway nuevo."""
    h = _headers_que_llegan(_Principal(email_verified=True))
    mensaje_viejo = (
        f"{h['x-user-id']}\n{h['x-tenant-id']}\n{h['x-user-roles']}\n{h['x-gateway-ts']}"
    )
    esperada = hmac.new(SECRETO.encode(), mensaje_viejo.encode(), hashlib.sha256).hexdigest()
    assert h["x-gateway-signature"] == esperada
    assert h["x-gateway-signature-v2"] != h["x-gateway-signature"]


def test_con_la_emision_vieja_apagada_solo_viaja_la_v2() -> None:
    h = _headers_que_llegan(_Principal(email_verified=True), emitir_vieja=False)
    assert "x-gateway-signature" not in h
    assert _verificar(h).email_confiable


def test_cambiar_el_email_despues_del_gateway_invalida_la_firma() -> None:
    """Aunque la firma vieja siga siendo válida, la v2 manda y rechaza."""
    h = _headers_que_llegan(_Principal(email_verified=True))
    assert not _verificar(h, accept_legacy=True, **{"x-user-email": "otro@utn.edu.ar"}).valida
    sin_verificar = _headers_que_llegan(_Principal(email_verified=False))
    assert not _verificar(
        sin_verificar, accept_legacy=True, **{"x-user-email-verified": "true"}
    ).valida


def test_el_cliente_no_puede_declararse_verificado_ni_mandar_firmas() -> None:
    h = _headers_que_llegan(
        _Principal(email_verified=False),
        **{
            "x-user-email-verified": "true",
            "x-gateway-signature-v2": "f" * 64,
            "x-gateway-signature": "f" * 64,
            "x-user-email": "otro@utn.edu.ar",
        },
    )
    assert h["x-user-email-verified"] == "false"
    assert h["x-gateway-signature-v2"] != "f" * 64
    assert h["x-gateway-signature"] != "f" * 64
    assert h["x-user-email"] == ADMIN
    assert _verificar(h).valida


def test_sin_emision_vieja_tampoco_pasa_la_firma_vieja_del_cliente() -> None:
    h = _headers_que_llegan(_Principal(), emitir_vieja=False, **{"x-gateway-signature": "f" * 64})
    assert "x-gateway-signature" not in h
