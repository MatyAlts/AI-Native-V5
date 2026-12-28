"""Identidad entre servicios (ANV5-AUTH-003): token por emisor, tabla de roles
por emisor y firma del gateway exigida por defecto.
"""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace

import pytest
from platform_observability import (
    SERVICE_NAME_HEADER,
    SERVICE_TOKEN_HEADER,
    AjustesIdentidadServicios,
    comprobar_procedencia,
    firma_exigida,
    headers_de_servicio,
    sign_headers,
    verificar_token_interno,
)
from platform_observability.arranque import ArranqueInseguroError
from platform_observability.identidad_servicios import (
    EMISORES,
    EMISORES_ACEPTADOS,
    ROLES_INTERNOS,
    nombre_de_variable,
    tiene_token_interno,
)

SECRETO = "secreto-del-gateway-para-tests"
COMPARTIDO = "token-compartido-para-tests"
TOKEN_TUTOR = "token-propio-del-tutor"
TOKEN_CLASSIFIER = "token-propio-del-classifier"
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


class _Ajustes(AjustesIdentidadServicios):
    """Un `Settings` mínimo: los campos comunes más los que declara cada servicio."""

    service_name: str = "ctr-service"
    environment: str = "production"
    gateway_shared_secret: str = ""
    gateway_signature_accept_legacy: bool = True
    internal_service_token: str = ""


def _ajustes(**cambios: object) -> _Ajustes:
    base: dict[str, object] = {
        "gateway_shared_secret": SECRETO,
        "internal_service_token": COMPARTIDO,
    }
    base.update(cambios)
    return _Ajustes(**base)  # type: ignore[arg-type]


def _procedencia(ajustes: object, **headers: str | None):
    pedido: dict[str, str | None] = {
        "user_id": USER_ID,
        "tenant_id": TENANT_ID,
        "roles": "tutor_service",
        "ts": None,
        "signature": None,
    }
    pedido.update(headers)
    return comprobar_procedencia(ajustes, **pedido)  # type: ignore[arg-type]


# ── Cuándo se exige la firma ────────────────────────────────────────────


def test_por_defecto_se_exige_con_secreto_y_fuera_de_desarrollo() -> None:
    assert firma_exigida(_ajustes()) is True


@pytest.mark.parametrize("entorno", ["development", "dev", "test", "testing"])
def test_por_defecto_no_se_exige_en_desarrollo(entorno: str) -> None:
    assert firma_exigida(_ajustes(environment=entorno)) is False


def test_por_defecto_no_se_exige_sin_secreto() -> None:
    assert firma_exigida(_ajustes(gateway_shared_secret="")) is False


def test_la_variable_explicita_manda_en_los_dos_sentidos() -> None:
    assert firma_exigida(_ajustes(require_gateway_signature=False)) is False
    assert firma_exigida(_ajustes(environment="development", require_gateway_signature=True))


@pytest.mark.parametrize("valor", ["", "auto", " AUTO "])
def test_variable_vacia_o_auto_es_automatico(valor: str) -> None:
    assert _ajustes(require_gateway_signature=valor).require_gateway_signature is None


def test_sin_firma_ni_token_es_401_con_la_configuracion_por_defecto() -> None:
    rechazo = _procedencia(_ajustes())
    assert rechazo is not None
    assert rechazo.status == 401


def test_con_la_firma_del_gateway_entra() -> None:
    ts = int(time.time())
    firma = sign_headers(SECRETO, USER_ID, TENANT_ID, "docente", ts)
    assert _procedencia(_ajustes(), roles="docente", ts=str(ts), signature=firma) is None


def test_en_desarrollo_no_se_exige_nada() -> None:
    assert _procedencia(_ajustes(environment="development")) is None


# ── Token compartido (compatibilidad) ───────────────────────────────────


def test_el_token_compartido_sigue_valiendo_sin_firma() -> None:
    assert _procedencia(_ajustes(), token=COMPARTIDO) is None


def test_el_token_compartido_vale_si_el_emisor_no_tiene_token_cargado_aca() -> None:
    assert _procedencia(_ajustes(), token=COMPARTIDO, emisor="tutor") is None


def test_el_token_compartido_se_rechaza_en_modo_solo_por_servicio() -> None:
    ajustes = _ajustes(internal_token_solo_por_servicio=True)
    rechazo = _procedencia(ajustes, token=COMPARTIDO)
    assert rechazo is not None
    assert rechazo.status == 401
    con_nombre = _procedencia(ajustes, token=COMPARTIDO, emisor="tutor")
    assert con_nombre is not None
    assert con_nombre.status == 401


@pytest.mark.parametrize("token", [None, "", "otro"])
def test_un_token_invalido_no_prueba_nada(token: str | None) -> None:
    rechazo = _procedencia(_ajustes(), token=token)
    assert rechazo is not None
    assert rechazo.status == 401


def test_sin_token_configurado_el_token_vacio_no_es_un_bypass() -> None:
    rechazo = _procedencia(_ajustes(internal_service_token=""), token="")
    assert rechazo is not None
    assert rechazo.status == 401


# ── Token por emisor ────────────────────────────────────────────────────


def _con_tokens_por_emisor(**cambios: object) -> _Ajustes:
    return _ajustes(
        internal_service_token_tutor=TOKEN_TUTOR,
        internal_service_token_classifier=TOKEN_CLASSIFIER,
        **cambios,
    )


def test_el_emisor_entra_con_su_token_y_un_rol_de_su_tabla() -> None:
    ajustes = _con_tokens_por_emisor()
    assert _procedencia(ajustes, token=TOKEN_TUTOR, emisor="tutor") is None
    resultado = verificar_token_interno(
        ajustes, token=TOKEN_TUTOR, emisor="tutor", roles="tutor_service"
    )
    assert resultado.aceptado
    assert resultado.emisor == "tutor"


def test_el_emisor_entra_tambien_en_modo_solo_por_servicio() -> None:
    ajustes = _con_tokens_por_emisor(internal_token_solo_por_servicio=True)
    assert _procedencia(ajustes, token=TOKEN_TUTOR, emisor="tutor") is None


def test_un_emisor_no_puede_declarar_un_rol_interno_de_otro() -> None:
    rechazo = _procedencia(
        _con_tokens_por_emisor(), token=TOKEN_TUTOR, emisor="tutor", roles="classifier_worker"
    )
    assert rechazo is not None
    assert rechazo.status == 403


def test_un_emisor_que_no_reenvia_usuarios_no_puede_declarar_roles_de_usuario() -> None:
    # El tutor va al CTR siempre con `tutor_service`: no puede presentarse ahí
    # como superadmin.
    rechazo = _procedencia(
        _con_tokens_por_emisor(), token=TOKEN_TUTOR, emisor="tutor", roles="superadmin"
    )
    assert rechazo is not None
    assert rechazo.status == 403


def test_un_emisor_que_reenvia_usuarios_puede_declarar_roles_de_usuario() -> None:
    ajustes = _con_tokens_por_emisor()
    pedido = {"token": TOKEN_CLASSIFIER, "emisor": "classifier"}
    assert _procedencia(ajustes, roles="estudiante,docente", **pedido) is None
    assert _procedencia(ajustes, roles="classifier_worker", **pedido) is None
    rechazo = _procedencia(ajustes, roles="docente,tutor_service", **pedido)
    assert rechazo is not None
    assert rechazo.status == 403


def test_un_emisor_no_puede_usar_el_token_de_otro() -> None:
    ajustes = _con_tokens_por_emisor()
    rechazo = _procedencia(ajustes, token=TOKEN_CLASSIFIER, emisor="tutor")
    assert rechazo is not None
    assert rechazo.status == 401


def test_con_token_propio_cargado_el_compartido_no_sirve_para_ese_emisor() -> None:
    rechazo = _procedencia(_con_tokens_por_emisor(), token=COMPARTIDO, emisor="tutor")
    assert rechazo is not None
    assert rechazo.status == 401


def test_un_emisor_que_el_receptor_no_espera_no_entra() -> None:
    # Nadie llama por HTTP al analytics-service.
    ajustes = _con_tokens_por_emisor(service_name="analytics-service")
    rechazo = _procedencia(ajustes, token=TOKEN_TUTOR, emisor="tutor", roles="")
    assert rechazo is not None
    assert rechazo.status == 403


def test_el_nombre_del_emisor_no_distingue_mayusculas() -> None:
    assert _procedencia(_con_tokens_por_emisor(), token=TOKEN_TUTOR, emisor=" Tutor ") is None


def test_un_nombre_que_no_es_texto_se_trata_como_ausente() -> None:
    ajustes = _con_tokens_por_emisor()
    resultado = verificar_token_interno(
        ajustes,
        token=COMPARTIDO,
        emisor=object(),  # type: ignore[arg-type]
        roles="",
    )
    assert resultado.aceptado
    assert resultado.emisor is None


# ── Lo que manda el emisor ──────────────────────────────────────────────


def test_el_emisor_manda_su_token_y_su_nombre_si_lo_tiene() -> None:
    headers = headers_de_servicio(_con_tokens_por_emisor(), "tutor")
    assert headers == {SERVICE_TOKEN_HEADER: TOKEN_TUTOR, SERVICE_NAME_HEADER: "tutor"}


def test_el_emisor_sin_token_propio_manda_el_compartido_sin_nombre() -> None:
    assert headers_de_servicio(_ajustes(), "tutor") == {SERVICE_TOKEN_HEADER: COMPARTIDO}


def test_el_emisor_sin_ningun_token_no_manda_nada() -> None:
    assert headers_de_servicio(_ajustes(internal_service_token=""), "tutor") == {}


def test_tiene_token_interno() -> None:
    assert tiene_token_interno(_ajustes())
    assert not tiene_token_interno(_ajustes(internal_service_token=""))
    assert tiene_token_interno(
        _ajustes(internal_service_token="", internal_service_token_tutor=TOKEN_TUTOR)
    )


# ── La tabla ────────────────────────────────────────────────────────────


def test_la_tabla_solo_nombra_emisores_y_roles_conocidos() -> None:
    for receptor, emisores in EMISORES_ACEPTADOS.items():
        for emisor, permiso in emisores.items():
            assert emisor in EMISORES, (receptor, emisor)
            assert permiso.roles_internos <= ROLES_INTERNOS, (receptor, emisor)


def test_cada_emisor_tiene_su_campo_de_configuracion() -> None:
    for emisor in EMISORES:
        assert f"internal_service_token_{emisor}" in AjustesIdentidadServicios.model_fields
        assert nombre_de_variable(emisor) == f"INTERNAL_SERVICE_TOKEN_{emisor.upper()}"


def test_ningun_emisor_puede_declarar_el_rol_interno_de_otro_servicio() -> None:
    """El rol de la cuenta de un servicio solo lo declara ese servicio."""
    duenio = {
        "academic_service": "academic",
        "classifier_worker": "classifier",
        "correccion_ia": "evaluation",
        "execution_service": "execution",
        "tutor_service": "tutor",
    }
    assert set(duenio) == set(ROLES_INTERNOS)
    for receptor, emisores in EMISORES_ACEPTADOS.items():
        for emisor, permiso in emisores.items():
            for rol in permiso.roles_internos:
                assert duenio[rol] == emisor, (receptor, emisor, rol)


# ── Arranque ────────────────────────────────────────────────────────────


def test_sin_secreto_fuera_de_desarrollo_arranca_con_aviso(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        _ajustes(gateway_shared_secret="")
    assert "NO puede comprobar la procedencia" in caplog.text


def test_sin_secreto_y_arranque_estricto_no_arranca() -> None:
    with pytest.raises(ArranqueInseguroError) as exc:
        _ajustes(gateway_shared_secret="", gateway_signature_strict_startup=True)
    assert "GATEWAY_SHARED_SECRET" in str(exc.value)


def test_el_arranque_estricto_no_corta_desarrollo() -> None:
    _ajustes(
        gateway_shared_secret="",
        gateway_signature_strict_startup=True,
        environment="development",
    )


def test_avisa_que_sigue_activo_el_token_compartido(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _con_tokens_por_emisor()
    assert "sigue activo el token compartido" in caplog.text


def test_en_modo_solo_por_servicio_avisa_que_emisores_faltan(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        _ajustes(internal_token_solo_por_servicio=True, internal_service_token_tutor=TOKEN_TUTOR)
    assert "INTERNAL_SERVICE_TOKEN_CLASSIFIER" in caplog.text
    assert "INTERNAL_SERVICE_TOKEN_TUTOR" not in caplog.text
    assert "sigue activo" not in caplog.text


def test_avisa_si_exige_firma_y_no_tiene_ningun_token_interno(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        _ajustes(internal_service_token="")
    assert "no hay ningún token interno" in caplog.text


def test_los_avisos_no_muestran_valores(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _con_tokens_por_emisor(require_gateway_signature=False)
        _con_tokens_por_emisor(internal_token_solo_por_servicio=True)
    for valor in (SECRETO, COMPARTIDO, TOKEN_TUTOR, TOKEN_CLASSIFIER):
        assert valor not in caplog.text


def test_en_desarrollo_no_hay_avisos(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        _ajustes(environment="development", gateway_shared_secret="")
    assert caplog.text == ""


def test_funciona_con_cualquier_objeto_de_ajustes() -> None:
    """Los helpers leen atributos: sirven con un `settings` parcheado en un test."""
    ajustes = SimpleNamespace(
        service_name="ctr-service",
        environment="production",
        gateway_shared_secret=SECRETO,
        internal_service_token=COMPARTIDO,
    )
    assert firma_exigida(ajustes)
    assert _procedencia(ajustes, token=COMPARTIDO) is None
