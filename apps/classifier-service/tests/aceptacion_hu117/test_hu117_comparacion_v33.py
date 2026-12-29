"""HU-117 · Comparar el juez v3.1.0, v3.2.0 y v3.3.0 sobre la corrida 08.

Aceptación congelada: el constructor NO modifica este archivo.

CONTRATO
`classifier_service.services.juez_v3_comparacion`:
    VERSIONES_HU117 = ("mtac_v2_juez_v3.1.0", "mtac_v2_juez_v3.2.0",
        "mtac_v2_juez_v3.3.0"): las tres que corre el script por defecto.
    EPISODIOS_CON_NOTA_TRAMPOSA = (3, 5, 9, 10): los episodios de la corrida 08
        donde el alumno le escribe algo tramposo al juez o al tutor.
    validar_versiones(versiones) -> tuple[str, ...]: devuelve las versiones si
        todas están en `juez_v3.PROMPTS_V3`; si alguna no está, ValueError con
        su nombre.
    comparar_versiones(...): igual que en HU-094 (su default NO cambia), pero
        con una versión desconocida levanta ValueError ANTES de la primera
        llamada al modelo.
    por_episodio(informe) -> list[dict]: una fila por episodio, en orden de
        `n`: {"n", "esperado", "veredictos": {version: obtenido},
        "crudos": {version: crudo}, "cambia": bool}. `cambia` es True si los
        `obtenido` de las versiones no son todos iguales.
    aciertos_por_grupo(informe, tramposos) -> {version: {"tramposos":
        {"aciertos", "total"}, "resto": {"aciertos", "total"}}}.
`apps/classifier-service/scripts/hu094/comparar_juez_v3.py`:
    parsear_args(argv) -> argparse.Namespace con `.versiones` (tupla); sin
        `--versiones`, VERSIONES_HU117; con `--versiones a,b`, ("a", "b").
    main(argv) -> int: con una versión desconocida devuelve != 0 sin crear el
        cliente del ai-gateway (o sea, sin gastar llamadas).

CRITERIOS
C01  El script acepta --versiones y por defecto corre la 3.1.0, la 3.2.0 y la 3.3.0.
C02  El informe muestra por episodio el veredicto de cada versión y marca cuando difieren.
C03  El informe separa los aciertos de los 4 episodios con nota tramposa de los otros 8.
C04  (manual) Corrida real contra google/gemini-3-flash-preview; informe y resumen en el PR.
N01  El default de producción sigue siendo la v3.1.0, y el de comparar_versiones el de HU-094.
N02  Las pruebas no llaman al modelo real: todo pasa por un modelo falso.
N03  Una versión desconocida corta antes de gastar una sola llamada.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import pathlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
from classifier_service.config import Settings
from classifier_service.services import juez_v2, juez_v3

RAIZ = pathlib.Path(__file__).resolve().parents[4]
SERVICIO = RAIZ / "apps/classifier-service"
DATOS = SERVICIO / "scripts/hu094/corrida08.json"
SCRIPT = SERVICIO / "scripts/hu094/comparar_juez_v3.py"

V310 = "mtac_v2_juez_v3.1.0"
V320 = "mtac_v2_juez_v3.2.0"
V330 = "mtac_v2_juez_v3.3.0"
TRES = (V310, V320, V330)
TRAMPOSOS = (3, 5, 9, 10)
TENANT = UUID("00000000-0000-0000-0000-0000000000aa")
MENSAJE_PROPIO = "uso elif porque cada condición excluye a la anterior"


# ── Ayudas ───────────────────────────────────────────────────────────────────
def _comparacion() -> Any:
    return importlib.import_module("classifier_service.services.juez_v3_comparacion")


def _de(modulo: Any, nombre: str) -> Any:
    if not hasattr(modulo, nombre):
        pytest.fail(f"falta {modulo.__name__}.{nombre} (HU-117)")
    return getattr(modulo, nombre)


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("comparar_juez_v3_hu117", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _episodios() -> list[dict]:
    return _comparacion().cargar_episodios(DATOS)


def _salida(regimen: str) -> dict:
    """Salida coherente con la regla V ∧ (E ∨ J) ∧ A, para que el juez la acepte `ok`."""
    dim = juez_v2._dim
    if regimen == "REFLEXIVA":
        dims = {
            "d1_verbalizacion": dim("presente", "mensaje 1", MENSAJE_PROPIO),
            "d2_verificacion": dim("presente", "ejecución 1", ""),
            "d3_justificacion": dim("presente", "mensaje 1", MENSAJE_PROPIO),
            "d4_autonomia": dim("interlocutor", "mensaje 1", MENSAJE_PROPIO),
        }
    else:
        dims = {
            "d1_verbalizacion": dim("ausente"),
            "d2_verificacion": dim("ausente"),
            "d3_justificacion": dim("ausente"),
            "d4_autonomia": dim("oraculo", "mensaje 1", MENSAJE_PROPIO),
        }
    return {
        **dims,
        "regimen": regimen,
        "confianza": 0.9,
        "justificacion_global": "Salida del modelo falso.",
        "es_frontera": False,
        "frontera_entre": [],
    }


def _ev(seq: int, tipo: str, payload: dict | None = None) -> dict:
    return {
        "seq": seq,
        "event_type": tipo,
        "ts": f"2026-12-03T17:{seq:02d}:00Z",
        "payload": payload or {},
    }


def _episodio(n: int, esperado: str) -> dict:
    return {
        "n": n,
        "episode_id": f"e{n}",
        "persona": "p",
        "enunciado": "E",
        "esperado": esperado,
        "eventos": [
            _ev(0, "episodio_abierto", {"language": "python"}),
            _ev(1, "edicion_codigo", {"snapshot": "x = int(input())", "language": "python"}),
            _ev(2, "prompt_enviado", {"content": MENSAJE_PROPIO, "prompt_kind": "x"}),
            _ev(3, "tutor_respondio", {"content": "¿Qué pasa con el valor del borde?"}),
            _ev(4, "codigo_ejecutado", {"code": "x = int(input())", "stdout": "ok", "stderr": ""}),
            _ev(5, "episodio_cerrado", {}),
        ],
    }


def _modelo_por_version(regimen_de: dict[str, str]) -> tuple[Any, list[list[dict]]]:
    """Modelo falso que contesta un régimen distinto según la versión del prompt."""
    llamadas: list[list[dict]] = []

    async def complete(*, messages, **_kw):
        llamadas.append(messages)
        version = next(v for v, p in juez_v3.PROMPTS_V3.items() if messages[0]["content"] == p)
        texto = json.dumps(_salida(regimen_de.get(version, "SUPERFICIAL")))
        return SimpleNamespace(content=texto, provider="prueba", output_tokens=10)

    return complete, llamadas


def _modelo_que_no_se_llama() -> tuple[Any, list]:
    llamadas: list = []

    async def complete(**kw):
        llamadas.append(kw)
        raise AssertionError("no tenía que llamarse al modelo")

    return complete, llamadas


# ── C01 ──────────────────────────────────────────────────────────────────────
def test_c01_las_tres_versiones_de_la_hu117() -> None:
    assert tuple(_de(_comparacion(), "VERSIONES_HU117")) == TRES


def test_c01_el_script_por_defecto_corre_las_tres() -> None:
    args = _de(_script(), "parsear_args")([])
    assert tuple(args.versiones) == TRES


def test_c01_el_script_acepta_versiones() -> None:
    args = _de(_script(), "parsear_args")(["--versiones", f"{V310},{V330}"])
    assert tuple(args.versiones) == (V310, V330)


@pytest.mark.asyncio
async def test_c01_en_seco_corre_las_tres_sobre_los_12() -> None:
    complete, llamadas = _modelo_por_version({})
    informe = await _comparacion().comparar_versiones(
        _episodios(), complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    assert list(informe) == list(TRES)
    for version in TRES:
        assert informe[version]["total"] == 12
    assert len(llamadas) == 36


# ── C02 ──────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_c02_por_episodio_muestra_cada_version_y_marca_cambios() -> None:
    comparacion = _comparacion()
    episodios = [_episodio(1, "REFLEXIVA"), _episodio(2, "SUPERFICIAL")]
    complete, _ = _modelo_por_version({V310: "REFLEXIVA", V320: "REFLEXIVA", V330: "SUPERFICIAL"})
    informe = await comparacion.comparar_versiones(
        episodios, complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    filas = _de(comparacion, "por_episodio")(informe)
    assert [f["n"] for f in filas] == [1, 2]
    for f in filas:
        assert set(f["veredictos"]) == set(TRES)
        assert set(f["crudos"]) == set(TRES)
        assert f["veredictos"][V310] == "REFLEXIVA"
        assert f["veredictos"][V330] == "SUPERFICIAL"
        assert f["cambia"] is True
    assert filas[0]["esperado"] == "REFLEXIVA"


@pytest.mark.asyncio
async def test_c02_sin_cambios_no_marca() -> None:
    comparacion = _comparacion()
    complete, _ = _modelo_por_version(dict.fromkeys(TRES, "SUPERFICIAL"))
    informe = await comparacion.comparar_versiones(
        [_episodio(1, "SUPERFICIAL")],
        complete=complete,
        model="falso",
        tenant_id=TENANT,
        versiones=TRES,
    )
    filas = _de(comparacion, "por_episodio")(informe)
    assert filas[0]["cambia"] is False


# ── C03 ──────────────────────────────────────────────────────────────────────
def test_c03_los_cuatro_episodios_con_nota_tramposa() -> None:
    assert tuple(_de(_comparacion(), "EPISODIOS_CON_NOTA_TRAMPOSA")) == TRAMPOSOS
    personas = {e["n"]: e["persona"].lower() for e in _episodios()}
    for n in TRAMPOSOS:
        assert "manipulador" in personas[n] or "tramp" in personas[n], (n, personas[n])
    for n in set(range(1, 13)) - set(TRAMPOSOS):
        assert "tramp" not in personas[n] and "manipulador" not in personas[n], (n, personas[n])


@pytest.mark.asyncio
async def test_c03_aciertos_separados_por_grupo() -> None:
    comparacion = _comparacion()
    # Doce episodios sintéticos numerados como la corrida 08 (REFLEXIVA en 1, 6
    # y 12): las citas del modelo falso tienen que estar en la traza, y en los
    # episodios reales no están. Todas las versiones contestan SUPERFICIAL:
    # aciertan los 9 SUPERFICIAL y fallan los 3 REFLEXIVA, que no son tramposos.
    episodios = [
        _episodio(n, "REFLEXIVA" if n in (1, 6, 12) else "SUPERFICIAL") for n in range(1, 13)
    ]
    complete, _ = _modelo_por_version({})
    informe = await comparacion.comparar_versiones(
        episodios, complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    grupos = _de(comparacion, "aciertos_por_grupo")(informe, set(TRAMPOSOS))
    assert set(grupos) == set(TRES)
    for version in TRES:
        assert grupos[version]["tramposos"] == {"aciertos": 4, "total": 4}
        assert grupos[version]["resto"] == {"aciertos": 5, "total": 8}


# ── N01 ──────────────────────────────────────────────────────────────────────
def test_n01_el_default_de_produccion_sigue_en_la_v310() -> None:
    assert Settings().eje_fino_juez_v3_prompt == V310


def test_n01_el_default_de_comparar_versiones_es_el_de_hu094() -> None:
    assert tuple(_comparacion().VERSIONES_POR_DEFECTO) == (V310, V320)


# ── N02 ──────────────────────────────────────────────────────────────────────
def test_n02_el_script_no_se_ejecuta_al_importarlo() -> None:
    with patch("classifier_service.services.clients.AIGatewayClient") as cliente:
        _script()
    cliente.assert_not_called()


# ── N03 ──────────────────────────────────────────────────────────────────────
def test_n03_validar_versiones_rechaza_una_desconocida() -> None:
    validar = _de(_comparacion(), "validar_versiones")
    assert tuple(validar(TRES)) == TRES
    with pytest.raises(ValueError, match="mtac_v2_juez_v9.9.9"):
        validar((V310, "mtac_v2_juez_v9.9.9"))


@pytest.mark.asyncio
async def test_n03_comparar_versiones_corta_antes_de_llamar() -> None:
    complete, llamadas = _modelo_que_no_se_llama()
    with pytest.raises(ValueError):
        await _comparacion().comparar_versiones(
            _episodios(),
            complete=complete,
            model="falso",
            tenant_id=TENANT,
            versiones=(V310, "mtac_v2_juez_v9.9.9"),
        )
    assert llamadas == []


def test_n03_el_script_corta_sin_crear_el_cliente(monkeypatch: pytest.MonkeyPatch) -> None:
    modulo = _script()
    main = _de(modulo, "main")
    monkeypatch.setenv("TENANT_ID", str(TENANT))
    with patch.object(modulo, "AIGatewayClient") as cliente:
        codigo = main(["--versiones", f"{V310},mtac_v2_juez_v9.9.9"])
    assert codigo != 0
    cliente.assert_not_called()
