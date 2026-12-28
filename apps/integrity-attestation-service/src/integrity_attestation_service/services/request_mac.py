"""MAC de los pedidos de attestation (ANV5-CTR-002).

El stream `attestation.requests` lo puede escribir cualquier proceso con acceso
al Redis compartido. Para que el consumer firme solo lo que pidio el
ctr-service, cada pedido lleva un HMAC-SHA256 calculado con un secreto que
comparten los dos servicios (`ATTESTATION_REQUEST_HMAC_KEY`).

El MAC es un control APARTE del buffer canonico que firma Ed25519
(`signing.compute_canonical_buffer`), que no cambia. Lo que se autentica es la
serializacion `v1` de los campos del pedido:

    json.dumps(
        ["attestation-request", "v1", episode_id, tenant_id,
         final_chain_hash, total_events, ts_episode_closed],
        separators=(",", ":"), ensure_ascii=True,
    ).encode("utf-8")

con `episode_id` y `tenant_id` como texto en minuscula y `total_events` entero.
Es una lista JSON y no una cadena con separadores para que ningun valor pueda
correrse de campo. El primer elemento separa este uso de cualquier otro HMAC
hecho con la misma clave.

El mismo calculo esta en `ctr_service/services/attestation_producer.py`. Los
dos lados fijan el mismo vector de prueba en sus tests: si se cambia uno solo,
el otro falla. Cambiar la serializacion exige una version nueva (`v2`) y que el
consumer acepte las dos durante la transicion.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

MAC_VERSION = "v1"
# Campos del mensaje del stream, junto a `payload`.
MAC_FIELD = "mac"
MAC_VERSION_FIELD = "mac_version"
# Largo minimo de la clave compartida. `openssl rand -base64 32` da 44.
MAC_KEY_MIN_CHARS = 32

_DOMINIO = "attestation-request"


class ConfiguracionDeMacError(RuntimeError):
    """La configuracion del MAC de pedidos no permite arrancar el consumer."""


def serializar_pedido(request: dict[str, Any], version: str = MAC_VERSION) -> bytes:
    """Serializacion canonica del pedido que cubre el MAC.

    Levanta `ValueError` si la version no se conoce y `KeyError`, `TypeError` o
    `ValueError` si al pedido le falta un campo o tiene un tipo que no sirve.
    """
    if version != MAC_VERSION:
        raise ValueError(f"version de MAC desconocida: {version!r}")
    campos = [
        _DOMINIO,
        version,
        str(request["episode_id"]).lower(),
        str(request["tenant_id"]).lower(),
        str(request["final_chain_hash"]),
        int(request["total_events"]),
        str(request["ts_episode_closed"]),
    ]
    return json.dumps(campos, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def calcular_mac(key: str, request: dict[str, Any], version: str = MAC_VERSION) -> str:
    """HMAC-SHA256 en hexadecimal (64 caracteres) del pedido serializado."""
    return hmac.new(
        key.encode("utf-8"), serializar_pedido(request, version), hashlib.sha256
    ).hexdigest()


def mac_valido(key: str, request: dict[str, Any], mac: str, version: str) -> bool:
    """Compara en tiempo constante. Falso ante cualquier dato que no sirva."""
    try:
        esperado = calcular_mac(key, request, version)
    except (KeyError, TypeError, ValueError):
        return False
    return hmac.compare_digest(esperado.encode("ascii"), mac.encode("utf-8"))


def validar_configuracion(key: str, exigir_mac: bool) -> None:
    """Chequeo de arranque del consumer.

    - Clave configurada pero corta: no arranca.
    - `ATTESTATION_REQUIRE_REQUEST_MAC=true` sin clave: no arranca (no hay con
      que verificar y firmar igual seria volver al modo sin autenticar).
    """
    if key and len(key) < MAC_KEY_MIN_CHARS:
        raise ConfiguracionDeMacError(
            f"ATTESTATION_REQUEST_HMAC_KEY tiene menos de {MAC_KEY_MIN_CHARS} caracteres."
        )
    if exigir_mac and not key:
        raise ConfiguracionDeMacError(
            "ATTESTATION_REQUIRE_REQUEST_MAC esta en true pero falta "
            "ATTESTATION_REQUEST_HMAC_KEY: el consumer no puede verificar los pedidos."
        )
