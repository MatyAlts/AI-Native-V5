"""Aceptación HU-096, lado servidor (orquestador, antes de construir; el
constructor no la modifica).

Pedido de Juani (07/12/2026): el alumno tiene que poder salir de una comisión.
Caso real: una cuenta inscripta en la Test y en la oficial del Pre (misma
materia) recibe 422 «La comision declarada no es la del trabajo practico» al
entregar en la oficial, porque el campus toma la primera comisión de la materia.
Decisión de Juani: la baja saca al alumno de la comisión pero su trabajo queda
guardado; si vuelve con el código, se reactiva.

DISEÑO PEDIDO (el contrato que fijan estas pruebas)
---------------------------------------------------
- `ComisionService.leave_comision(comision_id, user) -> None`: busca la
  inscripción del que llama (`student_pseudonym == user.id`) en esa comisión,
  no borrada; si no hay, 404. Si hay: borrado lógico (`deleted_at`) y una fila
  de `AuditLog` con `action="inscripcion.self_delete"`, `user_id=user.id`,
  `resource_type="inscripcion"`. No toca `usuarios_comision`, ni borra nada
  con DELETE: solo esa inscripción.
- Ruta `DELETE /api/v1/comisiones/{comision_id}/inscripcion` (singular: la
  propia), 204, con `get_current_user` como el `/join` (el alumno solo puede
  darse de baja a sí mismo: no recibe ningún pseudónimo).
- `join_by_invite_code`: si el alumno tiene una inscripción BORRADA en esa
  comisión, la reactiva (`deleted_at = None`, `estado = "activa"`) en lugar de
  insertar otra. La UNIQUE (tenant, comision, student_pseudonym) no contempla
  el borrado lógico: insertar una segunda fila rompe en Postgres.

C02  La baja marca `deleted_at` y audita `inscripcion.self_delete`.
C03  El listado del docente sigue excluyendo inscripciones borradas.
C04  La baja no ejecuta UPDATE ni DELETE: solo cambia la inscripción cargada.
C05  Volver con el código reactiva la misma fila y no inserta otra.
C06  `/materias/mias` sigue excluyendo inscripciones borradas (el campus deja
     de ofrecer la comisión de la que salió).
N01  Sin inscripción propia en esa comisión: 404; la consulta filtra por el
     pseudónimo del que llama.
N03  La baja no toca `usuarios_comision`.
"""

from __future__ import annotations

import inspect
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.models import AuditLog, Comision, Inscripcion, UsuarioComision
from academic_service.services.comision_service import ComisionService
from fastapi import HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
RAIZ_SERVICIO = Path(__file__).resolve().parents[2]


def _alumno() -> User:
    uid = uuid4()
    return User(
        id=uid,
        tenant_id=TENANT,
        email="alumno@example.com",
        roles=frozenset({"estudiante"}),
        realm=str(TENANT),
    )


def _inscripcion(comision_id: UUID, pseudonym: UUID, borrada: bool = False) -> Inscripcion:
    insc = Inscripcion(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=comision_id,
        student_pseudonym=pseudonym,
        rol="regular",
        estado="activa",
        fecha_inscripcion=date(2026, 11, 30),
    )
    insc.deleted_at = (
        __import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").UTC)
        if borrada
        else None
    )
    return insc


def _result(obj: object | None) -> MagicMock:
    r = MagicMock()
    r.scalar_one_or_none.return_value = obj
    r.scalars.return_value.all.return_value = [] if obj is None else [obj]
    r.scalars.return_value.first.return_value = obj
    r.first.return_value = obj
    return r


def _entidad(stmt: object) -> object | None:
    try:
        return stmt.column_descriptions[0]["entity"]  # type: ignore[attr-defined]
    except Exception:
        return None


def _sql(stmt: object) -> str:
    try:
        return str(stmt.compile(compile_kwargs={"literal_binds": False}))  # type: ignore[attr-defined]
    except Exception:
        return str(stmt)


class _Sesion:
    """Sesión falsa que responde según la entidad del SELECT y respeta el
    filtro `deleted_at IS NULL` sobre inscripciones, como lo haría Postgres."""

    def __init__(self, comision: Comision | None, inscripcion: Inscripcion | None) -> None:
        self.comision = comision
        self.inscripcion = inscripcion
        self.ejecutadas: list[object] = []
        self.agregados: list[object] = []
        self.add = MagicMock(side_effect=self.agregados.append)
        self.add_all = MagicMock(side_effect=lambda xs: self.agregados.extend(xs))
        self.delete = AsyncMock()
        self.flush = AsyncMock()
        self.commit = AsyncMock()
        self.refresh = AsyncMock()

    async def execute(self, stmt: object, *a: object, **k: object) -> MagicMock:
        self.ejecutadas.append(stmt)
        ent = _entidad(stmt)
        if ent is Comision:
            return _result(self.comision)
        if ent is Inscripcion:
            insc = self.inscripcion
            sql = _sql(stmt).lower()
            if insc is not None and insc.deleted_at is not None and "deleted_at is null" in sql:
                return _result(None)
            return _result(insc)
        return _result(None)

    async def get(self, model: object, ident: object) -> object | None:
        if model is Comision:
            return self.comision
        return None


def _comision() -> Comision:
    c = Comision(id=uuid4(), tenant_id=TENANT)
    c.invite_code = "CGM45A"
    c.deleted_at = None
    return c


async def _leave(svc: ComisionService, comision_id: UUID, user: User) -> None:
    if not hasattr(svc, "leave_comision"):
        pytest.fail("falta ComisionService.leave_comision")
    await svc.leave_comision(comision_id, user)


# ── C02 ───────────────────────────────────────────────────────────────


async def test_c02_baja_marca_borrado_y_audita() -> None:
    user = _alumno()
    com = _comision()
    insc = _inscripcion(com.id, user.id)
    ses = _Sesion(com, insc)
    await _leave(ComisionService(ses), com.id, user)  # type: ignore[arg-type]

    assert insc.deleted_at is not None, "la inscripción no quedó borrada"
    audits = [a for a in ses.agregados if isinstance(a, AuditLog)]
    assert len(audits) == 1, f"se esperaba una fila de auditoría, hay {len(audits)}"
    a = audits[0]
    assert a.action == "inscripcion.self_delete"
    assert a.user_id == user.id
    assert a.resource_type == "inscripcion"
    assert a.resource_id == insc.id


# ── C03 y C06: los listados siguen excluyendo lo borrado ───────────────


async def test_c03_listado_docente_excluye_borradas() -> None:
    com = _comision()
    ses = _Sesion(com, None)
    svc = ComisionService(ses)  # type: ignore[arg-type]
    svc.repo.get_or_404 = AsyncMock(return_value=com)  # type: ignore[method-assign]
    await svc.list_inscripciones(com.id, user=None, is_staff=True)
    sqls = [_sql(s).lower() for s in ses.ejecutadas if _entidad(s) is Inscripcion]
    assert sqls, "list_inscripciones no consultó inscripciones"
    assert all("deleted_at is null" in s for s in sqls)


def test_c06_mis_materias_excluye_borradas() -> None:
    src = (RAIZ_SERVICIO / "src/academic_service/routes/materias.py").read_text()
    inicio = src.index("async def list_mis_materias")
    cuerpo = src[inicio : inicio + 6000]
    assert "i.deleted_at IS NULL" in cuerpo


# ── C04 y N03: solo cambia la inscripción cargada ──────────────────────


async def test_c04_n03_no_ejecuta_update_ni_delete_ni_toca_docentes() -> None:
    user = _alumno()
    com = _comision()
    insc = _inscripcion(com.id, user.id)
    ses = _Sesion(com, insc)
    await _leave(ComisionService(ses), com.id, user)  # type: ignore[arg-type]

    for s in ses.ejecutadas:
        sql = _sql(s).lower()
        assert not sql.lstrip().startswith(("update", "delete")), f"sentencia de escritura: {sql}"
        assert "usuarios_comision" not in sql, "la baja consultó o tocó usuarios_comision"
    ses.delete.assert_not_called()
    assert not any(isinstance(x, UsuarioComision) for x in ses.agregados)
    assert not any(isinstance(x, Inscripcion) for x in ses.agregados), "agregó una inscripción"


# ── C05: volver con el código reactiva ─────────────────────────────────


async def test_c05_join_reactiva_la_misma_fila() -> None:
    user = _alumno()
    com = _comision()
    insc = _inscripcion(com.id, user.id, borrada=True)
    insc.estado = "abandono"
    ses = _Sesion(com, insc)
    out = await ComisionService(ses).join_by_invite_code("cgm45a", user)  # type: ignore[arg-type]

    assert out is com
    assert insc.deleted_at is None, "no reactivó la inscripción borrada"
    assert insc.estado == "activa"
    nuevas = [x for x in ses.agregados if isinstance(x, Inscripcion)]
    assert nuevas == [], "insertó una inscripción nueva: choca con la UNIQUE en Postgres"


async def test_c05_join_sin_inscripcion_previa_sigue_creando() -> None:
    user = _alumno()
    com = _comision()
    ses = _Sesion(com, None)
    await ComisionService(ses).join_by_invite_code("CGM45A", user)  # type: ignore[arg-type]
    nuevas = [x for x in ses.agregados if isinstance(x, Inscripcion)]
    assert len(nuevas) == 1 and nuevas[0].student_pseudonym == user.id


async def test_c05_join_ya_activo_es_idempotente() -> None:
    user = _alumno()
    com = _comision()
    insc = _inscripcion(com.id, user.id)
    ses = _Sesion(com, insc)
    await ComisionService(ses).join_by_invite_code("CGM45A", user)  # type: ignore[arg-type]
    assert [x for x in ses.agregados if isinstance(x, Inscripcion)] == []
    assert insc.deleted_at is None


# ── N01 ────────────────────────────────────────────────────────────────


async def test_n01_sin_inscripcion_propia_es_404() -> None:
    user = _alumno()
    com = _comision()
    ses = _Sesion(com, None)
    with pytest.raises(HTTPException) as e:
        await _leave(ComisionService(ses), com.id, user)  # type: ignore[arg-type]
    assert e.value.status_code == 404


async def test_n01_ya_borrada_es_404() -> None:
    user = _alumno()
    com = _comision()
    ses = _Sesion(com, _inscripcion(com.id, user.id, borrada=True))
    with pytest.raises(HTTPException) as e:
        await _leave(ComisionService(ses), com.id, user)  # type: ignore[arg-type]
    assert e.value.status_code == 404


async def test_n01_la_consulta_filtra_por_quien_llama() -> None:
    user = _alumno()
    com = _comision()
    ses = _Sesion(com, _inscripcion(com.id, user.id))
    await _leave(ComisionService(ses), com.id, user)  # type: ignore[arg-type]
    consultas = [s for s in ses.ejecutadas if _entidad(s) is Inscripcion]
    assert consultas, "no consultó la inscripción"
    params = consultas[0].compile().params  # type: ignore[attr-defined]
    assert user.id in params.values(), "la consulta no filtra por el pseudónimo del que llama"
    assert com.id in params.values(), "la consulta no filtra por la comisión"


def test_n01_la_ruta_no_recibe_pseudonimo() -> None:
    from academic_service.routes import comisiones as rutas

    ruta = next(
        (
            r
            for r in rutas.comisiones_router.routes
            if getattr(r, "path", "").endswith("/{comision_id}/inscripcion")
            and "DELETE" in getattr(r, "methods", set())
        ),
        None,
    )
    assert ruta is not None, "falta DELETE /comisiones/{comision_id}/inscripcion"
    assert ruta.status_code == 204
    params = set(inspect.signature(ruta.endpoint).parameters)
    assert not {"student_pseudonym", "insc_id", "pseudonym"} & params, (
        "la baja propia no puede recibir a quién dar de baja"
    )
