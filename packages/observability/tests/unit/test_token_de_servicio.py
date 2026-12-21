"""Helpers del token de service-account para las llamadas directas entre servicios."""

from __future__ import annotations

import pytest
from platform_observability import (
    SERVICE_TOKEN_HEADER,
    service_token_headers,
    valid_service_token,
)


def test_token_correcto_es_valido() -> None:
    assert valid_service_token("secreto", "secreto") is True


@pytest.mark.parametrize("recibido", [None, "", "otro", "secret", "secreto "])
def test_token_distinto_o_ausente_no_es_valido(recibido: str | None) -> None:
    assert valid_service_token("secreto", recibido) is False


@pytest.mark.parametrize("recibido", [None, ""])
def test_sin_token_configurado_el_camino_esta_apagado(recibido: str | None) -> None:
    assert valid_service_token("", recibido) is False


def test_headers_con_token() -> None:
    assert service_token_headers("t") == {SERVICE_TOKEN_HEADER: "t"}
    assert SERVICE_TOKEN_HEADER == "X-Internal-Service-Token"


def test_headers_sin_token_no_agrega_nada() -> None:
    assert service_token_headers("") == {}
