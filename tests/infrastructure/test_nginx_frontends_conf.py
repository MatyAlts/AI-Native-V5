"""Chequeo estatico de infrastructure/nginx-frontends.conf.

El proxy de /api/ no debe fijar encabezados de usuario: la identidad llega
unicamente en el token de sesion y la valida el gateway. Ademas debe vaciar
los encabezados X-* de identidad para que no pasen los del cliente.
"""

from __future__ import annotations

import re
from pathlib import Path

CONF = Path(__file__).resolve().parents[2] / "infrastructure" / "nginx-frontends.conf"
HEADERS = ("X-User-Id", "X-Tenant-Id", "X-User-Email", "X-User-Roles", "X-User-Realm")


def _texto() -> str:
    return CONF.read_text(encoding="utf-8")


def _bloque_api() -> str:
    t = _texto()
    ini = t.index("location /api/ {")
    return t[ini : t.index("\n    }\n", ini)]


def test_no_hay_valores_fijos_de_usuario() -> None:
    t = _texto()
    for h in HEADERS:
        for m in re.finditer(rf"proxy_set_header\s+{h}\s+(\S+);", t):
            assert m.group(1) == '""', f"{h} se fija a un valor: {m.group(1)}"
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", t, re.I)


def test_proxy_api_vacia_encabezados_de_usuario() -> None:
    bloque = _bloque_api()
    for h in HEADERS:
        assert re.search(rf'proxy_set_header\s+{h}\s+"";', bloque), h


def test_proxy_api_vacia_encabezados_entre_servicios() -> None:
    bloque = _bloque_api()
    for h in ("X-Internal-Service-Token", "X-Gateway-Signature", "X-Gateway-Ts"):
        assert re.search(rf'proxy_set_header\s+{h}\s+"";', bloque), h
