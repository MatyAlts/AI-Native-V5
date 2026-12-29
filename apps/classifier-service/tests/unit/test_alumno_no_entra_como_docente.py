"""Ninguna ruta de docente del classifier-service se abre sin ser docente de la comisión.

El motor, las tres cuentas y los límites están en
`platform_test_utils.acceso_docente`. Con `pytest -s` imprime ruta por ruta.

Las rutas del estudio de codificación (ADR-063) no miran la comisión sino la
membresía del estudio: ninguna de las tres cuentas es miembro, así que las tres
reciben 403, incluida la del docente de la comisión.

Se reemplaza un solo pedido HTTP: quién es el dueño del episodio se le pregunta
al ctr-service. La membresía en `usuarios_comision` se consulta de verdad.

AL AGREGAR UNA RUTA: sumala a `RUTAS` con su clase, o este test falla.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from academic_service.models.base import Base as BaseAcademica
from classifier_service import db as classifier_db
from classifier_service.auth import acceso
from classifier_service.config import settings
from classifier_service.main import app
from classifier_service.models import Base
from classifier_service.routes import classify_ep
from classifier_service.services.aggregation import AggregatedStats, AppropriationCounts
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
    "comision_id",
    "comision_b",
    "episode_id",
]


async def _sembrar(archivo: Path, m: dict[str, Any]) -> None:
    motor = motor_sqlite(archivo, uuid_sin_guiones=True)
    async with motor.begin() as conexion:
        await conexion.run_sync(BaseAcademica.metadata.create_all)
        await conexion.run_sync(Base.metadata.create_all)

    async def fila(tabla: str, **valores: Any) -> None:
        metadata = Base.metadata if tabla in Base.metadata.tables else BaseAcademica.metadata
        await insertar(motor, metadata.tables[tabla], tenant_id=m["tenant"], **valores)

    vigencia = date.today() - timedelta(days=30)
    for comision, docente in (("comision_id", "docente"), ("comision_b", "ajena")):
        await fila("comisiones", id=m[comision], materia_id=uuid.uuid4(), codigo=comision)
        await fila(
            "usuarios_comision",
            comision_id=m[comision],
            user_id=m[docente],
            rol="titular",
            fecha_desde=vigencia,
        )
    await fila(
        "classifications",
        episode_id=m["episode_id"],
        comision_id=m["comision_id"],
        classifier_config_hash="0" * 64,
        appropriation="apropiacion_superficial",
        is_current=True,
        # Texto y no booleano: en SQLite `->>` devuelve 1 para `true`, en Postgres 'true'.
        features={"needs_review": "true", "subgrupo": {"key": "dependiente_delegador"}},
    )
    await fila("estudio_codificacion", clave="e1", titulo="Estudio", traza_version="traza_v1")
    await motor.dispose()


@pytest.fixture
def mundo_nuevo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "enforce_comision_access", True)
    monkeypatch.setattr(settings, "academic_db_url", "sqlite://reemplazada")

    m: dict[str, Any] = {clave: uuid.uuid4() for clave in IDS}
    m |= {"clave": "e1", "etiqueta": "v1", "secretos": [m["episode_id"]]}

    async def es_duenio_del_episodio(user: Any, _episode_id: uuid.UUID) -> bool:
        return user.id == m["otro"]

    monkeypatch.setattr(acceso, "es_duenio_del_episodio", es_duenio_del_episodio)

    # La serie diaria usa `date_trunc` de Postgres. El control va antes, en la ruta.
    async def sin_estadisticas(_s: Any, comision_id: uuid.UUID, dias: int) -> AggregatedStats:
        vacias = AppropriationCounts()
        return AggregatedStats(comision_id, dias, 0, vacias, None, None, None, None, None, [])

    monkeypatch.setattr(classify_ep, "aggregate_by_comision", sin_estadisticas)
    plantilla_db = tmp_path / "plantilla.db"

    async def nuevo() -> dict[str, Any]:
        if not plantilla_db.exists():
            await _sembrar(plantilla_db, m)
        copia = tmp_path / f"{uuid.uuid4().hex}.db"
        shutil.copy(plantilla_db, copia)
        motor = motor_sqlite(copia, uuid_sin_guiones=True)
        monkeypatch.setattr(classifier_db, "_engine", motor)
        monkeypatch.setattr(
            classifier_db,
            "_session_factory",
            async_sessionmaker(motor, expire_on_commit=False),
        )
        monkeypatch.setattr(acceso, "_academic_engine", motor)
        return m

    return nuevo


_DE_COMISION = Docente(Pedido(query={"comision_id": "$comision_id"}))
_RATING = {
    "episode_id": "$episode_id",
    "comision_id": "$comision_id",
    "label": "delegacion_pasiva",
}
_ESTUDIO = "/api/v1/interrater/estudios/{clave}"
_ANCLAS = f"{_ESTUDIO}/codebook/{{etiqueta}}/anclas"


def _del_estudio(json: Any = None, **query: Any) -> Cerrada:
    return Cerrada("membresia del estudio", Pedido(json=json, query=query))


RUTAS: dict[str, Clase] = {
    "GET /": Exenta("publica"),
    "GET /health": Exenta("publica"),
    "GET /health/live": Exenta("publica"),
    "GET /health/ready": Exenta("publica"),
    "GET /api/v1/classifier/config-hash": Exenta("un hash de configuracion, sin datos"),
    # ── Clasificaciones ───────────────────────────────────────────────
    "POST /api/v1/classify_episode/{episode_id}": Exenta(
        "lo dispara el alumno al cerrar; el acceso lo decide el ctr-service al leer la traza"
    ),
    "GET /api/v1/classifications/review-queue": Filtrada(),
    "POST /api/v1/classifications/{episode_id}/review": Docente(
        Pedido(json={"verdict": "apropiacion_reflexiva", "reason": "revisado"})
    ),
    "GET /api/v1/classifications/aggregated": _DE_COMISION,
    # La ven tambien el dueño del episodio: acá las tres cuentas no lo son.
    "GET /api/v1/classifications/{episode_id}": Docente(),
    # ── Codificación inter-jueces del piloto ──────────────────────────
    "GET /api/v1/interrater/sample": _DE_COMISION,
    "POST /api/v1/interrater/ratings": Docente(Pedido(json=_RATING)),
    "GET /api/v1/interrater/my-progress": Exenta("solo las etiquetas del que llama"),
    # ── Estudio de codificación ciega ─────────────────────────────────
    "POST /api/v1/interrater/estudios": Cerrada(
        "solo superadmin y docente_admin", Pedido(json={"clave": "e2", "titulo": "x"})
    ),
    "GET /api/v1/interrater/estudios/mis-membresias": Exenta("solo las propias"),
    f"GET {_ESTUDIO}/membresias": _del_estudio(),
    f"POST {_ESTUDIO}/membresias": _del_estudio({"email": "x@example.test", "rol": "investigador"}),
    f"DELETE {_ESTUDIO}/membresias/{{membresia_id}}": _del_estudio(),
    f"POST {_ESTUDIO}/codebook": _del_estudio({"etiqueta": "v2"}),
    f"PUT {_ESTUDIO}/codebook/{{etiqueta}}": _del_estudio({"contenido_md": "x"}),
    f"POST {_ESTUDIO}/codebook/{{etiqueta}}/congelar": _del_estudio(),
    f"PUT {_ESTUDIO}/codebook-vigente": _del_estudio({"etiqueta": "v1"}),
    f"GET {_ESTUDIO}/codebook/vigente": _del_estudio(),
    f"GET {_ESTUDIO}/codebook/versiones": _del_estudio(),
    f"GET {_ESTUDIO}/codebook/versiones/{{etiqueta}}": _del_estudio(),
    f"GET {_ESTUDIO}/items": _del_estudio(),
    f"GET {_ESTUDIO}/items/{{item_id}}/traza": _del_estudio(),
    f"GET {_ESTUDIO}/items/{{item_id}}/mi-etiqueta": _del_estudio(),
    f"PUT {_ESTUDIO}/items/{{item_id}}/mi-etiqueta": _del_estudio({}),
    f"POST {_ESTUDIO}/muestra": _del_estudio({}),
    f"POST {_ESTUDIO}/enunciados": _del_estudio({}),
    f"GET {_ESTUDIO}/enunciados": _del_estudio(),
    f"POST {_ESTUDIO}/enunciados/{{enunciado_id}}/revision": _del_estudio({}),
    f"POST {_ESTUDIO}/mi-codificacion/cerrar": _del_estudio(),
    f"GET {_ESTUDIO}/progreso": _del_estudio(),
    f"GET {_ANCLAS}": _del_estudio(),
    f"POST {_ANCLAS}": _del_estudio(
        {
            "episode_id": "$episode_id",
            "uso": "ejemplo",
            "orden": 0,
            "respuesta_esperada": {},
        }
    ),
    f"PUT {_ANCLAS}/{{item_id}}": _del_estudio({}),
    f"DELETE {_ANCLAS}/{{item_id}}": _del_estudio(),
    f"GET {_ESTUDIO}/entrenamiento": _del_estudio(),
    f"POST {_ESTUDIO}/entrenamiento/{{item_id}}/respuesta": _del_estudio({}),
    f"GET {_ESTUDIO}/exportacion": _del_estudio(contenido="etiquetas", formato="json"),
}


async def test_ninguna_ruta_de_docente_se_abre_sin_ser_de_la_comision(mundo_nuevo) -> None:
    informe, fallas = await recorrer(app, RUTAS, mundo_nuevo)

    print("\n".join(informe))
    assert fallas == [], "\n" + "\n".join(fallas)
