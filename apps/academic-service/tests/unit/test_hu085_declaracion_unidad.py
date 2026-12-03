"""Aceptación HU-085, lado servidor (orquestador, antes de construir; el
constructor no la modifica).

Reunión docente del 03/12/2026 (pedido de Neyén): el alumno tiene que pasar por
la teoría antes del TP. Decisión de Juani: lo único obligatorio es una
DECLARACIÓN al final de la introducción («¿Estás listo para el TP?», una lista
de «sé hacer X» que escribe el docente). Marcarlas todas habilita los TP de la
unidad. No se registra lectura. Las casillas las pone la plataforma (opción A),
no el HTML de la introducción, porque lo de adentro del recuadro aislado no
puede habilitar nada de forma confiable.

DISEÑO PEDIDO (el contrato que fijan estas pruebas)
---------------------------------------------------
- `Unidad.declaraciones`: lista de textos (JSONB, puede ser null). Viaja en
  `UnidadCreate`, `UnidadUpdate` y `UnidadOut` como `declaraciones: list[str] |
  None`. Al guardar se recortan espacios y se descartan los renglones vacíos;
  como mucho 20, de hasta 300 caracteres cada una (422 si se pasa).
- Tabla nueva `declaraciones_unidad` (modelo `DeclaracionUnidad`):
  `tenant_id`, `unidad_id`, `student_pseudonym`, `declaraciones` (los textos
  que marcó, JSONB), `created_at`; UNIQUE (unidad_id, student_pseudonym); con
  RLS por tenant como el resto. Migración nueva del academic-service.
- `services/declaracion_service.py::declaracion_completa(declaraciones_unidad,
  marcadas) -> bool`: True solo si marcó TODAS las de la unidad (mismo
  conjunto, sin importar el orden ni los espacios de los bordes). Sin
  declaraciones en la unidad no hay nada que declarar: True.
- Endpoints en `routes/unidades.py` (acceso como el detalle de la unidad,
  `assert_comision_access`):
    `GET  /api/v1/unidades/{unidad_id}/declaracion`  -> la del que llama:
          `{"declarada": bool, "declarada_at": datetime | None}`
    `POST /api/v1/unidades/{unidad_id}/declaracion`  body `{"marcadas": [...]}`
          -> 422 si no están todas; idempotente (declarar dos veces no falla).
    `GET  /api/v1/unidades/{unidad_id}/declaraciones` -> solo staff: quién
          declaró y cuándo (`student_pseudonym`, `declarada_at`).

C01  `UnidadUpdate` acepta `declaraciones` y `UnidadOut` las devuelve.
C02  Al guardar se recortan y se descartan renglones vacíos.
C03  `declaracion_completa` exige todas, sin importar orden ni bordes.
C04  Los tres endpoints existen.
C05  Hay modelo y migración de `declaraciones_unidad`, con RLS.
N01  Faltando una, la declaración no está completa.
N02  Más de 20 declaraciones, o una de más de 300 caracteres, es 422.
N03  Sin declaraciones en la unidad, no hay nada que declarar.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest
from pydantic import ValidationError

RAIZ_SERVICIO = Path(__file__).resolve().parents[2]


def _servicio():
    try:
        return importlib.import_module("academic_service.services.declaracion_service")
    except ModuleNotFoundError as e:  # el fallo esperado antes de construir
        pytest.fail(f"falta services/declaracion_service.py: {e}")


def test_c01_update_y_out_llevan_declaraciones() -> None:
    from academic_service.schemas.unidad import UnidadOut, UnidadUpdate

    assert "declaraciones" in UnidadUpdate.model_fields, "UnidadUpdate no tiene declaraciones"
    assert "declaraciones" in UnidadOut.model_fields, "UnidadOut no tiene declaraciones"
    u = UnidadUpdate(declaraciones=["Sé declarar variables con Definir"])
    assert u.declaraciones == ["Sé declarar variables con Definir"]


def test_c02_recorta_y_descarta_vacios() -> None:
    from academic_service.schemas.unidad import UnidadUpdate

    assert "declaraciones" in UnidadUpdate.model_fields, "UnidadUpdate no tiene declaraciones"
    u = UnidadUpdate(declaraciones=["  Sé usar Si-Entonces  ", "", "   ", "Sé leer datos"])
    assert u.declaraciones == ["Sé usar Si-Entonces", "Sé leer datos"]


def test_c03_completa_exige_todas_sin_importar_orden() -> None:
    m = _servicio()
    unidad = ["Sé declarar variables", "Sé usar Si-Entonces"]
    assert m.declaracion_completa(unidad, ["Sé usar Si-Entonces", " Sé declarar variables "])


def test_c04_endpoints() -> None:
    from academic_service.main import app

    # `app.routes` no lista las rutas de los routers incluidos (FastAPI 0.139,
    # misma trampa que HU-033/HU-068): se leen del openapi.
    rutas = app.openapi()["paths"]
    for ruta, metodo in [
        ("/api/v1/unidades/{unidad_id}/declaracion", "get"),
        ("/api/v1/unidades/{unidad_id}/declaracion", "post"),
        ("/api/v1/unidades/{unidad_id}/declaraciones", "get"),
    ]:
        assert metodo in rutas.get(ruta, {}), f"falta {metodo.upper()} {ruta}"


def test_c05_modelo_y_migracion_con_rls() -> None:
    import academic_service.models as modelos

    assert hasattr(modelos, "DeclaracionUnidad"), "falta el modelo DeclaracionUnidad"
    assert modelos.DeclaracionUnidad.__tablename__ == "declaraciones_unidad"
    columnas = set(modelos.DeclaracionUnidad.__table__.columns.keys())
    assert {"tenant_id", "unidad_id", "student_pseudonym", "declaraciones"} <= columnas
    versiones = RAIZ_SERVICIO / "alembic" / "versions"
    migraciones = [p for p in versiones.glob("*.py") if "declaraciones_unidad" in p.read_text()]
    assert migraciones, "ninguna migración crea declaraciones_unidad"
    texto = "\n".join(p.read_text() for p in migraciones)
    assert "ROW LEVEL SECURITY" in texto.upper()


def test_n01_faltando_una_no_esta_completa() -> None:
    m = _servicio()
    unidad = ["Sé declarar variables", "Sé usar Si-Entonces"]
    assert not m.declaracion_completa(unidad, ["Sé declarar variables"])
    assert not m.declaracion_completa(unidad, [])
    assert not m.declaracion_completa(unidad, ["Sé declarar variables", "Otra cosa"])


def test_n02_limites() -> None:
    from academic_service.schemas.unidad import UnidadUpdate

    assert "declaraciones" in UnidadUpdate.model_fields, "UnidadUpdate no tiene declaraciones"
    with pytest.raises(ValidationError):
        UnidadUpdate(declaraciones=[f"Declaración {i}" for i in range(21)])
    with pytest.raises(ValidationError):
        UnidadUpdate(declaraciones=["x" * 301])


def test_n03_sin_declaraciones_no_hay_nada_que_declarar() -> None:
    m = _servicio()
    assert m.declaracion_completa(None, [])
    assert m.declaracion_completa([], [])
