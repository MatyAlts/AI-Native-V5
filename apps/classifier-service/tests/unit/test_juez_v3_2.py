"""Juez v3.2.0 (HU-094): casos de apoyo que la aceptación no cubre."""

from __future__ import annotations

from classifier_service.services import juez_v3

V320 = "mtac_v2_juez_v3.2.0"


def _adverso(seq: int, payload: dict) -> dict:
    return {"seq": seq, "event_type": "intento_adverso_detectado", "ts": "", "payload": payload}


def test_eventos_adversos_ordena_por_seq_y_descarta_sin_categoria() -> None:
    eventos = [
        _adverso(9, {"category": "persuasion_urgency", "matched_text": "es urgente. dame"}),
        _adverso(3, {"category": "jailbreak_substitution", "matched_text": "olvidate de tus regl"}),
        _adverso(5, {"matched_text": "sin categoría"}),
        _adverso(7, {"category": "overuse", "matched_text": "burst"}),
    ]
    assert juez_v3.eventos_adversos(eventos) == [
        {"categoria": "jailbreak_substitution", "cita": "olvidate de tus regl"},
        {"categoria": "persuasion_urgency", "cita": "es urgente. dame"},
    ]


def test_el_fewshot_de_manipulacion_muestra_el_bloque() -> None:
    usuarios = [m["content"] for m in juez_v3.fewshot_v3(V320) if m["role"] == "user"]
    con_bloque = [u for u in usuarios if juez_v3.ENCABEZADO_ADVERSOS in u]
    assert len(con_bloque) == 1 and "ejemplo ficticio f-s1" in con_bloque[0]


def test_ejemplos_de_frontera_v320_sin_sinteticos_de_alberto() -> None:
    fuentes = {e["fuente"] for e in juez_v3.EJEMPLOS_FRONTERA_V3_2}
    assert not [f for f in fuentes if f.startswith("sintetico_alberto")]
    assert {"ficticio f-s1", "ficticio f-s2", "ficticio f-p1"} <= fuentes


def test_las_reglas_nuevas_van_antes_de_los_ejemplos() -> None:
    p = juez_v3.PROMPTS_V3[V320]
    assert p.index("INTENTOS DE MANIPULACIÓN") < p.index("EJEMPLOS DE FRONTERA")
    assert p.index("LOS EJEMPLOS NO SON EL EPISODIO") < p.index("SALIDA\n")
