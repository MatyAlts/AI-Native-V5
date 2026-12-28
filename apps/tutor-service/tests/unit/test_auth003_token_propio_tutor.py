"""Token propio del tutor y del execution-service (ANV5-AUTH-003).

Dos cosas del tutor que no pasan por `get_current_user`: lo que manda cuando
llama a otro servicio, y quién puede reportar casos ocultos en `/run-tests`.
"""

from __future__ import annotations

import pytest
from platform_observability import SERVICE_NAME_HEADER, SERVICE_TOKEN_HEADER
from tutor_service.config import settings
from tutor_service.routes.episodes import _es_emisor_interno
from tutor_service.services import academic_client, clients, evaluation_client
from tutor_service.services.clients import AIGatewayClient, GovernanceClient

COMPARTIDO = "token-compartido-para-tests"
TOKEN_TUTOR = "token-propio-del-tutor"
TOKEN_EXECUTION = "token-propio-del-execution"
TOKEN_CLASSIFIER = "token-propio-del-classifier"


@pytest.fixture(autouse=True)
def _tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_service_token", COMPARTIDO)
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", False)
    monkeypatch.setattr(settings, "internal_service_token_tutor", "")
    monkeypatch.setattr(settings, "internal_service_token_execution", "")
    monkeypatch.setattr(settings, "internal_service_token_classifier", "")


# ── Lo que manda el tutor ───────────────────────────────────────────────


def test_sin_token_propio_manda_el_compartido_sin_nombre() -> None:
    for modulo in (clients, academic_client, evaluation_client):
        assert modulo._token_de_servicio() == {SERVICE_TOKEN_HEADER: COMPARTIDO}


def test_con_token_propio_manda_ese_token_y_su_nombre(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_service_token_tutor", TOKEN_TUTOR)
    esperado = {SERVICE_TOKEN_HEADER: TOKEN_TUTOR, SERVICE_NAME_HEADER: "tutor"}
    for modulo in (clients, academic_client, evaluation_client):
        assert modulo._token_de_servicio() == esperado


def test_los_clientes_de_governance_y_ai_gateway_mandan_los_headers_dados() -> None:
    headers = {SERVICE_TOKEN_HEADER: TOKEN_TUTOR, SERVICE_NAME_HEADER: "tutor"}
    governance = GovernanceClient("http://governance:8010", service_headers=headers)
    assert governance._service_headers() == headers
    ai = AIGatewayClient("http://ai-gateway:8011", service_headers=headers)
    assert ai.service_headers == headers


def test_el_cliente_de_governance_sigue_aceptando_el_token_suelto() -> None:
    governance = GovernanceClient("http://governance:8010", internal_service_token=COMPARTIDO)
    assert governance._service_headers() == {SERVICE_TOKEN_HEADER: COMPARTIDO}


# ── Quién reporta casos ocultos ─────────────────────────────────────────


def test_el_execution_reporta_ocultos_con_su_token_propio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "internal_service_token_execution", TOKEN_EXECUTION)
    assert _es_emisor_interno(TOKEN_EXECUTION, "execution")


def test_el_token_de_otro_servicio_no_sirve_para_reportar_ocultos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "internal_service_token_execution", TOKEN_EXECUTION)
    monkeypatch.setattr(settings, "internal_service_token_classifier", TOKEN_CLASSIFIER)
    assert not _es_emisor_interno(TOKEN_CLASSIFIER, "classifier")
    assert not _es_emisor_interno(TOKEN_CLASSIFIER, "execution")


def test_el_compartido_sigue_valiendo_y_se_apaga_con_solo_por_servicio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "internal_service_token_execution", TOKEN_EXECUTION)
    assert _es_emisor_interno(COMPARTIDO)
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", True)
    assert not _es_emisor_interno(COMPARTIDO)
    assert _es_emisor_interno(TOKEN_EXECUTION, "execution")
