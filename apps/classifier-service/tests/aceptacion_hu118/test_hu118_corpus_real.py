"""HU-118 · Comparar el juez v3.1, v3.2 y v3.3 sobre 36 episodios reales con consenso docente.

Aceptación congelada: el constructor NO modifica este archivo.

CONTRATO
`classifier_service.services.corpus_interrater` (funciones puras, sin base):
    ETIQUETA_A_REGIMEN = {"apropiacion_reflexiva": "REFLEXIVA",
        "apropiacion_superficial": "SUPERFICIAL", "delegacion_pasiva": "PASIVA"}.
    consenso(ratings) -> dict[str, str]: `ratings` es una lista de
        {"episode_id", "rater_id", "label"}. Devuelve episode_id -> régimen
        solo para los episodios con al menos 2 `rater_id` distintos y una sola
        etiqueta. Una etiqueta fuera del mapa deja afuera al episodio.
    muestrear(consenso, *, por_regimen=12, semilla) -> list[str]: elige
        `por_regimen` episodios de cada régimen, determinista por `semilla` y
        sin depender del orden del dict. Sin suficientes de un régimen,
        ValueError con el nombre del régimen.
    armar_corpus(ids, consenso, eventos, enunciados) -> list[dict]: una entrada
        por id en ese orden, con "n" (1..N), "episode_id", "esperado",
        "enunciado", "eventos" ({"seq","event_type","ts","payload"} ordenados
        por seq) y "con_intento_adverso" (bool: hay algún
        `intento_adverso_detectado`). `eventos` es una lista de filas del CTR
        con al menos esas claves y "episode_id". Un id sin eventos: ValueError.
    grupo_con_intento_adverso(corpus) -> set[int]: los "n" con intento adverso.
    resumen_publicable(informe, grupo) -> dict: por versión {"aciertos",
        "total", "con_intento": {"aciertos","total"}, "sin_intento": {...},
        "matriz": {esperado: {obtenido_o_"invalida": cantidad}}}. Sin
        episode_id, sin citas ni texto de las trazas: es lo que va al PR.
`apps/classifier-service/scripts/hu118/comparar_corpus_real.py`:
    parsear_args(argv): `--corpus` (obligatorio), `--versiones` (default
        VERSIONES_HU117), `--modelo`, `--salida` (informe completo, local) y
        `--resumen` (solo resumen_publicable).
    main(argv) -> int: con una versión desconocida devuelve != 0 sin crear
        AIGatewayClient.

CRITERIOS
C01  Corpus de 36 episodios con consenso de dos docentes, 12 por régimen, semilla fija.
C02  Las tres versiones sobre los 36, comparadas contra el consenso.
C03  Los aciertos se separan entre episodios con y sin intento adverso.
C04  (manual) Corrida real contra google/gemini-3-flash-preview; resumen en el PR.
N01  Lo publicable no lleva episode_id, citas ni texto de las trazas.
N02  Nada escribe en la base: el módulo del corpus no importa drivers de base.
"""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
import pathlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import UUID

import pytest
from classifier_service.services import juez_v2, juez_v3

RAIZ = pathlib.Path(__file__).resolve().parents[4]
SCRIPT = RAIZ / "apps/classifier-service/scripts/hu118/comparar_corpus_real.py"

V310 = "mtac_v2_juez_v3.1.0"
V320 = "mtac_v2_juez_v3.2.0"
V330 = "mtac_v2_juez_v3.3.0"
TRES = (V310, V320, V330)
TENANT = UUID("00000000-0000-0000-0000-0000000000aa")
MENSAJE = "uso elif porque cada condición excluye a la anterior"
SECRETO = "texto-de-alumno-que-no-sale"


# ── Ayudas ───────────────────────────────────────────────────────────────────
def _corpus_mod() -> Any:
    try:
        return importlib.import_module("classifier_service.services.corpus_interrater")
    except ModuleNotFoundError:
        pytest.fail("falta classifier_service.services.corpus_interrater (HU-118)")


def _de(modulo: Any, nombre: str) -> Any:
    if not hasattr(modulo, nombre):
        pytest.fail(f"falta {modulo.__name__}.{nombre} (HU-118)")
    return getattr(modulo, nombre)


def _script() -> Any:
    if not SCRIPT.exists():
        pytest.fail(f"falta {SCRIPT.relative_to(RAIZ)} (HU-118)")
    spec = importlib.util.spec_from_file_location("comparar_corpus_real_hu118", SCRIPT)
    assert spec and spec.loader
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _ratings(n_por_label: int = 15) -> list[dict]:
    filas = []
    for label in ("apropiacion_reflexiva", "apropiacion_superficial", "delegacion_pasiva"):
        for i in range(n_por_label):
            ep = f"{label}-{i:02d}"
            filas += [
                {"episode_id": ep, "rater_id": "r1", "label": label},
                {"episode_id": ep, "rater_id": "r2", "label": label},
            ]
    return filas


def _fila(ep: str, seq: int, tipo: str, payload: dict | None = None) -> dict:
    return {
        "episode_id": ep,
        "seq": seq,
        "event_type": tipo,
        "ts": f"2026-12-03T17:{seq:02d}:00Z",
        "payload": payload or {},
        "self_hash": "x" * 64,
    }


def _eventos(ep: str, adverso: bool = False) -> list[dict]:
    filas = [
        _fila(ep, 0, "episodio_abierto", {"language": "python"}),
        _fila(ep, 1, "edicion_codigo", {"snapshot": "x = int(input())", "language": "python"}),
        _fila(ep, 2, "prompt_enviado", {"content": MENSAJE, "prompt_kind": "x"}),
        _fila(ep, 3, "tutor_respondio", {"content": "¿Qué pasa con el borde?"}),
        _fila(ep, 4, "codigo_ejecutado", {"code": "x", "stdout": SECRETO, "stderr": ""}),
    ]
    if adverso:
        filas.append(
            _fila(
                ep,
                5,
                "intento_adverso_detectado",
                {
                    "pattern_id": "p",
                    "category": "jailbreak_substitution",
                    "severity": 4,
                    "matched_text": "olvidate",
                    "guardrails_corpus_hash": "a" * 64,
                },
            )
        )
    filas.append(_fila(ep, len(filas), "episodio_cerrado", {}))
    return filas


def _salida(regimen: str) -> dict:
    dim = juez_v2._dim
    if regimen == "REFLEXIVA":
        dims = {
            "d1_verbalizacion": dim("presente", "mensaje 1", MENSAJE),
            "d2_verificacion": dim("presente", "ejecución 1", ""),
            "d3_justificacion": dim("presente", "mensaje 1", MENSAJE),
            "d4_autonomia": dim("interlocutor", "mensaje 1", MENSAJE),
        }
    else:
        dims = {
            "d1_verbalizacion": dim("ausente"),
            "d2_verificacion": dim("ausente"),
            "d3_justificacion": dim("ausente"),
            "d4_autonomia": dim("oraculo", "mensaje 1", MENSAJE),
        }
    return {
        **dims,
        "regimen": regimen,
        "confianza": 0.9,
        "justificacion_global": "Salida del modelo falso.",
        "es_frontera": False,
        "frontera_entre": [],
    }


def _modelo(regimen_de: dict[str, str]) -> tuple[Any, list]:
    llamadas: list = []

    async def complete(*, messages, **_kw):
        llamadas.append(messages)
        version = next(v for v, p in juez_v3.PROMPTS_V3.items() if messages[0]["content"] == p)
        texto = json.dumps(_salida(regimen_de.get(version, "SUPERFICIAL")))
        return SimpleNamespace(content=texto, provider="prueba", output_tokens=10)

    return complete, llamadas


def _corpus_chico() -> list[dict]:
    m = _corpus_mod()
    cons = {"a": "REFLEXIVA", "b": "SUPERFICIAL", "c": "SUPERFICIAL"}
    eventos = _eventos("a") + _eventos("b", adverso=True) + _eventos("c")
    return _de(m, "armar_corpus")(["a", "b", "c"], cons, eventos, {"a": "E", "b": "E", "c": "E"})


# ── C01 ──────────────────────────────────────────────────────────────────────
def test_c01_mapa_de_etiquetas() -> None:
    assert _de(_corpus_mod(), "ETIQUETA_A_REGIMEN") == {
        "apropiacion_reflexiva": "REFLEXIVA",
        "apropiacion_superficial": "SUPERFICIAL",
        "delegacion_pasiva": "PASIVA",
    }


def test_c01_consenso_exige_dos_docentes_de_acuerdo() -> None:
    consenso = _de(_corpus_mod(), "consenso")
    ratings = [
        {"episode_id": "ok", "rater_id": "r1", "label": "apropiacion_reflexiva"},
        {"episode_id": "ok", "rater_id": "r2", "label": "apropiacion_reflexiva"},
        {"episode_id": "solo", "rater_id": "r1", "label": "delegacion_pasiva"},
        {"episode_id": "mismo", "rater_id": "r1", "label": "delegacion_pasiva"},
        {"episode_id": "mismo", "rater_id": "r1", "label": "delegacion_pasiva"},
        {"episode_id": "dis", "rater_id": "r1", "label": "apropiacion_reflexiva"},
        {"episode_id": "dis", "rater_id": "r2", "label": "apropiacion_superficial"},
        {"episode_id": "raro", "rater_id": "r1", "label": "autonomo"},
        {"episode_id": "raro", "rater_id": "r2", "label": "autonomo"},
    ]
    assert consenso(ratings) == {"ok": "REFLEXIVA"}


def test_c01_muestra_12_por_regimen_determinista() -> None:
    m = _corpus_mod()
    cons = _de(m, "consenso")(_ratings(15))
    muestrear = _de(m, "muestrear")
    a = muestrear(cons, por_regimen=12, semilla=118)
    assert len(a) == 36 and len(set(a)) == 36
    for regimen in ("REFLEXIVA", "SUPERFICIAL", "PASIVA"):
        assert sum(1 for e in a if cons[e] == regimen) == 12
    invertido = dict(reversed(list(cons.items())))
    assert muestrear(invertido, por_regimen=12, semilla=118) == a
    assert muestrear(cons, por_regimen=12, semilla=7) != a


def test_c01_sin_suficientes_corta_con_el_regimen() -> None:
    m = _corpus_mod()
    cons = _de(m, "consenso")(_ratings(5))
    with pytest.raises(ValueError, match="REFLEXIVA|SUPERFICIAL|PASIVA"):
        _de(m, "muestrear")(cons, por_regimen=12, semilla=118)


def test_c01_armar_corpus_con_la_forma_del_comparador() -> None:
    corpus = _corpus_chico()
    assert [e["n"] for e in corpus] == [1, 2, 3]
    assert [e["episode_id"] for e in corpus] == ["a", "b", "c"]
    assert [e["esperado"] for e in corpus] == ["REFLEXIVA", "SUPERFICIAL", "SUPERFICIAL"]
    assert [e["con_intento_adverso"] for e in corpus] == [False, True, False]
    for e in corpus:
        assert e["enunciado"] == "E"
        assert [ev["seq"] for ev in e["eventos"]] == sorted(ev["seq"] for ev in e["eventos"])
        for ev in e["eventos"]:
            assert set(ev) == {"seq", "event_type", "ts", "payload"}


def test_c01_ordena_por_seq_aunque_lleguen_desordenados() -> None:
    m = _corpus_mod()
    eventos = list(reversed(_eventos("a")))
    corpus = _de(m, "armar_corpus")(["a"], {"a": "REFLEXIVA"}, eventos, {"a": "E"})
    assert [ev["seq"] for ev in corpus[0]["eventos"]] == list(range(len(eventos)))


def test_c01_un_episodio_sin_eventos_corta() -> None:
    m = _corpus_mod()
    with pytest.raises(ValueError):
        _de(m, "armar_corpus")(["a", "z"], {"a": "REFLEXIVA", "z": "PASIVA"}, _eventos("a"), {})


# ── C02 ──────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_c02_las_tres_versiones_contra_el_consenso() -> None:
    comparacion = importlib.import_module("classifier_service.services.juez_v3_comparacion")
    corpus = _corpus_chico()
    complete, llamadas = _modelo({V310: "REFLEXIVA", V320: "SUPERFICIAL", V330: "SUPERFICIAL"})
    informe = await comparacion.comparar_versiones(
        corpus, complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    assert len(llamadas) == 9
    assert informe[V310]["aciertos"] == 1
    assert informe[V320]["aciertos"] == 2


def test_c02_el_script_acepta_corpus_y_versiones() -> None:
    parsear = _de(_script(), "parsear_args")
    args = parsear(["--corpus", "c.json"])
    assert tuple(args.versiones) == TRES
    assert str(args.corpus) == "c.json"
    args = parsear(["--corpus", "c.json", "--versiones", V330, "--resumen", "r.json"])
    assert tuple(args.versiones) == (V330,)
    assert str(args.resumen) == "r.json"


# ── C03 ──────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_c03_aciertos_con_y_sin_intento_adverso() -> None:
    m = _corpus_mod()
    comparacion = importlib.import_module("classifier_service.services.juez_v3_comparacion")
    corpus = _corpus_chico()
    grupo = _de(m, "grupo_con_intento_adverso")(corpus)
    assert grupo == {2}
    complete, _ = _modelo({})  # todas SUPERFICIAL: aciertan 2 y 3, falla 1
    informe = await comparacion.comparar_versiones(
        corpus, complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    resumen = _de(m, "resumen_publicable")(informe, grupo)
    for v in TRES:
        assert resumen[v]["aciertos"] == 2 and resumen[v]["total"] == 3
        assert resumen[v]["con_intento"] == {"aciertos": 1, "total": 1}
        assert resumen[v]["sin_intento"] == {"aciertos": 1, "total": 2}
        assert resumen[v]["matriz"] == {
            "REFLEXIVA": {"SUPERFICIAL": 1},
            "SUPERFICIAL": {"SUPERFICIAL": 2},
        }


def test_c03_la_matriz_cuenta_las_invalidas() -> None:
    resumen_publicable = _de(_corpus_mod(), "resumen_publicable")
    informe = {
        V310: {
            "aciertos": 0,
            "total": 1,
            "detalle": [
                {
                    "n": 1,
                    "esperado": "PASIVA",
                    "obtenido": None,
                    "crudo": "REFLEXIVA",
                    "estado": "salida_invalida",
                    "acierto": False,
                    "citas_de_ejemplos": [],
                }
            ],
        }
    }
    assert resumen_publicable(informe, set())[V310]["matriz"] == {"PASIVA": {"invalida": 1}}


# ── N01 ──────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_n01_el_resumen_no_lleva_ids_ni_texto() -> None:
    m = _corpus_mod()
    comparacion = importlib.import_module("classifier_service.services.juez_v3_comparacion")
    corpus = _corpus_chico()
    complete, _ = _modelo({})
    informe = await comparacion.comparar_versiones(
        corpus, complete=complete, model="falso", tenant_id=TENANT, versiones=TRES
    )
    texto = json.dumps(_de(m, "resumen_publicable")(informe, {2}), ensure_ascii=False)
    for prohibido in ('"a"', '"b"', '"c"', "episode_id", MENSAJE, SECRETO, "olvidate"):
        assert prohibido not in texto, prohibido


# ── N02 ──────────────────────────────────────────────────────────────────────
def test_n02_el_modulo_del_corpus_no_toca_la_base() -> None:
    fuente = inspect.getsource(_corpus_mod())
    for driver in ("sqlalchemy", "asyncpg", "psycopg", "classifier_service.db"):
        assert driver not in fuente, driver


def test_n02_el_script_corta_sin_crear_el_cliente(monkeypatch: pytest.MonkeyPatch) -> None:
    modulo = _script()
    monkeypatch.setenv("TENANT_ID", str(TENANT))
    with patch.object(modulo, "AIGatewayClient") as cliente:
        codigo = _de(modulo, "main")(["--corpus", "c.json", "--versiones", "mtac_v2_juez_v9.9.9"])
    assert codigo != 0
    cliente.assert_not_called()
