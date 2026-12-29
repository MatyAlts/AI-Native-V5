"""Ninguna ruta de docente del content-service se abre sin ser del equipo de la materia.

El motor, las tres cuentas y los límites están en
`platform_test_utils.acceso_docente`. Con `pytest -s` imprime ruta por ruta.

El content-service no tiene las tablas de pertenencia: se las pregunta al
academic-service por HTTP. Acá se reemplaza SOLO ese pedido (responde según lo
sembrado); los chequeos (`assert_staff_de_materia`, `assert_lee_material`,
`assert_material_owner`) corren de verdad.

AL AGREGAR UNA RUTA: sumala a `RUTAS` con su clase, o este test falla.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Any

import pytest
from content_service.auth import dependencies
from content_service.db import session as db_session
from content_service.main import app
from content_service.models import Chunk, Material
from content_service.models.base import Base
from content_service.routes import materiales
from content_service.schemas import RetrievalResponse
from platform_ops.storage import MockStorage
from platform_test_utils.acceso_docente import (
    Cerrada,
    Clase,
    Docente,
    Exenta,
    Filtrada,
    Pedido,
    insertar,
    motor_sqlite,
    recorrer,
)
from sqlalchemy.ext.asyncio import async_sessionmaker

IDS = [
    "tenant",
    "ajena",
    "alumno",
    "docente",
    "otro",
    "materia",
    "materia_b",
    "comision_id",
    "comision_b",
    "material_id",
    "material_propio",
]


async def _sembrar(archivo: Path, m: dict[str, Any]) -> None:
    motor = motor_sqlite(archivo)
    async with motor.begin() as conexion:
        await conexion.run_sync(Base.metadata.create_all)
    # `material_id` lo subió un colega; `material_propio`, el docente.
    for clave, autor in (("material_id", "otro"), ("material_propio", "docente")):
        await insertar(
            motor,
            Material.__table__,
            id=m[clave],
            tenant_id=m["tenant"],
            materia_id=m["materia"],
            tipo="markdown",
            nombre="apunte.md",
            tamano_bytes=4,
            storage_path=f"mock://{clave}",
            estado="indexed",
            uploaded_by=m[autor],
            meta={},
            chunks_count=1,
        )
        await insertar(
            motor,
            Chunk.__table__,
            tenant_id=m["tenant"],
            material_id=m[clave],
            materia_id=m["materia"],
            contenido="texto",
            contenido_hash="0" * 64,
            position=0,
            meta={},
        )
    await motor.dispose()


@pytest.fixture
def mundo_nuevo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    m: dict[str, Any] = {clave: uuid.uuid4() for clave in IDS}
    m["secretos"] = [m["material_id"]]

    async def comisiones_como_staff(*, user_id: uuid.UUID, **_: Any):
        return {
            m["docente"]: [(m["comision_id"], m["materia"])],
            m["ajena"]: [(m["comision_b"], m["materia_b"])],
        }.get(user_id, [])

    async def sin_resultados(*_: Any, **__: Any) -> RetrievalResponse:
        # La búsqueda vectorial es SQL de pgvector: no corre en SQLite.
        return RetrievalResponse(
            chunks=[], chunks_used_hash="0" * 64, latency_ms=0, rerank_applied=False
        )

    almacenamiento = MockStorage()
    monkeypatch.setattr(dependencies, "comisiones_como_staff", comisiones_como_staff)
    monkeypatch.setattr(materiales, "get_storage", lambda: almacenamiento)
    monkeypatch.setattr(materiales.RetrievalService, "retrieve", sin_resultados)

    plantilla_db = tmp_path / "plantilla.db"

    async def nuevo() -> dict[str, Any]:
        if not plantilla_db.exists():
            await _sembrar(plantilla_db, m)
        copia = tmp_path / f"{uuid.uuid4().hex}.db"
        shutil.copy(plantilla_db, copia)
        motor = motor_sqlite(copia)
        monkeypatch.setattr(db_session, "_engine", motor)
        monkeypatch.setattr(
            db_session, "_session_factory", async_sessionmaker(motor, expire_on_commit=False)
        )
        return m

    return nuevo


_PROPIO = Pedido(ids={"material_id": "material_propio"})
_BASE = "/api/v1/materiales"

RUTAS: dict[str, Clase] = {
    "GET /": Exenta("publica"),
    "GET /health": Exenta("publica"),
    "GET /health/live": Exenta("publica"),
    "GET /health/ready": Exenta("publica"),
    f"POST {_BASE}": Docente(
        Pedido(
            cuerpo="# apunte\n\ntexto de prueba\n",
            archivo="apunte.md",
            datos={"materia_id": "$materia"},
        )
    ),
    f"GET {_BASE}": Filtrada(),
    f"GET {_BASE}/{{material_id}}": Docente(deniega=404),
    f"GET {_BASE}/{{material_id}}/chunks": Docente(deniega=404),
    # Borrar y reprocesar son de quien subió el material, no de la comisión: el
    # control positivo es el autor. 409: el archivo sembrado no está en storage.
    f"POST {_BASE}/{{material_id}}/reingest": Docente(_PROPIO, deniega=404),
    f"DELETE {_BASE}/{{material_id}}": Docente(_PROPIO, deniega=404),
    f"POST {_BASE}/probar-retrieval": Docente(
        Pedido(json={"query": "variables", "materia_id": "$materia"})
    ),
    "POST /api/v1/retrieve": Cerrada(
        "solo cuentas de servicio (no esta en el ROUTE_MAP del gateway)",
        Pedido(json={"query": "variables", "materia_id": "$materia"}),
    ),
}


async def test_ninguna_ruta_de_docente_se_abre_sin_ser_de_la_materia(mundo_nuevo) -> None:
    informe, fallas = await recorrer(app, RUTAS, mundo_nuevo)

    print("\n".join(informe))
    assert fallas == [], "\n" + "\n".join(fallas)
