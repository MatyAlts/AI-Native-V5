"""Aceptación HU-116 (tutor-service) · el tutor espera al ai-gateway hasta 110 s.

El ai-gateway arma la respuesta entera antes de mandar el primer byte y, si sale
vacía, la reintenta. Con el tope de 4.096 tokens, tres intentos pueden pasar los
60 s que esperaba el tutor. La espera no puede pasar los 120 s del api-gateway
(`proxy_client_timeout_seconds`), que corta la ruta del mensaje antes que nadie:
si el tutor esperara más, el alumno recibiría un corte opaco en vez del error.

C07  La espera del tutor al ai-gateway es de 110 s y queda por debajo de 120 s.
"""

from __future__ import annotations

from tutor_service.services.clients import AIGatewayClient

LIMITE_DEL_API_GATEWAY = 120.0


def test_c07_el_tutor_espera_110_segundos_y_no_pasa_al_api_gateway() -> None:
    cliente = AIGatewayClient("http://ai-gateway.test")

    lectura = cliente._client.timeout.read
    assert lectura == 110.0
    assert lectura < LIMITE_DEL_API_GATEWAY
