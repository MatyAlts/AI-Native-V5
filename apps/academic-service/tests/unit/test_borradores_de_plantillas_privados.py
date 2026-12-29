"""Un borrador de plantilla de TP lo ven y lo tocan solo su autor y la supervision.

EL PROBLEMA
-----------
Las lecturas de plantillas solo pasaban por Casbin, que le da `read` a los
roles `docente` y `estudiante`, y con Clerk los trae toda cuenta: cualquiera
leia la consigna de un borrador ajeno, en la lista o por id. Los colegas de la
materia ademas podian editarlo, y la respuesta de la edicion trae la consigna.

EL ARREGLO
----------
- `borrador_visible_para` filtra las consultas (lista y generacion con IA) y
  `puede_ver_template` decide sobre una fila ya leida. Una prueba compara la
  lista con el detalle para que los dos criterios no se separen.
- Un borrador ajeno responde 404, igual que un id inexistente, tambien al
  escribir.
- Publicadas y archivadas las lee el staff vigente de la materia (HU-121,
  ANV5-AUTHZ-013; antes las leia cualquiera). Aca todos son staff de la
  materia: lo que se prueba es la autoria, la membresia la prueba
  `test_alumno_no_entra_como_docente.py`.

Las consultas corren de verdad contra SQLite en memoria. Los usuarios llevan los
roles que emite el gateway en produccion (`estudiante,docente`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from academic_service.auth.dependencies import User
from academic_service.models import Materia, TareaPracticaTemplate
from academic_service.routes import tareas_practicas_templates as rutas
from academic_service.routes.tareas_practicas import TPGenerateRequest, generate_tarea_practica
from academic_service.schemas.tarea_practica_template import TareaPracticaTemplateUpdate
from academic_service.services import comision_service
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

TENANT = uuid4()
MATERIA = uuid4()
PERIODO = uuid4()
AUTOR = uuid4()

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(user_id: UUID | None = None, roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=user_id or uuid4(),
        tenant_id=TENANT,
        email="alguien@example.com",
        roles=roles,
        realm=str(TENANT),
    )


def _plantilla(
    estado: str,
    *,
    version: int = 1,
    codigo: str = "TP1",
    parent: UUID | None = None,
    autor: UUID = AUTOR,
) -> TareaPracticaTemplate:
    return TareaPracticaTemplate(
        id=uuid4(),
        tenant_id=TENANT,
        materia_id=MATERIA,
        periodo_id=PERIODO,
        codigo=codigo,
        titulo=f"{codigo} v{version}",
        consigna=f"CONSIGNA {estado}",
        peso=Decimal("0.5"),
        estado=estado,
        version=version,
        parent_template_id=parent,
        created_by=autor,
    )


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(TareaPracticaTemplate.__table__.create)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


@pytest.fixture(autouse=True)
def staff_de_la_materia(monkeypatch: pytest.MonkeyPatch) -> None:
    """Todos son staff de la materia: lo que se prueba es la autoria, no la membresia."""

    async def _materias(_session: Any, _user_id: UUID) -> set[UUID]:
        return {MATERIA}

    monkeypatch.setattr(comision_service, "materias_del_usuario", _materias)


async def _guardar(db: AsyncSession, *plantillas: TareaPracticaTemplate) -> None:
    db.add_all(plantillas)
    await db.flush()


async def _listar(db: AsyncSession, user: User, estado: Any = None) -> set[UUID]:
    filas = await rutas.list_templates(
        materia_id=None, periodo_id=None, estado=estado, user=user, db=db
    )
    return {f.id for f in filas}


SUPERVISION = [frozenset({"superadmin"}), frozenset({"docente_admin"})]

LECTURAS_POR_ID = {
    "detalle": rutas.get_template,
    "prompt": rutas.export_template_prompt,
    "versiones": rutas.list_template_versions,
}


# ── Lista ──────────────────────────────────────────────────────────────


async def test_la_lista_no_trae_borradores_ajenos(db: AsyncSession) -> None:
    borrador = _plantilla("draft", codigo="A")
    publicada = _plantilla("published", codigo="B")
    archivada = _plantilla("archived", codigo="C")
    await _guardar(db, borrador, publicada, archivada)

    assert await _listar(db, _user()) == {publicada.id, archivada.id}
    assert await _listar(db, _user(), estado="draft") == set()


async def test_el_autor_ve_su_borrador_en_la_lista(db: AsyncSession) -> None:
    propio, ajeno = _plantilla("draft", codigo="A"), _plantilla("draft", codigo="B", autor=uuid4())
    await _guardar(db, propio, ajeno)

    assert await _listar(db, _user(AUTOR)) == {propio.id}


@pytest.mark.parametrize("roles", SUPERVISION, ids=["superadmin", "docente_admin"])
async def test_la_supervision_ve_todos_los_borradores(
    db: AsyncSession, roles: frozenset[str]
) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    assert await _listar(db, _user(roles=roles)) == {borrador.id}
    assert (await rutas.get_template(borrador.id, user=_user(roles=roles), db=db)).id == borrador.id


@pytest.mark.parametrize(
    "user",
    [_user(), _user(AUTOR), *(_user(roles=r) for r in SUPERVISION)],
    ids=["ajeno", "autor", "superadmin", "docente_admin"],
)
async def test_la_lista_y_el_detalle_usan_el_mismo_criterio(db: AsyncSession, user: User) -> None:
    plantillas = [_plantilla(e, codigo=e) for e in ("draft", "published", "archived")]
    await _guardar(db, *plantillas)

    legibles = set()
    for p in plantillas:
        try:
            legibles.add((await rutas.get_template(p.id, user=user, db=db)).id)
        except HTTPException as exc:
            assert exc.status_code == 404

    assert await _listar(db, user) == legibles


# ── Por id ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("lectura", LECTURAS_POR_ID.values(), ids=LECTURAS_POR_ID.keys())
async def test_un_borrador_ajeno_da_el_mismo_404_que_un_id_inexistente(
    db: AsyncSession, lectura: Any
) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    with pytest.raises(HTTPException) as ajeno:
        await lectura(borrador.id, user=_user(), db=db)
    with pytest.raises(HTTPException) as inexistente:
        await lectura(uuid4(), user=_user(), db=db)

    assert ajeno.value.status_code == 404
    assert ajeno.value.detail == inexistente.value.detail


async def test_las_instancias_de_un_borrador_ajeno_dan_404(
    db: AsyncSession, sin_auditoria: None
) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    with pytest.raises(HTTPException) as exc:
        await rutas.list_template_instances(borrador.id, user=_user(), db=db)

    assert exc.value.status_code == 404


@pytest.mark.parametrize("lectura", LECTURAS_POR_ID.values(), ids=LECTURAS_POR_ID.keys())
async def test_el_autor_lee_su_borrador(db: AsyncSession, lectura: Any) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    assert await lectura(borrador.id, user=_user(AUTOR), db=db)


@pytest.mark.parametrize("estado", ["published", "archived"])
@pytest.mark.parametrize("lectura", LECTURAS_POR_ID.values(), ids=LECTURAS_POR_ID.keys())
async def test_publicadas_y_archivadas_las_lee_cualquier_staff_de_la_materia(
    db: AsyncSession, lectura: Any, estado: str
) -> None:
    plantilla = _plantilla(estado)
    await _guardar(db, plantilla)

    assert await lectura(plantilla.id, user=_user(), db=db)


@pytest.mark.parametrize("lectura", LECTURAS_POR_ID.values(), ids=LECTURAS_POR_ID.keys())
async def test_una_publicada_no_la_lee_quien_no_es_staff_de_la_materia(
    db: AsyncSession, lectura: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HU-121: lo que reemplaza a la regla vieja de «las lee cualquiera»."""
    plantilla = _plantilla("published")
    await _guardar(db, plantilla)

    async def _otra_materia(_session: Any, _user_id: UUID) -> set[UUID]:
        return {uuid4()}

    monkeypatch.setattr(comision_service, "materias_del_usuario", _otra_materia)

    with pytest.raises(HTTPException) as exc:
        await lectura(plantilla.id, user=_user(), db=db)

    assert exc.value.status_code == 403


# ── Versiones ──────────────────────────────────────────────────────────


async def test_las_versiones_omiten_el_borrador_ajeno_y_la_vigente_es_una_visible(
    db: AsyncSession,
) -> None:
    v1 = _plantilla("published")
    v2 = _plantilla("draft", version=2, parent=v1.id)
    await _guardar(db, v1, v2)

    ajeno = await rutas.list_template_versions(v1.id, user=_user(), db=db)
    autor = await rutas.list_template_versions(v1.id, user=_user(AUTOR), db=db)

    assert [(v.id, v.is_current) for v in ajeno] == [(v1.id, True)]
    assert [(v.id, v.is_current) for v in autor] == [(v1.id, False), (v2.id, True)]


# ── Escrituras ─────────────────────────────────────────────────────────

_PATCH = TareaPracticaTemplateUpdate(titulo="Otro titulo")

ESCRITURAS = {
    "editar": lambda t, u, db: rutas.update_template(t, _PATCH, user=u, db=db),
    "publicar": lambda t, u, db: rutas.publish_template(t, user=u, db=db),
    "archivar": lambda t, u, db: rutas.archive_template(t, user=u, db=db),
    "versionar": lambda t, u, db: rutas.new_version_template(
        t, rutas.NewVersionRequest(patch=_PATCH), user=u, db=db
    ),
    "borrar": lambda t, u, db: rutas.delete_template(t, user=u, db=db),
}


@pytest.fixture
def sin_auditoria(monkeypatch: pytest.MonkeyPatch) -> None:
    """La tabla de auditoria y la de TPs no existen en esta base."""
    from academic_service.repositories import TareaPracticaTemplateRepository
    from academic_service.services.tarea_practica_template_service import (
        TareaPracticaTemplateService,
    )

    monkeypatch.setattr(TareaPracticaTemplateService, "_add_audit", lambda *_a, **_k: None)
    monkeypatch.setattr(
        TareaPracticaTemplateRepository, "list_instances", AsyncMock(return_value=[])
    )


@pytest.mark.parametrize("escritura", ESCRITURAS.values(), ids=ESCRITURAS.keys())
async def test_un_colega_de_la_materia_no_toca_un_borrador_ajeno(
    db: AsyncSession, sin_auditoria: None, escritura: Any
) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    with pytest.raises(HTTPException) as exc:
        await escritura(borrador.id, _user(), db)

    assert exc.value.status_code == 404
    assert (borrador.estado, borrador.titulo, borrador.deleted_at) == ("draft", "TP1 v1", None)


@pytest.mark.parametrize("escritura", ESCRITURAS.values(), ids=ESCRITURAS.keys())
@pytest.mark.parametrize(
    "user",
    [_user(AUTOR), _user(roles=frozenset({"docente_admin"}))],
    ids=["autor", "docente_admin"],
)
async def test_el_autor_y_la_supervision_trabajan_el_borrador(
    db: AsyncSession, sin_auditoria: None, escritura: Any, user: User
) -> None:
    borrador = _plantilla("draft")
    await _guardar(db, borrador)

    await escritura(borrador.id, user, db)


async def test_un_colega_sigue_versionando_una_publicada(
    db: AsyncSession, sin_auditoria: None
) -> None:
    publicada = _plantilla("published")
    await _guardar(db, publicada)
    colega = _user()

    nueva = await rutas.new_version_template(
        publicada.id, rutas.NewVersionRequest(patch=_PATCH), user=colega, db=db
    )

    assert nueva.estado == "draft"
    assert await _listar(db, colega) == {publicada.id, nueva.id}


# ── Generacion de TPs con IA ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("estado", "user_id", "llega"),
    [("draft", None, False), ("draft", AUTOR, True), ("published", None, True)],
    ids=["borrador-ajeno", "borrador-propio", "publicada"],
)
async def test_la_consigna_de_un_borrador_ajeno_no_entra_al_prompt(
    db: AsyncSession, estado: str, user_id: UUID | None, llega: bool
) -> None:
    plantilla = _plantilla(estado)
    await _guardar(db, plantilla)

    class _Db:
        """La materia es un doble; la plantilla se busca de verdad."""

        async def execute(self, stmt: Any) -> Any:
            if stmt.column_descriptions[0]["entity"] is Materia:
                return MagicMock(scalar_one_or_none=MagicMock(return_value=MagicMock()))
            return await db.execute(stmt)

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID) -> Any:
        yield _Db()

    governance = MagicMock(get_prompt=AsyncMock(return_value=MagicMock(content="PROMPT")))
    # El modelo falla: alcanza con ver los mensajes que iba a recibir.
    gateway = MagicMock(complete=AsyncMock(side_effect=httpx.ConnectError("refused")))
    with (
        patch("academic_service.db.tenant_session", _tenant_session),
        patch("academic_service.services.ai_clients.GovernanceClient", return_value=governance),
        patch("academic_service.services.ai_clients.AIGatewayClient", return_value=gateway),
        patch(
            "academic_service.routes.tareas_practicas._retrieve_rag_context",
            AsyncMock(return_value=("", 0, None)),
        ),
        pytest.raises(HTTPException),
    ):
        await generate_tarea_practica(
            req=TPGenerateRequest(
                materia_id=MATERIA,
                descripcion_nl="Crear un TP de listas en Python para principiantes.",
                template_id=plantilla.id,
            ),
            user=_user(user_id),
        )

    assert gateway.complete.await_count >= 1
    assert (plantilla.consigna in str(gateway.complete.await_args)) is llega
