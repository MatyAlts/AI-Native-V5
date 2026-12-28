"""El código de invitación solo no alcanza: cupo, período y baja por staff.

- Con la comisión llena, el canje da 409 `comision_completa`. Reactivar una
  inscripción también ocupa lugar. Quien ya está inscripto sigue entrando.
- Con el período cerrado o vencido, 409 `periodo_cerrado`. Antes de que
  empiece, se permite.
- A quien el staff dio de baja, 403 `baja_por_docente`. Quien salió solo
  (HU-096) se reactiva con el código.
- El alta manual reactiva la fila borrada en vez de insertar otra.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.models import AuditLog, Comision, Inscripcion, Periodo
from academic_service.schemas.inscripcion import InscripcionCreateIndividual, InscripcionOut
from academic_service.services import comision_service
from academic_service.services.comision_service import (
    ESTADO_BAJA_POR_STAFF,
    ComisionService,
)
from fastapi import HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
HOY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def _hoy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(comision_service, "hoy_argentina", lambda: HOY)


def _alumno() -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alumno@example.com",
        roles=frozenset({"estudiante", "docente"}),
        realm=str(TENANT),
    )


def _periodo(*, estado: str = "abierto", fin: date = HOY + timedelta(days=30)) -> Periodo:
    return Periodo(
        id=uuid4(),
        tenant_id=TENANT,
        codigo="2026-2",
        nombre="Segundo cuatrimestre",
        fecha_inicio=fin - timedelta(days=120),
        fecha_fin=fin,
        estado=estado,
    )


def _comision(periodo: Periodo, *, cupo: int = 50) -> Comision:
    c = Comision(id=uuid4(), tenant_id=TENANT, periodo_id=periodo.id, cupo_maximo=cupo)
    c.invite_code = "CGM45A"
    c.deleted_at = None
    return c


def _inscripcion(
    comision: Comision, pseudonym: UUID, *, borrada: bool = False, estado: str = "activa"
) -> Inscripcion:
    insc = Inscripcion(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=comision.id,
        student_pseudonym=pseudonym,
        rol="regular",
        estado=estado,
        fecha_inscripcion=date(2026, 11, 30),
    )
    insc.deleted_at = datetime(2026, 12, 1, tzinfo=UTC) if borrada else None
    return insc


def _result(obj: Any) -> MagicMock:
    r = MagicMock()
    r.scalar_one_or_none.return_value = obj
    return r


class _Sesion:
    """Responde según lo que pide cada SELECT: la comisión, el período, la
    inscripción del alumno o la cuenta de inscripciones vivas."""

    def __init__(
        self,
        comision: Comision,
        periodo: Periodo,
        inscripcion: Inscripcion | None = None,
        vivas: int = 0,
    ) -> None:
        self.comision = comision
        self.periodo = periodo
        self.inscripcion = inscripcion
        self.vivas = vivas
        self.sentencias: list[str] = []
        self.agregados: list[Any] = []
        self.add = MagicMock(side_effect=self.agregados.append)
        self.flush = AsyncMock()
        self.refresh = AsyncMock()

    async def execute(self, stmt: Any, *a: Any, **k: Any) -> MagicMock:
        sql = str(stmt).lower()
        self.sentencias.append(sql)
        if "count(" in sql:
            return _result(self.vivas)
        entidad = stmt.column_descriptions[0]["entity"]
        if entidad is Comision:
            return _result(self.comision)
        if entidad is Periodo:
            return _result(self.periodo)
        if entidad is Inscripcion:
            insc = self.inscripcion
            if insc is not None and "deleted_at is not null" in sql and insc.deleted_at is None:
                return _result(None)
            return _result(insc)
        return _result(None)

    async def get(self, model: Any, ident: Any) -> Any:
        return self.comision if model is Comision else None


async def _canjear(ses: _Sesion, user: User) -> Comision:
    return await ComisionService(ses).join_by_invite_code("CGM45A", user)  # type: ignore[arg-type]


def _nuevas(ses: _Sesion) -> list[Inscripcion]:
    return [x for x in ses.agregados if isinstance(x, Inscripcion)]


# ── Cupo ─────────────────────────────────────────────────────────────


async def test_con_lugar_el_canje_inscribe() -> None:
    periodo = _periodo()
    ses = _Sesion(_comision(periodo, cupo=50), periodo, vivas=49)
    user = _alumno()

    await _canjear(ses, user)

    assert [i.student_pseudonym for i in _nuevas(ses)] == [user.id]


async def test_comision_llena_da_409_y_no_inscribe() -> None:
    periodo = _periodo()
    ses = _Sesion(_comision(periodo, cupo=50), periodo, vivas=50)

    with pytest.raises(HTTPException) as exc:
        await _canjear(ses, _alumno())

    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "comision_completa"
    assert _nuevas(ses) == []


async def test_el_cupo_cuenta_solo_inscripciones_vivas_y_bloquea_la_comision() -> None:
    periodo = _periodo()
    ses = _Sesion(_comision(periodo), periodo)

    await _canjear(ses, _alumno())

    cuenta = next(s for s in ses.sentencias if "count(" in s)
    assert "deleted_at is null" in cuenta
    # Los canjes de un mismo código se ordenan sobre la fila de la comisión.
    assert "for update" in ses.sentencias[0]


async def test_reactivar_tambien_ocupa_lugar() -> None:
    periodo = _periodo()
    comision = _comision(periodo, cupo=50)
    user = _alumno()
    salio_solo = _inscripcion(comision, user.id, borrada=True)
    ses = _Sesion(comision, periodo, salio_solo, vivas=50)

    with pytest.raises(HTTPException) as exc:
        await _canjear(ses, user)

    assert exc.value.detail["code"] == "comision_completa"
    assert salio_solo.deleted_at is not None


async def test_quien_ya_esta_inscripto_entra_aunque_este_llena_y_cerrada() -> None:
    periodo = _periodo(estado="cerrado")
    comision = _comision(periodo, cupo=50)
    user = _alumno()
    ses = _Sesion(comision, periodo, _inscripcion(comision, user.id), vivas=50)

    assert await _canjear(ses, user) is comision
    assert ses.agregados == []


# ── Período ──────────────────────────────────────────────────────────


async def test_periodo_cerrado_da_409() -> None:
    periodo = _periodo(estado="cerrado")
    ses = _Sesion(_comision(periodo), periodo)

    with pytest.raises(HTTPException) as exc:
        await _canjear(ses, _alumno())

    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "periodo_cerrado"
    assert _nuevas(ses) == []


async def test_periodo_vencido_da_409_aunque_figure_abierto() -> None:
    periodo = _periodo(fin=HOY - timedelta(days=1))
    ses = _Sesion(_comision(periodo), periodo)

    with pytest.raises(HTTPException) as exc:
        await _canjear(ses, _alumno())

    assert exc.value.detail["code"] == "periodo_cerrado"


async def test_el_ultimo_dia_del_periodo_todavia_se_puede() -> None:
    periodo = _periodo(fin=HOY)
    ses = _Sesion(_comision(periodo), periodo)

    await _canjear(ses, _alumno())

    assert len(_nuevas(ses)) == 1


async def test_antes_de_que_empiece_el_periodo_se_puede() -> None:
    periodo = _periodo(fin=HOY + timedelta(days=200))
    periodo.fecha_inicio = HOY + timedelta(days=60)
    ses = _Sesion(_comision(periodo), periodo)

    await _canjear(ses, _alumno())

    assert len(_nuevas(ses)) == 1


# ── Baja por staff ───────────────────────────────────────────────────


async def test_la_baja_por_staff_marca_la_inscripcion() -> None:
    periodo = _periodo()
    comision = _comision(periodo)
    insc = _inscripcion(comision, uuid4())
    ses = _Sesion(comision, periodo, insc)
    admin = _alumno()

    await ComisionService(ses).remove_inscripcion(comision.id, insc.id, admin)  # type: ignore[arg-type]

    assert insc.deleted_at is not None
    assert insc.estado == ESTADO_BAJA_POR_STAFF
    acciones = [a.action for a in ses.agregados if isinstance(a, AuditLog)]
    assert acciones == ["inscripcion.delete"]


async def test_quien_fue_dado_de_baja_no_vuelve_con_el_codigo() -> None:
    periodo = _periodo()
    comision = _comision(periodo)
    user = _alumno()
    baja = _inscripcion(comision, user.id, borrada=True, estado=ESTADO_BAJA_POR_STAFF)
    ses = _Sesion(comision, periodo, baja)

    with pytest.raises(HTTPException) as exc:
        await _canjear(ses, user)

    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "baja_por_docente"
    assert baja.deleted_at is not None
    assert baja.estado == ESTADO_BAJA_POR_STAFF
    assert ses.agregados == []


async def test_quien_salio_solo_vuelve_con_el_codigo() -> None:
    periodo = _periodo()
    comision = _comision(periodo)
    user = _alumno()
    salio = _inscripcion(comision, user.id, borrada=True, estado="abandono")
    ses = _Sesion(comision, periodo, salio)

    await _canjear(ses, user)

    assert salio.deleted_at is None
    assert salio.estado == "activa"
    assert _nuevas(ses) == []


# ── Alta manual ──────────────────────────────────────────────────────


def _alta(pseudonym: UUID) -> InscripcionCreateIndividual:
    return InscripcionCreateIndividual(student_pseudonym=pseudonym, fecha_inscripcion=HOY)


async def test_el_alta_manual_reactiva_a_quien_fue_dado_de_baja() -> None:
    periodo = _periodo()
    comision = _comision(periodo)
    alumno = uuid4()
    baja = _inscripcion(comision, alumno, borrada=True, estado=ESTADO_BAJA_POR_STAFF)
    ses = _Sesion(comision, periodo, baja)
    svc = ComisionService(ses)  # type: ignore[arg-type]
    svc.repo.get_or_404 = AsyncMock(return_value=comision)  # type: ignore[method-assign]

    out = await svc.add_inscripcion(comision.id, _alta(alumno), _alumno())

    assert out is baja
    assert baja.deleted_at is None
    assert baja.estado == "activa"
    assert _nuevas(ses) == []


async def test_el_alta_manual_sin_fila_previa_inserta() -> None:
    periodo = _periodo()
    comision = _comision(periodo)
    alumno = uuid4()
    ses = _Sesion(comision, periodo, None)
    svc = ComisionService(ses)  # type: ignore[arg-type]
    svc.repo.get_or_404 = AsyncMock(return_value=comision)  # type: ignore[method-assign]

    await svc.add_inscripcion(comision.id, _alta(alumno), _alumno())

    assert [i.student_pseudonym for i in _nuevas(ses)] == [alumno]


def test_baja_no_se_puede_cargar_en_un_pedido_pero_si_se_devuelve() -> None:
    with pytest.raises(ValueError):
        InscripcionCreateIndividual(
            student_pseudonym=uuid4(),
            fecha_inscripcion=HOY,
            estado="baja",  # type: ignore[arg-type]
        )
    assert "baja" in InscripcionOut.model_fields["estado"].annotation.__args__
