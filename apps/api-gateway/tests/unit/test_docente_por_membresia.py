"""ANV5-AUTH-001: con `DOCENTE_POR_MEMBRESIA` el rol `docente` sale de la membresía.

Apagado (default) el gateway emite los roles de `CLERK_BASE_ROLES` tal cual,
como siempre. Prendido, `docente` deja de ser rol base: lo recibe solo quien
tiene una asignación vigente en `usuarios_comision`, que el gateway le pregunta
al academic-service con el token interno.

Qué fijan estos tests:

  - Apagado no cambia nada y no se le pregunta nada al academic-service.
  - Prendido: sin asignación, solo `estudiante`; con asignación, `docente`.
  - Si el academic-service no responde, el pedido sigue sin `docente` (falla
    cerrado), salvo un valor guardado que venció hace poco.
  - La caché evita el segundo pedido y tiene tamaño acotado.
  - Después de `POST /api/v1/users/me/profile` (donde se atan por email las
    asignaciones de un docente recién invitado) se vuelve a preguntar.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import jwt
import pytest
from api_gateway.config import Settings
from api_gateway.middleware.jwt_auth import JWTMiddleware
from api_gateway.routes.proxy import ROUTE_MAP
from api_gateway.services import membresia_docente as modulo
from api_gateway.services.jwt_validator import ClerkJWTValidator, JWTValidatorConfig
from api_gateway.services.membresia_docente import (
    RUTA_STAFF_VIGENTE,
    MembresiaDocente,
    MembresiaDocenteConfig,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

ISSUER = "https://clerk.test.local"
TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ADMIN = "coordinacion@utn.edu.ar"
TOKEN_INTERNO = "token-interno-para-tests"
ACADEMIC = "http://academic.test"
BASE = frozenset({"estudiante", "docente"})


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


def _token(par_rsa: dict[str, Any], *, sub: str = "user_x", email: str = "ana@utn.edu.ar") -> str:
    ahora = int(time.time())
    claims = {
        "sub": sub,
        "email": email,
        "email_verified": True,
        "iss": ISSUER,
        "iat": ahora,
        "exp": ahora + 300,
    }
    return jwt.encode(claims, par_rsa["private_pem"], algorithm="RS256", headers={"kid": "k1"})


class _Academic:
    """Doble del academic-service: cuenta los pedidos y contesta lo que se le diga."""

    def __init__(self, respuesta: Any = False) -> None:
        self.respuesta = respuesta
        self.pedidos: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        r = self.respuesta
        if isinstance(r, Exception):
            raise r
        if isinstance(r, httpx.Response):
            return r
        return httpx.Response(200, json={"es_staff": r})


def _membresia(academic: _Academic, **cambios: Any) -> MembresiaDocente:
    config = MembresiaDocenteConfig(
        academic_service_url=ACADEMIC,
        internal_service_token=TOKEN_INTERNO,
        **cambios,
    )
    return MembresiaDocente(config, transport=httpx.MockTransport(academic))


def _clerk(
    par_rsa: dict[str, Any],
    membresia: MembresiaDocente | None,
    *,
    base: frozenset[str] = BASE,
) -> ClerkJWTValidator:
    return ClerkJWTValidator(
        config=JWTValidatorConfig(issuer=ISSUER, audience="", jwks_uri=""),
        fixed_tenant_id=TENANT,
        base_roles=base,
        jwks_cache=_CacheFalsa(par_rsa["public_pem"]),  # type: ignore[arg-type]
        admin_emails=frozenset({ADMIN}),
        membresia_docente=membresia,
    )


class _Reloj:
    """Reloj monotónico que el test adelanta a mano."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def monotonic(self) -> float:
        return self.ahora


@pytest.fixture
def reloj(monkeypatch: pytest.MonkeyPatch) -> _Reloj:
    r = _Reloj()
    monkeypatch.setattr(modulo.time, "monotonic", r.monotonic)
    return r


# ── Flag apagado: exactamente lo de hoy ────────────────────────────────


def test_el_flag_esta_apagado_por_default() -> None:
    assert Settings.model_fields["docente_por_membresia"].default is False


async def test_apagado_toda_cuenta_recibe_los_roles_base_como_hoy(par_rsa) -> None:
    principal = await _clerk(par_rsa, None).validate(_token(par_rsa))
    assert principal.roles == {"estudiante", "docente"}


async def test_apagado_el_admin_recibe_base_mas_admin_como_hoy(par_rsa) -> None:
    principal = await _clerk(par_rsa, None).validate(_token(par_rsa, email=ADMIN))
    assert principal.roles == {"estudiante", "docente", "superadmin", "docente_admin"}


def test_apagado_el_gateway_no_arma_el_resolvedor_de_membresia() -> None:
    """Con la configuración por default el módulo no crea nada que pregunte."""
    from api_gateway import main

    assert main.settings.docente_por_membresia is False
    assert main._membresia_docente is None


# ── Flag prendido ──────────────────────────────────────────────────────


async def test_prendido_sin_asignacion_recibe_solo_estudiante(par_rsa) -> None:
    academic = _Academic(False)
    principal = await _clerk(par_rsa, _membresia(academic)).validate(_token(par_rsa))
    assert principal.roles == {"estudiante"}
    assert len(academic.pedidos) == 1


async def test_prendido_con_asignacion_vigente_recibe_docente(par_rsa) -> None:
    academic = _Academic(True)
    principal = await _clerk(par_rsa, _membresia(academic)).validate(_token(par_rsa))
    assert principal.roles == {"estudiante", "docente"}


async def test_prendido_docente_se_agrega_aunque_no_este_en_los_roles_base(par_rsa) -> None:
    """Con `CLERK_BASE_ROLES=estudiante` el rol igual sale de la membresía."""
    validador = _clerk(par_rsa, _membresia(_Academic(True)), base=frozenset({"estudiante"}))
    principal = await validador.validate(_token(par_rsa))
    assert principal.roles == {"estudiante", "docente"}


async def test_prendido_el_admin_conserva_sus_roles_de_admin(par_rsa) -> None:
    """Los roles de admin salen del allowlist, como siempre. `docente`, de la
    membresía: `docente_admin` y `superadmin` ya cubren lo que habilita."""
    sin = await _clerk(par_rsa, _membresia(_Academic(False))).validate(_token(par_rsa, email=ADMIN))
    assert sin.roles == {"estudiante", "superadmin", "docente_admin"}
    con = await _clerk(par_rsa, _membresia(_Academic(True))).validate(_token(par_rsa, email=ADMIN))
    assert con.roles == {"estudiante", "docente", "superadmin", "docente_admin"}


async def test_el_pedido_va_a_la_ruta_interna_con_token_y_tenant(par_rsa) -> None:
    academic = _Academic(True)
    principal = await _clerk(par_rsa, _membresia(academic)).validate(_token(par_rsa))
    pedido = academic.pedidos[0]
    assert pedido.method == "GET"
    assert pedido.url.path == RUTA_STAFF_VIGENTE
    assert pedido.url.params["user_id"] == principal.user_id
    assert pedido.headers["x-tenant-id"] == TENANT
    assert pedido.headers["x-internal-service-token"] == TOKEN_INTERNO
    # No viaja ninguna identidad de persona ni roles: pregunta un servicio.
    assert "x-user-roles" not in pedido.headers
    assert "authorization" not in pedido.headers


# ── El academic-service no responde: falla cerrado ─────────────────────


@pytest.mark.parametrize(
    "respuesta",
    [
        httpx.ConnectError("caido"),
        httpx.ReadTimeout("lento"),
        httpx.Response(500),
        httpx.Response(401),
        httpx.Response(404),
        httpx.Response(200, text="no es json"),
        httpx.Response(200, json={"otra": True}),
        httpx.Response(200, json={"es_staff": "true"}),
        httpx.Response(200, json={"es_staff": 1}),
        httpx.Response(200, json=[True]),
    ],
)
async def test_academic_caido_o_respuesta_rara_no_da_docente(par_rsa, respuesta) -> None:
    academic = _Academic(respuesta)
    principal = await _clerk(par_rsa, _membresia(academic)).validate(_token(par_rsa))
    # El pedido NO se rechaza: sigue como estudiante.
    assert principal.roles == {"estudiante"}


async def test_sin_token_interno_no_se_pregunta_y_no_hay_docente() -> None:
    academic = _Academic(True)
    membresia = MembresiaDocente(
        MembresiaDocenteConfig(academic_service_url=ACADEMIC, internal_service_token=""),
        transport=httpx.MockTransport(academic),
    )
    assert await membresia.es_staff("u1", TENANT) is False
    assert academic.pedidos == []


async def test_un_fallo_no_se_guarda_como_respuesta(reloj: _Reloj) -> None:
    """Pasada la pausa se vuelve a preguntar: un corte no deja un «no» pegado."""
    academic = _Academic(httpx.ConnectError("caido"))
    membresia = _membresia(academic, pausa_tras_fallo_seconds=5.0)
    assert await membresia.es_staff("u1", TENANT) is False
    academic.respuesta = True
    reloj.ahora += 5.1
    assert await membresia.es_staff("u1", TENANT) is True


async def test_tras_un_fallo_no_se_insiste_durante_la_pausa(reloj: _Reloj) -> None:
    """Con el academic-service caído no se paga su timeout en cada pedido."""
    academic = _Academic(httpx.ConnectError("caido"))
    membresia = _membresia(academic, pausa_tras_fallo_seconds=5.0)
    for usuario in ("u1", "u2", "u3", "u1"):
        assert await membresia.es_staff(usuario, TENANT) is False
    assert len(academic.pedidos) == 1


async def test_valor_vencido_hace_poco_se_usa_si_academic_no_responde(reloj: _Reloj) -> None:
    academic = _Academic(True)
    membresia = _membresia(academic, ttl_seconds=60.0, stale_seconds=120.0)
    assert await membresia.es_staff("u1", TENANT) is True

    academic.respuesta = httpx.ConnectError("caido")
    reloj.ahora += 60.0 + 100.0  # vencido hace 100 s: dentro del margen
    assert await membresia.es_staff("u1", TENANT) is True


async def test_valor_vencido_hace_mucho_no_se_usa(reloj: _Reloj) -> None:
    academic = _Academic(True)
    membresia = _membresia(academic, ttl_seconds=60.0, stale_seconds=120.0)
    assert await membresia.es_staff("u1", TENANT) is True

    academic.respuesta = httpx.ConnectError("caido")
    reloj.ahora += 60.0 + 121.0  # fuera del margen: falla cerrado
    assert await membresia.es_staff("u1", TENANT) is False


async def test_con_margen_cero_un_valor_vencido_nunca_se_usa(reloj: _Reloj) -> None:
    academic = _Academic(True)
    membresia = _membresia(academic, ttl_seconds=60.0, stale_seconds=0.0)
    assert await membresia.es_staff("u1", TENANT) is True
    academic.respuesta = httpx.ConnectError("caido")
    reloj.ahora += 60.1
    assert await membresia.es_staff("u1", TENANT) is False


# ── Caché ──────────────────────────────────────────────────────────────


async def test_la_cache_evita_el_segundo_pedido(par_rsa) -> None:
    academic = _Academic(True)
    validador = _clerk(par_rsa, _membresia(academic))
    for _ in range(5):
        principal = await validador.validate(_token(par_rsa))
        assert "docente" in principal.roles
    assert len(academic.pedidos) == 1


async def test_el_no_tambien_se_guarda(par_rsa) -> None:
    """Un alumno no cuesta un pedido al academic-service por request."""
    academic = _Academic(False)
    validador = _clerk(par_rsa, _membresia(academic))
    for _ in range(5):
        await validador.validate(_token(par_rsa))
    assert len(academic.pedidos) == 1


async def test_la_cache_es_por_usuario(par_rsa) -> None:
    academic = _Academic(False)
    validador = _clerk(par_rsa, _membresia(academic))
    await validador.validate(_token(par_rsa, sub="user_a"))
    await validador.validate(_token(par_rsa, sub="user_b"))
    assert len(academic.pedidos) == 2


async def test_vencida_la_cache_se_vuelve_a_preguntar(reloj: _Reloj) -> None:
    """Quien pierde la asignación deja de recibir `docente` al vencer la caché."""
    academic = _Academic(True)
    membresia = _membresia(academic, ttl_seconds=60.0)
    assert await membresia.es_staff("u1", TENANT) is True
    academic.respuesta = False
    reloj.ahora += 59.0
    assert await membresia.es_staff("u1", TENANT) is True
    reloj.ahora += 2.0
    assert await membresia.es_staff("u1", TENANT) is False
    assert len(academic.pedidos) == 2


async def test_la_cache_tiene_tamano_acotado() -> None:
    academic = _Academic(False)
    membresia = _membresia(academic, max_entries=3)
    for i in range(10):
        await membresia.es_staff(f"u{i}", TENANT)
    assert len(membresia._cache) == 3
    # Quedan las más nuevas; la más vieja se vuelve a preguntar.
    await membresia.es_staff("u9", TENANT)
    assert len(academic.pedidos) == 10
    await membresia.es_staff("u0", TENANT)
    assert len(academic.pedidos) == 11


async def test_pedidos_a_la_vez_del_mismo_usuario_comparten_una_consulta() -> None:
    llegaron = 0
    soltar = asyncio.Event()

    async def lento(request: httpx.Request) -> httpx.Response:
        nonlocal llegaron
        llegaron += 1
        await soltar.wait()
        return httpx.Response(200, json={"es_staff": True})

    membresia = MembresiaDocente(
        MembresiaDocenteConfig(academic_service_url=ACADEMIC, internal_service_token=TOKEN_INTERNO),
        transport=httpx.MockTransport(lento),
    )
    tareas = [asyncio.ensure_future(membresia.es_staff("u1", TENANT)) for _ in range(8)]
    await asyncio.sleep(0.01)
    soltar.set()
    assert await asyncio.gather(*tareas) == [True] * 8
    assert llegaron == 1


async def test_olvidar_hace_que_se_vuelva_a_preguntar() -> None:
    academic = _Academic(False)
    membresia = _membresia(academic)
    assert await membresia.es_staff("u1", TENANT) is False
    academic.respuesta = True
    membresia.olvidar("u1", TENANT)
    assert await membresia.es_staff("u1", TENANT) is True


# ── Middleware: lo que leen los servicios ──────────────────────────────


def _app(validador: ClerkJWTValidator) -> TestClient:
    async def eco(request):
        return JSONResponse({"roles": request.headers.get("x-user-roles")})

    async def falla(request):
        return JSONResponse({"detail": "no"}, status_code=500)

    app = Starlette(
        routes=[
            Route("/api/v1/algo", eco),
            Route("/api/v1/users/me/profile", eco, methods=["POST", "GET"]),
            Route("/api/v1/users/me/profile-roto", falla, methods=["POST"]),
        ]
    )
    app.add_middleware(JWTMiddleware, validator=validador)
    return TestClient(app)


def test_el_header_de_roles_sale_sin_docente_para_quien_no_tiene_asignacion(par_rsa) -> None:
    cliente = _app(_clerk(par_rsa, _membresia(_Academic(False))))
    r = cliente.get(
        "/api/v1/algo",
        # Lo que mande el cliente no cuenta: el gateway pisa el header.
        headers={"Authorization": f"Bearer {_token(par_rsa)}", "X-User-Roles": "docente"},
    )
    assert r.json() == {"roles": "estudiante"}


def test_apagado_el_header_de_roles_es_el_de_hoy(par_rsa) -> None:
    cliente = _app(_clerk(par_rsa, None))
    r = cliente.get("/api/v1/algo", headers={"Authorization": f"Bearer {_token(par_rsa)}"})
    assert r.json() == {"roles": "docente,estudiante"}


def test_docente_recien_invitado_recibe_el_rol_en_el_pedido_siguiente_al_perfil(par_rsa) -> None:
    """Orden real del primer ingreso de un docente invitado por email.

    1. Su primer pedido es `POST /users/me/profile`. Todavía no tiene la
       asignación atada: llega sin `docente` (esa ruta no pide rol).
    2. El academic-service ata la asignación en ese pedido.
    3. El gateway descarta el «no» guardado: el pedido siguiente ya trae
       `docente`, sin esperar a que venza la caché.
    """
    academic = _Academic(False)
    cliente = _app(_clerk(par_rsa, _membresia(academic)))
    auth = {"Authorization": f"Bearer {_token(par_rsa)}"}

    assert cliente.post("/api/v1/users/me/profile", headers=auth).json() == {"roles": "estudiante"}
    academic.respuesta = True  # el academic-service ató la asignación
    assert cliente.get("/api/v1/algo", headers=auth).json() == {"roles": "docente,estudiante"}
    assert len(academic.pedidos) == 2


def test_solo_el_post_exitoso_del_perfil_descarta_lo_guardado(par_rsa) -> None:
    academic = _Academic(False)
    cliente = _app(_clerk(par_rsa, _membresia(academic)))
    auth = {"Authorization": f"Bearer {_token(par_rsa)}"}

    cliente.get("/api/v1/algo", headers=auth)
    cliente.get("/api/v1/users/me/profile", headers=auth)
    cliente.post("/api/v1/users/me/profile-roto", headers=auth)
    cliente.get("/api/v1/algo", headers=auth)
    assert len(academic.pedidos) == 1


# ── Configuración y alcance ────────────────────────────────────────────


def test_prendido_sin_token_interno_no_arranca_fuera_de_desarrollo() -> None:
    comunes = {
        "environment": "production",
        "jwt_issuer": ISSUER,
        "gateway_shared_secret": "x" * 32,
        "dev_trust_headers": False,
        "_env_file": None,
    }
    with pytest.raises(Exception, match="INTERNAL_SERVICE_TOKEN"):
        Settings(docente_por_membresia=True, internal_service_token="", **comunes)
    # Con el token arranca, y apagado no hace falta el token.
    Settings(docente_por_membresia=True, internal_service_token=TOKEN_INTERNO, **comunes)
    Settings(docente_por_membresia=False, internal_service_token="", **comunes)


def test_la_ruta_interna_no_se_alcanza_por_el_gateway() -> None:
    """Ningún prefijo del `ROUTE_MAP` cubre `/api/v1/interno`."""
    for prefijo in ROUTE_MAP:
        assert not (RUTA_STAFF_VIGENTE + "/").startswith(prefijo.rstrip("/") + "/"), prefijo
