"""HU-024 (parte 1) · Aceptación: una cita con «...» que junta pedazos de varios
mensajes vale si cada pedazo es textual y está en lo que el juez señaló.

Corrida 07 (02/12/2026): 5 de 24 episodios quedaron sin veredicto porque el juez
unió dos frases del alumno con «...» y el verificador exige que todos los pedazos
estén en el MISMO texto. Resultado: «sin poder evaluar» y, para el alumno, el
cierre «no tenemos datos suficientes» en charlas de 13 a 20 mensajes.

Regla nueva (refina, no reemplaza, la de HU-001): los pedazos pueden venir de
textos distintos del alumno SOLO si cada uno está textual en alguno de los textos
que nombra el LOCALIZADOR de esa dimensión, y aparecen en el mismo orden que en la
traza. Sin localizador que los cubra, sigue siendo `salida_invalida` (el test
`test_fragmentos_de_textos_distintos_no_arman_una_cita` de HU-001 sigue vigente).

C01  «se pasa de largo ... ya está» con localizador «mensaje 1, mensaje 2» vale.
C02  Pedazos de un mensaje y de una nota, con los dos en el localizador, valen.
N01  Los mismos pedazos con un localizador que no cubre a uno: salida_invalida.
N02  Pedazos en orden inverso al de la traza: salida_invalida.
N03  Un pedazo que es texto del tutor no vale aunque se lo nombre.
N04  No mueve el hash de configuración del clasificador.
"""

from __future__ import annotations

from classifier_service.services.juez_v2 import RegimenV2Raw, _elementos, _verificar_evidencia
from classifier_service.services.pipeline import compute_classifier_config_hash
from classifier_service.services.tree import DEFAULT_REFERENCE_PROFILE


def _ev(seq: int, tipo: str, payload: dict) -> dict:
    return {
        "seq": seq,
        "event_type": tipo,
        "ts": f"2026-11-20T10:00:{seq:02d}Z",
        "payload": payload,
    }


def _episodio() -> list[dict]:
    return [
        _ev(0, "episodio_abierto", {"language": "python"}),
        _ev(1, "prompt_enviado", {"content": "creo que el for se pasa de largo. Lo pruebo"}),
        _ev(2, "tutor_respondio", {"content": "Revisá el rango del for."}),
        _ev(3, "edicion_codigo", {"snapshot": "for i in range(3):\n    print(i)"}),
        _ev(
            4,
            "codigo_ejecutado",
            {"code": "for i in range(3):\n    print(i)", "stdout": "0\n1\n2\n"},
        ),
        _ev(
            5, "anotacion_creada", {"content": "el rango arranca en cero, por eso son tres vueltas"}
        ),
        _ev(6, "prompt_enviado", {"content": "ya está"}),
    ]


def _dim(valor: str, localizador: str = "", cita: str = "") -> dict:
    return {"valor": valor, "localizador": localizador, "cita": cita}


def _raw(**dims) -> RegimenV2Raw:
    base = {
        "d1_verbalizacion": _dim("presente", "mensaje 1", "creo que el for se pasa de largo"),
        "d2_verificacion": _dim("presente", "ejecución 1", ""),
        "d3_justificacion": _dim("presente", "nota 1", "por eso son tres vueltas"),
        "d4_autonomia": _dim("interlocutor", "mensaje 1", "Lo pruebo"),
        "regimen": "REFLEXIVA",
        "confianza": 0.9,
        "justificacion_global": "x",
    }
    base.update(dims)
    return RegimenV2Raw.model_validate(base)


def _verificar(**dims):
    return _verificar_evidencia(_raw(**dims), _elementos(_episodio()))


def test_c01_pedazos_de_dos_mensajes_nombrados_valen() -> None:
    assert (
        _verificar(
            d1_verbalizacion=_dim(
                "presente", "mensaje 1, mensaje 2", "se pasa de largo ... ya está"
            )
        )
        is None
    )


def test_c02_pedazos_de_mensaje_y_nota_nombrados_valen() -> None:
    assert (
        _verificar(
            d3_justificacion=_dim(
                "presente", "mensaje 1, nota 1", "Lo pruebo … por eso son tres vueltas"
            )
        )
        is None
    )


def test_n01_sin_localizador_que_cubra_un_pedazo_no_vale() -> None:
    fallo = _verificar(
        d1_verbalizacion=_dim("presente", "mensaje 1", "se pasa de largo ... ya está")
    )
    assert fallo is not None and fallo[0] == "salida_invalida"


def test_n02_pedazos_en_orden_inverso_no_valen() -> None:
    fallo = _verificar(
        d1_verbalizacion=_dim("presente", "mensaje 1, mensaje 2", "ya está ... se pasa de largo")
    )
    assert fallo is not None and fallo[0] == "salida_invalida"


def test_n03_un_pedazo_del_tutor_no_vale() -> None:
    fallo = _verificar(
        d1_verbalizacion=_dim(
            "presente", "mensaje 1, mensaje 2", "se pasa de largo ... Revisá el rango del for"
        )
    )
    assert fallo is not None and fallo[0] == "salida_invalida"


def test_n04_no_mueve_el_hash_de_configuracion() -> None:
    assert (
        compute_classifier_config_hash(DEFAULT_REFERENCE_PROFILE)
        == "9a70c3a38997284c2e343d3cc7cbad835624fb7140379aa9548dbd2fc33bc901"
    )
