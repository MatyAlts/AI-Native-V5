"""Tests del roundtrip de firma HMAC del gateway (defensa en profundidad)."""

from __future__ import annotations

import time

import pytest
from platform_observability import (
    FirmaGateway,
    email_respaldado_por_firma,
    sign_headers,
    sign_headers_v2,
    verificar_firma_gateway,
    verify_gateway_signature,
)
from platform_observability.gateway_trust import _canonical_message

SECRET = "test-shared-secret-do-not-use-in-prod"
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ROLES = "docente,estudiante"  # mismo formato que inyecta el gateway (sorted, csv)


def test_sign_then_verify_valido() -> None:
    """Una firma recién emitida valida correctamente."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, ts, sig) is True


def test_firma_es_hexdigest_sha256() -> None:
    """sign_headers devuelve un hexdigest de 64 chars (SHA-256)."""
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, int(time.time()))
    assert len(sig) == 64
    int(sig, 16)  # no lanza => es hex válido


def test_firma_adulterada_falla() -> None:
    """Una firma manipulada (un char distinto) no valida."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    tampered = ("0" if sig[0] != "0" else "1") + sig[1:]
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, ts, tampered) is False


@pytest.mark.parametrize(
    "field",
    ["user_id", "tenant_id", "roles", "ts"],
)
def test_payload_adulterado_falla(field: str) -> None:
    """Cambiar cualquier campo firmado invalida la firma (anti-tampering)."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    args = {
        "user_id": USER_ID,
        "tenant_id": TENANT_ID,
        "roles": ROLES,
        "ts": ts,
    }
    if field == "ts":
        args[field] = ts - 1  # type: ignore[assignment]
    else:
        args[field] = "forjado-" + str(args[field])
    assert (
        verify_gateway_signature(
            SECRET,
            args["user_id"],  # type: ignore[arg-type]
            args["tenant_id"],  # type: ignore[arg-type]
            args["roles"],  # type: ignore[arg-type]
            args["ts"],  # type: ignore[arg-type]
            sig,
        )
        is False
    )


def test_escalacion_de_roles_falla() -> None:
    """Un atacante que cambia roles a superadmin no puede revalidar la firma.

    Este es el ataque que el fix mitiga: forjar X-User-Roles contra un servicio
    interno expuesto. Sin el secreto, no puede recomputar una firma válida.
    """
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, "estudiante", ts)
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, "superadmin", ts, sig) is False


def test_ts_viejo_falla_anti_replay() -> None:
    """Una firma con ts más viejo que max_age_seconds se rechaza (anti-replay)."""
    old_ts = int(time.time()) - 600  # 10 min atrás
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, old_ts)
    assert (
        verify_gateway_signature(
            SECRET, USER_ID, TENANT_ID, ROLES, old_ts, sig, max_age_seconds=300
        )
        is False
    )


def test_ts_dentro_de_ventana_valida() -> None:
    """Una firma con ts reciente (dentro de la ventana) valida."""
    recent_ts = int(time.time()) - 60  # 1 min atrás
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, recent_ts)
    assert (
        verify_gateway_signature(
            SECRET, USER_ID, TENANT_ID, ROLES, recent_ts, sig, max_age_seconds=300
        )
        is True
    )


def test_ts_futuro_lejano_falla() -> None:
    """Un ts demasiado adelantado (más allá del skew tolerado) se rechaza."""
    future_ts = int(time.time()) + 600
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, future_ts)
    assert (
        verify_gateway_signature(
            SECRET, USER_ID, TENANT_ID, ROLES, future_ts, sig, max_age_seconds=300
        )
        is False
    )


def test_secreto_distinto_falla() -> None:
    """Una firma emitida con otro secreto no valida (gateway no autorizado)."""
    ts = int(time.time())
    sig = sign_headers("otro-secreto", USER_ID, TENANT_ID, ROLES, ts)
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, ts, sig) is False


def test_firma_vacia_falla() -> None:
    """Firma ausente (string vacío) => False, sin lanzar."""
    ts = int(time.time())
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, ts, "") is False


def test_secreto_vacio_falla() -> None:
    """Secreto vacío => False (no se puede verificar sin secreto)."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert verify_gateway_signature("", USER_ID, TENANT_ID, ROLES, ts, sig) is False


def test_ts_no_numerico_falla_sin_lanzar() -> None:
    """ts no convertible a int (ej. header basura) => False, no excepción."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, "no-soy-int", sig) is False


def test_ts_string_numerico_valida() -> None:
    """Los servicios reciben x-gateway-ts como string; verify acepta str numérico."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, str(ts), sig) is True


def test_ts_none_falla_sin_lanzar() -> None:
    """ts None (header ausente) => False, no excepción."""
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert (
        verify_gateway_signature(SECRET, USER_ID, TENANT_ID, ROLES, None, sig) is False  # type: ignore[arg-type]
    )


def test_mensaje_canonico_orden_fijo() -> None:
    """El mensaje canónico respeta el orden y separador del contrato."""
    msg = _canonical_message(USER_ID, TENANT_ID, ROLES, 1718000000)
    assert msg == f"{USER_ID}\n{TENANT_ID}\n{ROLES}\n1718000000".encode()


# ── Firma versión 2: cubre el email (ANV5-AUTH-002) ───────────────────────

EMAIL = "docente@utn.edu.ar"


def _firma_v2(ts: int, *, email: str = EMAIL, verificado: bool = True) -> str:
    return sign_headers_v2(SECRET, USER_ID, TENANT_ID, ROLES, ts, email, verificado)


def _verificar(ts: int, sig: str, **kw: object) -> FirmaGateway:
    args: dict[str, object] = {"version": "2", "email": EMAIL, "email_verified": "true"}
    args.update(kw)
    return verificar_firma_gateway(SECRET, USER_ID, TENANT_ID, ROLES, ts, sig, **args)  # type: ignore[arg-type]


def test_v2_valida_y_deja_el_email_cubierto_y_verificado() -> None:
    ts = int(time.time())
    firma = _verificar(ts, _firma_v2(ts))
    assert firma == FirmaGateway(valida=True, version=2, email_cubierto=True, email_verificado=True)
    assert firma.email_confiable


def test_v2_cambiar_el_email_invalida_la_firma() -> None:
    """El caso del hallazgo: con la firma v2, `X-User-Email` no se puede tocar."""
    ts = int(time.time())
    firma = _verificar(ts, _firma_v2(ts), email="otro@utn.edu.ar")
    assert not firma.valida
    assert not firma.email_confiable
    assert not verify_gateway_signature(
        SECRET,
        USER_ID,
        TENANT_ID,
        ROLES,
        ts,
        _firma_v2(ts),
        version="2",
        email="otro@utn.edu.ar",
        email_verified="true",
    )


def test_v2_cambiar_email_verificado_invalida_la_firma() -> None:
    ts = int(time.time())
    sig = _firma_v2(ts, verificado=False)
    assert not _verificar(ts, sig, email_verified="true").valida
    firma = _verificar(ts, sig, email_verified="false")
    assert firma.valida and firma.email_cubierto
    assert not firma.email_verificado
    assert not firma.email_confiable


def test_v2_sin_header_de_verificado_cuenta_como_no_verificado() -> None:
    ts = int(time.time())
    assert not _verificar(ts, _firma_v2(ts), email_verified=None).valida
    assert _verificar(ts, _firma_v2(ts, verificado=False), email_verified=None).valida


def test_firma_vieja_aceptada_en_transicion_pero_el_email_no_queda_cubierto() -> None:
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    for version in (None, "", "1"):
        firma = _verificar(ts, sig, version=version, accept_legacy=True)
        assert firma.valida and firma.version == 1
        assert not firma.email_cubierto
        assert not firma.email_verificado
        assert not firma.email_confiable


def test_firma_vieja_rechazada_con_la_transicion_apagada() -> None:
    ts = int(time.time())
    sig = sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)
    assert not _verificar(ts, sig, version=None, accept_legacy=False).valida
    assert not verify_gateway_signature(
        SECRET, USER_ID, TENANT_ID, ROLES, ts, sig, accept_legacy=False
    )
    # La v2 no depende de la transición.
    assert _verificar(ts, _firma_v2(ts), accept_legacy=False).valida


def test_la_version_declarada_decide_el_mensaje() -> None:
    """Una firma no vale bajo otra versión: no hay camino para degradarla."""
    ts = int(time.time())
    assert not _verificar(ts, _firma_v2(ts), version=None).valida
    assert not _verificar(ts, _firma_v2(ts), version="1").valida
    assert not _verificar(ts, sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts)).valida
    assert not _verificar(ts, _firma_v2(ts), version="3").valida


def test_v2_respeta_la_ventana_anti_replay() -> None:
    viejo = int(time.time()) - 600
    assert not _verificar(viejo, _firma_v2(viejo)).valida


def test_v2_email_no_ascii_leido_como_latin1() -> None:
    """El gateway escribe el header en UTF-8 y el servicio lo lee como latin-1."""
    ts = int(time.time())
    email = "josé@utn.edu.ar"
    sig = _firma_v2(ts, email=email)
    como_llega = email.encode("utf-8").decode("latin-1")
    assert _verificar(ts, sig, email=como_llega).valida


def test_entradas_raras_no_lanzan() -> None:
    ts = int(time.time())
    assert not _verificar(ts, _firma_v2(ts), version=object()).valida
    assert not _verificar(ts, _firma_v2(ts), email=None).valida


def test_email_respaldado_por_firma_solo_con_v2_verificada() -> None:
    ts = int(time.time())

    def respaldado(sig: str | None, **kw: object) -> bool:
        args: dict[str, object] = {"version": "2", "email": EMAIL, "email_verified": "true"}
        args.update(kw)
        return email_respaldado_por_firma(SECRET, USER_ID, TENANT_ID, ROLES, str(ts), sig, **args)  # type: ignore[arg-type]

    assert respaldado(_firma_v2(ts))
    assert not respaldado(_firma_v2(ts), email="otro@utn.edu.ar")
    assert not respaldado(_firma_v2(ts, verificado=False), email_verified="false")
    assert not respaldado(sign_headers(SECRET, USER_ID, TENANT_ID, ROLES, ts), version=None)
    assert not respaldado(None)
    assert not respaldado(_firma_v2(ts, email=""), email="")
    assert not email_respaldado_por_firma(
        "",
        USER_ID,
        TENANT_ID,
        ROLES,
        ts,
        _firma_v2(ts),
        version="2",
        email=EMAIL,
        email_verified="true",
    )
