"""ANV5-AUTH-001: con solo `estudiante`, las escrituras docentes dan 403 o 404.

Con `DOCENTE_POR_MEMBRESIA` una cuenta sin asignación vigente llega con
`X-User-Roles: estudiante`. Acá se le pide cada ruta de escritura del
academic-service con esa identidad y sin ninguna fila en `usuarios_comision`.

Las policies son las del seed, cargadas en un enforcer en memoria: si alguien
le da a `estudiante` un permiso de escritura docente, este test lo ve.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import casbin
import pytest
from academic_service.auth import casbin_setup
from academic_service.auth.dependencies import get_db
from academic_service.main import app
from academic_service.routes.bulk import _RESOURCE_BY_ENTITY
from academic_service.seeds.casbin_policies import POLICIES
from fastapi.testclient import TestClient
from platform_test_utils.solo_estudiante import (
    CODIGOS_DE_RECHAZO,
    codigo_con_solo_estudiante,
    declaraciones_sobrantes,
    identidad_solo_estudiante,
    rutas_docentes,
)

# Rutas de escritura que NO son de docente, con su motivo. Todas las demás
# tienen que rechazar a una cuenta que solo trae `estudiante`.
NO_DOCENTES = {
    "POST /api/v1/comisiones/join": "el alumno se inscribe con el código",
    "DELETE /api/v1/comisiones/{comision_id}/inscripcion": "el alumno da de baja su inscripción",
    "POST /api/v1/users/me/profile": "cada cuenta escribe su propio perfil",
    "POST /api/v1/unidades/{unidad_id}/declaracion": "la confirma el alumno inscripto",
    "POST /api/v1/instrumentos/cuestionario-ia": "lo responde el alumno inscripto",
    "POST /api/v1/instrumentos/pretest-autoeficacia": "lo responde el alumno inscripto",
    "POST /api/v1/instrumentos/transferencia": "lo responde el alumno inscripto",
    "POST /api/v1/bulk/{entity}": "se prueba aparte, entidad por entidad (lleva un archivo)",
}


class _SesionVacia:
    """Base sin filas: nadie es staff ni está inscripto en nada."""

    async def execute(self, *a: Any, **k: Any) -> MagicMock:
        r = MagicMock()
        r.all.return_value = []
        r.first.return_value = None
        r.scalar_one_or_none.return_value = None
        r.scalars.return_value.all.return_value = []
        return r

    async def get(self, *a: Any, **k: Any) -> None:
        return None


@pytest.fixture(autouse=True)
def _seed_en_memoria(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    modelo = tmp_path / "casbin_model.conf"
    modelo.write_text(casbin_setup.CASBIN_MODEL)
    enforcer = casbin.Enforcer(str(modelo))
    for policy in POLICIES:
        enforcer.add_policy(*policy)
    monkeypatch.setattr(casbin_setup, "get_enforcer", lambda: enforcer)
    app.dependency_overrides[get_db] = _SesionVacia
    yield
    app.dependency_overrides.pop(get_db, None)


def test_las_rutas_declaradas_como_no_docentes_existen() -> None:
    assert declaraciones_sobrantes(app, NO_DOCENTES) == []


@pytest.mark.parametrize("ruta", rutas_docentes(app, NO_DOCENTES))
def test_solo_estudiante_no_escribe_como_docente(ruta: str) -> None:
    assert codigo_con_solo_estudiante(app, ruta) in CODIGOS_DE_RECHAZO, ruta


@pytest.mark.parametrize("entidad", sorted(_RESOURCE_BY_ENTITY))
def test_solo_estudiante_no_importa_en_bloque(entidad: str) -> None:
    respuesta = TestClient(app, raise_server_exceptions=False).post(
        f"/api/v1/bulk/{entidad}",
        headers=identidad_solo_estudiante(),
        files={"file": ("datos.csv", b"a,b\n1,2\n", "text/csv")},
    )
    assert respuesta.status_code == 403, entidad


def test_la_suite_no_esta_vacia() -> None:
    """Si el listado de rutas dejara de funcionar, la suite pasaría sin probar nada."""
    assert len(rutas_docentes(app, NO_DOCENTES)) > 40
