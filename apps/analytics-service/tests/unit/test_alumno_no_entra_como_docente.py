"""Ninguna ruta de docente del analytics-service se abre sin ser docente de la comisión.

El motor, las tres cuentas y los límites están en
`platform_test_utils.acceso_docente`. Con `pytest -s` imprime ruta por ruta.

El `conftest` del servicio apaga `ENFORCE_COMISION_ACCESS`; acá se PRENDE, como
en producción. Las tres bases (académica, CTR y clasificador) son una sola
SQLite con las tablas de los modelos de cada servicio.

AL AGREGAR UNA RUTA: sumala a `RUTAS` con su clase, o este test falla.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from academic_service.models.base import Base as BaseAcademica
from analytics_service import config
from analytics_service import db as analytics_db
from analytics_service.main import app
from analytics_service.services.export import get_job_store
from classifier_service.models import Base as BaseClasificador
from ctr_service.models.base import Base as BaseCtr
from platform_ops import ExportJob, JobStatus
from platform_test_utils.acceso_docente import (
    Cerrada,
    Clase,
    Compartida,
    Docente,
    Exenta,
    Pedido,
    insertar,
    motor_sqlite,
    recorrer,
)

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
]
_BASES = (BaseAcademica, BaseCtr, BaseClasificador)


async def _sembrar(archivo: Path, m: dict[str, Any]) -> None:
    motor = motor_sqlite(archivo, uuid_sin_guiones=True)
    async with motor.begin() as conexion:
        for base in _BASES:
            await conexion.run_sync(base.metadata.create_all)

    async def fila(tabla: str, **valores: Any) -> None:
        base = next(b for b in _BASES if tabla in b.metadata.tables)
        await insertar(motor, base.metadata.tables[tabla], tenant_id=m["tenant"], **valores)

    vigencia = date.today() - timedelta(days=30)
    for comision, materia, docente in (
        ("comision_id", "materia", "docente"),
        ("comision_b", "materia_b", "ajena"),
    ):
        await fila("comisiones", id=m[comision], materia_id=m[materia], codigo=comision)
        await fila(
            "usuarios_comision",
            comision_id=m[comision],
            user_id=m[docente],
            rol="titular",
            fecha_desde=vigencia,
        )
    await fila(
        "inscripciones",
        comision_id=m["comision_id"],
        student_pseudonym=m["alumno"],
        estado="activa",
        fecha_inscripcion=vigencia,
    )
    # Un episodio cerrado de OTRO alumno de la comisión.
    await fila(
        "episodes",
        id=m["episode_id"],
        comision_id=m["comision_id"],
        student_pseudonym=m["otro"],
        problema_id=uuid.uuid4(),
        estado="closed",
        events_count=1,
        meta={},
    )
    await fila(
        "events",
        episode_id=m["episode_id"],
        event_uuid=uuid.uuid4(),
        seq=0,
        event_type="episodio_abierto",
        ts=datetime.now(UTC),
        payload={},
    )
    await motor.dispose()


@pytest.fixture
def mundo_nuevo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config.settings, "enforce_comision_access", True)
    for url in ("academic_db_url", "ctr_store_url", "classifier_db_url"):
        monkeypatch.setattr(config.settings, url, "sqlite://reemplazada")
    getters = (
        analytics_db.get_academic_engine,
        analytics_db.get_ctr_engine,
        analytics_db.get_classifier_engine,
    )

    m: dict[str, Any] = {clave: uuid.uuid4() for clave in IDS}
    m |= {"episode_id": uuid.uuid4(), "job_id": uuid.uuid4(), "secretos": []}
    m["student_pseudonym"] = m["otro"]
    plantilla_db = tmp_path / "plantilla.db"

    async def nuevo() -> dict[str, Any]:
        if not plantilla_db.exists():
            await _sembrar(plantilla_db, m)
        copia = tmp_path / f"{uuid.uuid4().hex}.db"
        shutil.copy(plantilla_db, copia)
        motor = motor_sqlite(copia, uuid_sin_guiones=True)
        for getter in getters:
            getter.cache_clear()
        monkeypatch.setattr(analytics_db, "_make", lambda _url: motor)
        # Un export ya terminado, pedido por el docente.
        await get_job_store().enqueue(
            ExportJob(
                job_id=m["job_id"],
                status=JobStatus.SUCCEEDED,
                comision_id=m["comision_id"],
                requested_by_user_id=m["docente"],
                requested_at=datetime.now(UTC),
                tenant_id=m["tenant"],
                period_days=30,
                include_prompts=False,
                salt_hash="x",
                cohort_alias="COHORT",
                result_payload={"episodes": []},
            )
        )
        return m

    get_job_store.cache_clear()
    yield nuevo
    get_job_store.cache_clear()
    for getter in getters:
        getter.cache_clear()


_DE_COMISION = Docente(Pedido(query={"comision_id": "$comision_id"}))
_DE_LA_COHORTE = Docente()
_PROPIO = Exenta("la identidad sale del token: solo datos del que llama")
_DE_QUIEN_LO_PIDIO = Docente(deniega=404)
_ADMIN = Cerrada("solo superadmin y docente_admin")
_COHORTE = "/api/v1/analytics/cohort/{comision_id}"
_ALUMNO = "/api/v1/analytics/student/{student_pseudonym}"

RUTAS: dict[str, Clase] = {
    "GET /": Exenta("publica"),
    "GET /health": Exenta("publica"),
    "GET /health/live": Exenta("publica"),
    "GET /health/ready": Exenta("publica"),
    # Sin `cohort_id` es una cuenta sobre los números que manda el propio caller.
    "POST /api/v1/analytics/kappa": Docente(
        Pedido(
            json={
                "cohort_id": "$comision_id",
                "ratings": [
                    {
                        "episode_id": "$episode_id",
                        "rater_a": "delegacion_pasiva",
                        "rater_b": "delegacion_pasiva",
                    }
                ],
            }
        )
    ),
    "GET /api/v1/analytics/kappa/sample": _DE_COMISION,
    "GET /api/v1/analytics/interrater/aggregate": Docente(Pedido(query={"materia_id": "$materia"})),
    "POST /api/v1/analytics/cohort/export": Docente(
        Pedido(json={"comision_id": "$comision_id", "salt": "0123456789abcdef"})
    ),
    "GET /api/v1/analytics/cohort/export/{job_id}/status": _DE_QUIEN_LO_PIDIO,
    "GET /api/v1/analytics/cohort/export/{job_id}/download": _DE_QUIEN_LO_PIDIO,
    f"GET {_COHORTE}/progression": _DE_LA_COHORTE,
    f"GET {_COHORTE}/episodes/resumen": _DE_LA_COHORTE,
    f"GET {_COHORTE}/cii-quartiles": _DE_LA_COHORTE,
    f"GET {_COHORTE}/alerts-summary": _DE_LA_COHORTE,
    f"GET {_COHORTE}/adversarial-events": _DE_LA_COHORTE,
    f"GET {_COHORTE}/integrity-events": _DE_LA_COHORTE,
    "GET /api/v1/analytics/episode/{episode_id}/n-level-distribution": Docente(),
    f"GET {_ALUMNO}/cii-evolution-longitudinal": _DE_COMISION,
    f"GET {_ALUMNO}/episodes": _DE_COMISION,
    f"GET {_ALUMNO}/alerts": _DE_COMISION,
    "GET /api/v1/analytics/student/me/cii-evolution-longitudinal": _PROPIO,
    "GET /api/v1/analytics/student/me/episodes": _PROPIO,
    "GET /api/v1/analytics/student/me/reflections": _PROPIO,
    # Trae las estadísticas de la cohorte: inscripto o docente.
    "GET /api/v1/analytics/student/me/alerts": Compartida(
        Pedido(query={"comision_id": "$comision_id"})
    ),
    "GET /api/v1/export/caliper/{episode_id}": Docente(),
    "GET /api/v1/export/xapi/{episode_id}": Docente(),
    "POST /api/v1/analytics/ab-test-profiles": Cerrada(
        "solo superadmin y docente_admin",
        Pedido(json={"episodes": [], "profiles": []}),
    ),
    "GET /api/v1/analytics/governance/events": _ADMIN,
    "GET /api/v1/analytics/pedagogia": _ADMIN,
    "GET /api/v1/analytics/pedagogia/scopes": _ADMIN,
}


async def test_ninguna_ruta_de_docente_se_abre_sin_ser_de_la_comision(mundo_nuevo) -> None:
    informe, fallas = await recorrer(app, RUTAS, mundo_nuevo)

    print("\n".join(informe))
    assert fallas == [], "\n" + "\n".join(fallas)
