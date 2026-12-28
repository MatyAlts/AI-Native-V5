"""Controles menores del academic-service (instrumentos, versiones, canje).

- Los tres resúmenes de instrumentos por cohorte exigen ser staff de ESA
  comisión (o supervisión). Antes alcanzaba el permiso de rol.
- Una respuesta a un instrumento tiene que ser de la versión vigente. La
  unicidad incluye la versión: inventar otra dejaba responder de nuevo.
- La cadena de versiones de una TP exige acceso a su comisión; un alumno ve
  solo las publicadas.
- Volver a una comisión con el código no pisa `aprobado` ni `desaprobado`.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.models import Comision, Inscripcion
from academic_service.routes import instrumentos as ruta_instrumentos
from academic_service.routes import tareas_practicas as ruta_tps
from academic_service.schemas.instrumentos import (
    CuestionarioIACreate,
    PretestAutoeficaciaCreate,
    TestTransferenciaCreate,
)
from academic_service.services import comision_service
from academic_service.services.comision_service import ComisionService
from academic_service.services.instrumentos_content import (
    CUESTIONARIO_IA_VERSION,
    PRETEST_AUTOEFICACIA_VERSION,
    TEST_TRANSFERENCIA_VERSION,
)
from fastapi import HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = uuid4()
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=uuid4(), tenant_id=TENANT, email="alguien@utn.edu.ar", roles=roles, realm=str(TENANT)
    )


def _membresia(
    monkeypatch: pytest.MonkeyPatch, *, staff_de: set[UUID], inscripto_en: set[UUID]
) -> None:
    async def _staff(_s: Any, _u: UUID) -> set[UUID]:
        return staff_de

    async def _inscripto(_s: Any, _u: UUID) -> set[UUID]:
        return inscripto_en

    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _staff)
    monkeypatch.setattr(comision_service, "comisiones_inscriptas_del_usuario", _inscripto)


def _db_con_conteo(valor: int = 0) -> MagicMock:
    db = MagicMock()
    resultado = MagicMock()
    resultado.scalar_one.return_value = valor
    resultado.scalar.return_value = valor
    resultado.all.return_value = []
    resultado.one.return_value = MagicMock(n=valor, total=valor)
    db.execute = AsyncMock(return_value=resultado)
    return db


# ── Resúmenes de instrumentos ────────────────────────────────────────

RESUMENES = [
    ruta_instrumentos.get_cuestionario_ia_cohort_summary,
    ruta_instrumentos.get_pretest_cohort_summary,
    ruta_instrumentos.get_transferencia_cohort_summary,
]


@pytest.mark.parametrize("resumen", RESUMENES, ids=lambda f: f.__name__)
async def test_el_resumen_de_otra_comision_da_403_y_no_consulta_nada(
    monkeypatch: pytest.MonkeyPatch, resumen: Any
) -> None:
    # Staff de OTRA comisión e inscripto en esta: ninguna de las dos alcanza.
    _membresia(monkeypatch, staff_de={uuid4()}, inscripto_en={COMISION})
    db = _db_con_conteo()

    with pytest.raises(HTTPException) as exc:
        await resumen(comision_id=COMISION, user=_user(), db=db)

    assert exc.value.status_code == 403
    db.execute.assert_not_awaited()


@pytest.mark.parametrize("resumen", RESUMENES, ids=lambda f: f.__name__)
async def test_el_staff_de_la_comision_pasa_la_compuerta(
    monkeypatch: pytest.MonkeyPatch, resumen: Any
) -> None:
    _membresia(monkeypatch, staff_de={COMISION}, inscripto_en=set())
    db = _db_con_conteo()

    try:
        await resumen(comision_id=COMISION, user=_user(), db=db)
    except HTTPException as exc:  # pragma: no cover - no debería
        pytest.fail(f"el staff recibió {exc.status_code}")
    except Exception:
        pass

    db.execute.assert_awaited()


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_la_supervision_ve_el_resumen_sin_ser_staff(
    monkeypatch: pytest.MonkeyPatch, rol: str
) -> None:
    _membresia(monkeypatch, staff_de=set(), inscripto_en=set())
    db = _db_con_conteo()

    try:
        await ruta_instrumentos.get_cuestionario_ia_cohort_summary(
            comision_id=COMISION, user=_user(frozenset({rol})), db=db
        )
    except HTTPException as exc:  # pragma: no cover
        pytest.fail(f"la supervisión recibió {exc.status_code}")
    except Exception:
        pass

    db.execute.assert_awaited()


# ── Versión del instrumento ──────────────────────────────────────────


def _altas() -> list[tuple[Any, Any, str]]:
    alumno = uuid4()
    return [
        (
            ruta_instrumentos.create_cuestionario_ia,
            lambda v: CuestionarioIACreate(
                comision_id=COMISION, student_pseudonym=alumno, instrument_version=v, responses={}
            ),
            CUESTIONARIO_IA_VERSION,
        ),
        (
            ruta_instrumentos.create_pretest_autoeficacia,
            lambda v: PretestAutoeficaciaCreate(
                comision_id=COMISION, student_pseudonym=alumno, instrument_version=v, responses={}
            ),
            PRETEST_AUTOEFICACIA_VERSION,
        ),
        (
            ruta_instrumentos.create_test_transferencia,
            lambda v: TestTransferenciaCreate(
                comision_id=COMISION,
                student_pseudonym=alumno,
                instrument_version=v,
                group_assignment="experimental",
                test_id="no-existe",
                time_taken_seconds=10,
                response_detail={},
            ),
            TEST_TRANSFERENCIA_VERSION,
        ),
    ]


@pytest.mark.parametrize("caso", range(3), ids=["cuestionario", "pretest", "transferencia"])
async def test_una_version_inventada_da_422_y_no_guarda(
    monkeypatch: pytest.MonkeyPatch, caso: int
) -> None:
    alta, pedido, vigente = _altas()[caso]
    _membresia(monkeypatch, staff_de=set(), inscripto_en={COMISION})
    db = MagicMock()
    db.add = MagicMock()

    with pytest.raises(HTTPException) as exc:
        await alta(data=pedido(vigente + "-otra"), user=_user(), db=db)

    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "version_no_vigente"
    assert exc.value.detail["instrument_version"] == vigente
    db.add.assert_not_called()


@pytest.mark.parametrize("caso", range(3), ids=["cuestionario", "pretest", "transferencia"])
async def test_la_version_vigente_pasa_ese_control(
    monkeypatch: pytest.MonkeyPatch, caso: int
) -> None:
    """Con la versión vigente el rechazo, si hay, es por el contenido."""
    alta, pedido, vigente = _altas()[caso]
    _membresia(monkeypatch, staff_de=set(), inscripto_en={COMISION})

    with pytest.raises(HTTPException) as exc:
        await alta(data=pedido(vigente), user=_user(), db=MagicMock())

    assert exc.value.status_code == 422
    detalle = exc.value.detail
    assert not (isinstance(detalle, dict) and detalle.get("code") == "version_no_vigente")


async def test_el_catalogo_informa_la_version_vigente() -> None:
    catalogo = await ruta_instrumentos.get_cuestionario_ia_catalogo(user=_user())
    assert catalogo["instrument_version"] == CUESTIONARIO_IA_VERSION


# ── Versiones de una TP ──────────────────────────────────────────────


def _tp(estado: str, version: int) -> MagicMock:
    return MagicMock(
        id=uuid4(),
        comision_id=COMISION,
        estado=estado,
        version=version,
        titulo=f"TP v{version}",
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
    )


def _servicio_de_tps(monkeypatch: pytest.MonkeyPatch, ancla: MagicMock, cadena: list) -> MagicMock:
    svc = MagicMock()
    svc.get = AsyncMock(return_value=ancla)
    svc.list_versions = AsyncMock(return_value=cadena)
    monkeypatch.setattr(ruta_tps, "TareaPracticaService", lambda _db: svc)
    return svc


async def test_las_versiones_de_una_tp_de_otra_comision_dan_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _membresia(monkeypatch, staff_de={uuid4()}, inscripto_en={uuid4()})
    publicada = _tp("published", 1)
    svc = _servicio_de_tps(monkeypatch, publicada, [publicada])

    with pytest.raises(HTTPException) as exc:
        await ruta_tps.list_tarea_practica_versions(publicada.id, user=_user(), db=MagicMock())

    assert exc.value.status_code == 403
    svc.list_versions.assert_not_awaited()


async def test_el_staff_ve_toda_la_cadena(monkeypatch: pytest.MonkeyPatch) -> None:
    _membresia(monkeypatch, staff_de={COMISION}, inscripto_en=set())
    cadena = [_tp("published", 1), _tp("draft", 2)]
    _servicio_de_tps(monkeypatch, cadena[1], cadena)

    out = await ruta_tps.list_tarea_practica_versions(cadena[1].id, user=_user(), db=MagicMock())

    assert [v.version for v in out] == [1, 2]


async def test_el_alumno_inscripto_ve_solo_las_publicadas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _membresia(monkeypatch, staff_de=set(), inscripto_en={COMISION})
    cadena = [_tp("published", 1), _tp("draft", 2), _tp("archived", 3)]
    _servicio_de_tps(monkeypatch, cadena[0], cadena)

    out = await ruta_tps.list_tarea_practica_versions(cadena[0].id, user=_user(), db=MagicMock())

    assert [v.version for v in out] == [1]


async def test_el_alumno_que_pide_un_borrador_recibe_404(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _membresia(monkeypatch, staff_de=set(), inscripto_en={COMISION})
    borrador = _tp("draft", 2)
    svc = _servicio_de_tps(monkeypatch, borrador, [_tp("published", 1), borrador])

    with pytest.raises(HTTPException) as exc:
        await ruta_tps.list_tarea_practica_versions(borrador.id, user=_user(), db=MagicMock())

    assert exc.value.status_code == 404
    svc.list_versions.assert_not_awaited()


# ── Reinscripción ────────────────────────────────────────────────────


class _Sesion:
    def __init__(self, comision: Comision, inscripcion: Inscripcion) -> None:
        self.comision = comision
        self.inscripcion = inscripcion
        self.add = MagicMock()
        self.flush = AsyncMock()

    async def execute(self, stmt: Any, *a: Any, **k: Any) -> MagicMock:
        r = MagicMock()
        if "count(" in str(stmt).lower():
            r.scalar_one_or_none.return_value = 0
            return r
        entidad = stmt.column_descriptions[0]["entity"]
        r.scalar_one_or_none.return_value = (
            self.comision
            if entidad is Comision
            else self.inscripcion
            if entidad is Inscripcion
            else None
        )
        return r


@pytest.mark.parametrize(
    ("antes", "despues"),
    [
        ("aprobado", "aprobado"),
        ("desaprobado", "desaprobado"),
        ("abandono", "activa"),
        ("cursando", "activa"),
        ("activa", "activa"),
    ],
)
async def test_volver_con_el_codigo_no_pisa_el_resultado_de_cursada(
    antes: str, despues: str
) -> None:
    user = _user()
    comision = Comision(id=uuid4(), tenant_id=TENANT)
    comision.invite_code = "CGM45A"
    comision.deleted_at = None
    insc = Inscripcion(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=comision.id,
        student_pseudonym=user.id,
        rol="regular",
        estado=antes,
        fecha_inscripcion=date(2026, 3, 1),
    )
    insc.deleted_at = datetime(2026, 12, 1, tzinfo=UTC)

    await ComisionService(_Sesion(comision, insc)).join_by_invite_code("CGM45A", user)  # type: ignore[arg-type]

    assert insc.deleted_at is None
    assert insc.estado == despues
