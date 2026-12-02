"""HU-079 · Aceptación (evaluation-service): la corrección conserva POR QUÉ falló un caso.

Corrida 07: el sandbox devolvió el primer caso con `status="error"` y el error
«La ejecucion supero el tiempo limite…», pero `_mapear` solo guarda `paso` y
`salida_obtenida`. La IA vio «falló con salida vacía», inventó un motivo («un
espacio entre el texto y el número») y bajó la nota de un TP correcto.

Contrato: cada caso de `ResultadoTests.casos` trae además `estado`
(`"pass"`, `"fail"` o `"error"`, el `status` del sandbox) y, si es `"error"` y el
caso es público, `error` con el texto del sandbox (recortado). Un caso oculto no
trae el texto del error.

C02  Un caso con error de tiempo llega con estado "error" y el motivo.
N01  Un caso que pasa o falla normal trae su estado y no inventa error.
N02  Un caso oculto en error no expone el texto del error.
"""

from __future__ import annotations

from evaluation_service.services.correccion_pre_ejecucion import _mapear

MOTIVO = "La ejecucion supero el tiempo limite y fue interrumpida (posible bucle infinito)."


def _resultado(casos: list[dict]) -> dict:
    return {
        "outcome": "completed",
        "total": len(casos),
        "passed": sum(1 for c in casos if c["status"] == "pass"),
        "failed": sum(1 for c in casos if c["status"] != "pass"),
        "cases": casos,
    }


def test_c02_el_error_de_tiempo_llega_con_su_motivo() -> None:
    r = _mapear(
        _resultado(
            [
                {
                    "id": "t01",
                    "name": "125 minutos",
                    "status": "error",
                    "got": "",
                    "error": MOTIVO,
                    "is_public": True,
                },
                {
                    "id": "t02",
                    "name": "90 minutos",
                    "status": "pass",
                    "got": "Son 1 horas y 30 minutos\n",
                    "is_public": True,
                },
            ]
        )
    )
    caso = r.casos[0]
    assert caso.get("estado") == "error"
    assert "tiempo" in str(caso.get("error") or "").lower()
    assert caso["paso"] is False


def test_n01_pass_y_fail_traen_su_estado_sin_error() -> None:
    r = _mapear(
        _resultado(
            [
                {"id": "t01", "name": "a", "status": "pass", "got": "1\n", "is_public": True},
                {"id": "t02", "name": "b", "status": "fail", "got": "2\n", "is_public": True},
            ]
        )
    )
    assert [c.get("estado") for c in r.casos] == ["pass", "fail"]
    assert all(not c.get("error") for c in r.casos)


def test_n02_un_caso_oculto_no_expone_el_error() -> None:
    r = _mapear(
        _resultado(
            [
                {
                    "id": "t03",
                    "name": "oculto",
                    "status": "error",
                    "got": "",
                    "error": MOTIVO,
                    "is_public": False,
                }
            ]
        )
    )
    caso = r.casos[0]
    assert caso.get("estado") == "error"
    assert not caso.get("error")
