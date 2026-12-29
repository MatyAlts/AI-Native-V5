"""ADR-066 (ANV5-INTEG-001): el conteo de pruebas declarado y el verificado.

Qué fija este archivo:

- El PATCH de cierre guarda el conteo del navegador como DECLARADO y deja la
  verificación del servidor en `sin_verificar` (todavía no tiene el código).
- El cliente no puede escribir `verificacion_servidor`.
- El submit anota qué va a verificar, commitea y recién después dispara la
  corrida, con la identidad del alumno dueño de la entrega.
- El resultado del servidor queda aparte y gana en la lectura.
- Una falla de infraestructura, el cupo agotado o un lenguaje sin runtime
  dejan `sin_verificar` y no cuentan pruebas falladas.
- La entrega responde igual con el execution-service caído.

Sesión mockeada, sin DB (mismo estilo que `test_pedir_correccion_submit.py`).
"""

from __future__ import annotations

import hashlib
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from evaluation_service.auth.dependencies import User
from evaluation_service.models.entregas import Entrega, EntregaArtefacto
from evaluation_service.routes import entregas as ruta
from evaluation_service.schemas.entrega import (
    ArtefactoItem,
    EntregaOut,
    EntregaSubmitBody,
    MarkEjercicioBody,
)
from evaluation_service.services import verificacion_servidor as vs
from evaluation_service.services.correccion_pre_ejecucion import (
    PreEjecucionError,
    ResultadoTests,
)
from evaluation_service.services.origen_pruebas import con_origen, sin_verificar, verificado
from fastapi import HTTPException
from starlette.background import BackgroundTasks

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
EJ = UUID("11111111-1111-1111-1111-111111111111")
EPISODIO = uuid4()
CODIGO = "print(1)"


def _sha(codigo: str) -> str:
    return hashlib.sha256(codigo.encode()).hexdigest()


def _entrega(estado: str, estados: list[dict[str, Any]]) -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=uuid4(),
        student_pseudonym=uuid4(),
        comision_id=COMISION,
        estado=estado,
        ejercicio_estados=estados,
    )
    e.artefactos = []
    e.legacy = False
    e.artefacto_sha256 = None
    e.deleted_at = None
    e.submitted_at = None
    e.created_at = datetime(2026, 12, 1, tzinfo=UTC)
    return e


def _estado(**extra: Any) -> dict[str, Any]:
    return {
        "ejercicio_id": str(EJ),
        "orden": 1,
        "episode_id": str(EPISODIO),
        "completado": True,
        "completed_at": "2026-12-20T14:00:00+00:00",
        **extra,
    }


def _alumno(entrega: Entrega) -> User:
    return User(
        id=entrega.student_pseudonym,
        tenant_id=TENANT,
        email="a@utn.edu.ar",
        roles=frozenset({"estudiante"}),
        realm="utn",
    )


def _db_patch(entrega: Entrega) -> MagicMock:
    """Las consultas del PATCH: la entrega, la TP viva y el resto vacío."""
    llamadas = {"n": 0}

    async def _execute(*_a: Any, **_k: Any) -> MagicMock:
        llamadas["n"] += 1
        if llamadas["n"] == 1:
            return MagicMock(scalar_one_or_none=MagicMock(return_value=entrega))
        if llamadas["n"] == 2:
            return MagicMock(first=MagicMock(return_value=(str(COMISION),)))
        return MagicMock(first=MagicMock(return_value=None), all=MagicMock(return_value=[]))

    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock(side_effect=_execute)
    return db


def _db_submit(entrega: Entrega, orden: list[str] | None = None) -> MagicMock:
    """Las consultas del submit de una entrega `returned`."""
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.commit = AsyncMock(side_effect=lambda: orden.append("commit") if orden is not None else None)
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=entrega)),
            MagicMock(first=MagicMock(return_value=(str(COMISION),))),
            MagicMock(all=MagicMock(return_value=[(1, str(EJ))])),
        ]
    )
    return db


def _body_submit(codigo: str = CODIGO) -> EntregaSubmitBody:
    return EntregaSubmitBody(artefactos=[ArtefactoItem(orden=1, ejercicio_id=EJ, codigo=codigo)])


# ── El PATCH de cierre ───────────────────────────────────────────────────


async def test_el_patch_guarda_el_conteo_como_declarado_y_deja_sin_verificar() -> None:
    entrega = _entrega("draft", [_estado(completado=False, completed_at=None)])
    body = MarkEjercicioBody(
        completado=True, ejercicio_id=EJ, episode_id=EPISODIO, pruebas_pasadas=3, pruebas_total=3
    )
    out = await ruta.mark_ejercicio_completado(
        entrega.id, 1, body, _alumno(entrega), _db_patch(entrega)
    )

    guardado = (entrega.ejercicio_estados or [{}])[0]
    assert guardado["pruebas_pasadas"] == 3
    assert guardado["verificacion_servidor"]["estado"] == "sin_verificar"
    assert guardado["verificacion_servidor"]["motivo"] == "codigo_no_entregado"
    assert guardado["verificacion_servidor"]["pasadas"] is None
    # Lo calculado al leer no se guarda.
    assert "pruebas_origen" not in guardado

    leido = out.ejercicio_estados[0]
    assert leido["pruebas_origen"] == "declarado_por_cliente"
    assert leido["pruebas_vigentes"] == {
        "pasadas": 3,
        "total": 3,
        "origen": "declarado_por_cliente",
    }


async def test_el_cliente_no_puede_escribir_la_verificacion_del_servidor() -> None:
    entrega = _entrega("draft", [_estado(completado=False, completed_at=None)])
    body = MarkEjercicioBody.model_validate(
        {
            "completado": True,
            "ejercicio_id": str(EJ),
            "episode_id": str(EPISODIO),
            "pruebas_pasadas": 5,
            "pruebas_total": 5,
            "verificacion_servidor": {"estado": "ok", "pasadas": 5, "total": 5},
        }
    )
    out = await ruta.mark_ejercicio_completado(
        entrega.id, 1, body, _alumno(entrega), _db_patch(entrega)
    )

    assert (entrega.ejercicio_estados or [{}])[0]["verificacion_servidor"]["estado"] == (
        "sin_verificar"
    )
    assert out.ejercicio_estados[0]["pruebas_vigentes"]["origen"] == "declarado_por_cliente"


async def test_volver_a_cerrar_descarta_la_verificacion_del_intento_anterior() -> None:
    previa = verificado(pasadas=1, total=4, compila=True, sha256=_sha("viejo"))
    entrega = _entrega("returned", [_estado(verificacion_servidor=previa)])
    body = MarkEjercicioBody(
        completado=True, ejercicio_id=EJ, episode_id=uuid4(), pruebas_pasadas=4, pruebas_total=4
    )
    await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db_patch(entrega))

    ver = (entrega.ejercicio_estados or [{}])[0]["verificacion_servidor"]
    assert ver["estado"] == "sin_verificar"
    assert ver["sha256"] is None


# ── El submit dispara la verificación ────────────────────────────────────


async def test_el_submit_anota_lo_pendiente_y_commitea_antes_de_disparar() -> None:
    entrega = _entrega("returned", [_estado(pruebas_pasadas=2, pruebas_total=2)])
    orden: list[str] = []
    db = _db_submit(entrega, orden)
    background = BackgroundTasks()
    with patch.object(
        BackgroundTasks,
        "add_task",
        autospec=True,
        side_effect=lambda _self, *a, **k: orden.append("add_task"),
    ) as add_task:
        await ruta.submit_entrega(entrega.id, _body_submit(), _alumno(entrega), db, background)

    assert orden == ["commit", "add_task"]
    guardado = (entrega.ejercicio_estados or [{}])[0]
    assert guardado["verificacion_servidor"]["motivo"] == "pendiente"
    assert guardado["verificacion_servidor"]["sha256"] == _sha(CODIGO)
    # El declarado no se pisa.
    assert guardado["pruebas_pasadas"] == 2

    _self, funcion = add_task.call_args.args
    assert funcion is vs.verificar_entrega
    assert add_task.call_args.kwargs["entrega_id"] == entrega.id
    assert add_task.call_args.kwargs["tenant_id"] == TENANT


async def test_la_verificacion_corre_con_la_identidad_del_alumno_dueno() -> None:
    """La corrida es del alumno y de su tenant, sin los roles de quien entrega.

    Desde HU-122 solo entrega el dueño (un docente ajeno recibe 403/404), así
    que el caso que queda es una cuenta con `docente` que entrega SU entrega
    («Ver como alumno»; con Clerk toda cuenta trae `docente`): la corrida no
    hereda esos roles, va solo con `estudiante` y `correccion_ia`.
    """
    entrega = _entrega("returned", [_estado()])
    dueno_con_docente = User(
        id=entrega.student_pseudonym,
        tenant_id=TENANT,
        email="d@utn.edu.ar",
        roles=frozenset({"docente", "estudiante"}),
        realm="utn",
    )
    background = BackgroundTasks()
    with patch.object(BackgroundTasks, "add_task", autospec=True) as add_task:
        await ruta.submit_entrega(
            entrega.id, _body_submit(), dueno_con_docente, _db_submit(entrega), background
        )

    headers = add_task.call_args.kwargs["headers"]
    assert headers["X-User-Id"] == str(entrega.student_pseudonym)
    assert headers["X-Tenant-Id"] == str(TENANT)
    assert set(headers["X-User-Roles"].split(",")) == {"estudiante", "correccion_ia"}


async def test_hu122_el_staff_que_entrega_por_el_alumno_no_dispara_la_verificacion() -> None:
    """Un docente de la comisión que intenta entregar por el alumno recibe 403.

    Y el rechazo llega antes de tocar nada: ni estado ni verificación en
    segundo plano (HU-122, ANV5-AUTHZ-012).
    """
    entrega = _entrega("returned", [_estado()])
    staff = User(
        id=uuid4(),
        tenant_id=TENANT,
        email="d@utn.edu.ar",
        roles=frozenset({"docente"}),
        realm="utn",
    )
    db = _db_submit(entrega)
    # El staff pasa el chequeo de comisión: la consulta de membresía da una
    # fila. El resto alcanza para que, sin el control, el submit se complete.
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=entrega)),
            MagicMock(first=MagicMock(return_value=(str(COMISION),))),
            MagicMock(first=MagicMock(return_value=(1,))),
            MagicMock(all=MagicMock(return_value=[(1, str(EJ))])),
        ]
    )
    background = BackgroundTasks()
    status_code = None
    with patch.object(BackgroundTasks, "add_task", autospec=True) as add_task:
        try:
            await ruta.submit_entrega(entrega.id, _body_submit(), staff, db, background)
        except HTTPException as rechazo:
            status_code = rechazo.status_code

    assert status_code == 403
    add_task.assert_not_called()
    assert entrega.estado == "returned"
    db.flush.assert_not_called()


async def test_el_mismo_codigo_ya_verificado_no_se_vuelve_a_correr() -> None:
    previa = verificado(pasadas=2, total=3, compila=True, sha256=_sha(CODIGO))
    entrega = _entrega("returned", [_estado(verificacion_servidor=previa)])
    background = BackgroundTasks()
    with patch.object(BackgroundTasks, "add_task", autospec=True) as add_task:
        await ruta.submit_entrega(
            entrega.id, _body_submit(), _alumno(entrega), _db_submit(entrega), background
        )

    add_task.assert_not_called()
    assert (entrega.ejercicio_estados or [{}])[0]["verificacion_servidor"] == previa


async def test_con_el_flag_apagado_el_submit_no_dispara_nada() -> None:
    entrega = _entrega("returned", [_estado()])
    background = BackgroundTasks()
    with (
        patch.object(ruta.settings, "verificacion_servidor_enabled", False),
        patch.object(BackgroundTasks, "add_task", autospec=True) as add_task,
    ):
        await ruta.submit_entrega(
            entrega.id, _body_submit(), _alumno(entrega), _db_submit(entrega), background
        )

    add_task.assert_not_called()
    assert "verificacion_servidor" not in (entrega.ejercicio_estados or [{}])[0]


# ── La lectura: el servidor gana, y lo no verificado no cuenta fallas ────


def test_el_resultado_del_servidor_gana_en_la_lectura_y_el_declarado_se_conserva() -> None:
    est = _estado(
        pruebas_pasadas=5,
        pruebas_total=5,
        verificacion_servidor=verificado(pasadas=1, total=8, compila=True, sha256="s"),
    )
    leido = con_origen([est])[0]

    assert leido["pruebas_vigentes"] == {
        "pasadas": 1,
        "total": 8,
        "origen": "verificado_por_servidor",
    }
    assert leido["pruebas_pasadas"] == 5
    assert leido["pruebas_origen"] == "declarado_por_cliente"
    # No muta lo guardado.
    assert "pruebas_vigentes" not in est


def test_sin_verificar_no_gana_ni_cuenta_fallas() -> None:
    est = _estado(
        pruebas_pasadas=3,
        pruebas_total=3,
        verificacion_servidor=sin_verificar("falla_de_infraestructura", sha256="s"),
    )
    leido = con_origen([est])[0]

    assert leido["pruebas_vigentes"] == {
        "pasadas": 3,
        "total": 3,
        "origen": "declarado_por_cliente",
    }
    assert leido["verificacion_servidor"]["pasadas"] is None
    assert leido["verificacion_servidor"]["total"] is None


def test_un_estado_viejo_sin_conteo_ni_verificacion_sale_sin_origen() -> None:
    leido = con_origen([{"orden": 1, "completado": True}])[0]
    assert leido["pruebas_origen"] is None
    assert leido["pruebas_vigentes"] == {"pasadas": None, "total": None, "origen": None}


def test_entrega_out_expone_el_origen() -> None:
    entrega = _entrega("submitted", [_estado(pruebas_pasadas=1, pruebas_total=2)])
    out = EntregaOut.model_validate(entrega)
    assert out.ejercicio_estados[0]["pruebas_vigentes"]["origen"] == "declarado_por_cliente"
    assert "pruebas_vigentes" not in (entrega.ejercicio_estados or [{}])[0]


# ── Traducción del resultado del sandbox ─────────────────────────────────


@pytest.mark.parametrize(
    ("error", "motivo"),
    [
        (PreEjecucionError("x", error_code="SANDBOX_UNREACHABLE"), "falla_de_infraestructura"),
        (PreEjecucionError("x", error_code="SANDBOX_TIMEOUT"), "falla_de_infraestructura"),
        (PreEjecucionError("x", error_code="SANDBOX_ERROR"), "falla_de_infraestructura"),
        (PreEjecucionError("x", error_code="SANDBOX_QUOTA"), "cupo_agotado"),
        (PreEjecucionError("x", error_code="SANDBOX_DISABLED"), "ejecucion_no_disponible"),
        (RuntimeError("otra cosa"), "falla_de_infraestructura"),
    ],
)
def test_un_error_del_sandbox_es_sin_verificar_y_nunca_fallas(
    error: Exception, motivo: str
) -> None:
    ver = vs.verificacion_desde_error(error, "s")
    assert ver["estado"] == "sin_verificar"
    assert ver["motivo"] == motivo
    assert ver["pasadas"] is None
    assert ver["total"] is None


def test_un_lenguaje_sin_runtime_es_sin_verificar() -> None:
    ver = vs.verificacion_desde_resultado(ResultadoTests(compila=True, ejecutado=False), "s")
    assert ver["estado"] == "sin_verificar"
    assert ver["motivo"] == "casos_no_ejecutados"
    assert ver["total"] is None


def test_un_ejercicio_sin_casos_es_sin_verificar() -> None:
    ver = vs.verificacion_desde_resultado(ResultadoTests(compila=True, total=0), "s")
    assert ver["estado"] == "sin_verificar"
    assert ver["motivo"] == "sin_casos"


def test_una_corrida_real_guarda_el_conteo_del_servidor() -> None:
    ver = vs.verificacion_desde_resultado(
        ResultadoTests(compila=True, total=6, passed=4, failed=2), "s"
    )
    assert (ver["estado"], ver["pasadas"], ver["total"], ver["sha256"]) == ("ok", 4, 6, "s")


def test_un_resultado_de_otro_codigo_se_descarta() -> None:
    estados = [_estado(verificacion_servidor=sin_verificar("pendiente", sha256="nuevo"))]
    viejo = verificado(pasadas=3, total=3, compila=True, sha256="viejo")
    nuevos, escritos = vs.aplicar_verificaciones(estados, {1: viejo})
    assert escritos == 0
    assert nuevos[0]["verificacion_servidor"]["motivo"] == "pendiente"


def test_un_artefacto_sin_ejercicio_no_se_corre() -> None:
    estados = [{"orden": 1, "completado": True}]
    art = EntregaArtefacto(
        id=uuid4(), tenant_id=TENANT, orden=1, codigo=CODIGO, language="python", sha256="s"
    )
    assert vs.marcar_pendientes(estados, [art]) == []
    assert estados[0]["verificacion_servidor"]["motivo"] == "sin_ejercicio"


# ── La tarea de fondo ────────────────────────────────────────────────────


def _con_artefacto(entrega: Entrega, codigo: str = CODIGO) -> Entrega:
    entrega.artefactos = [
        EntregaArtefacto(
            id=uuid4(),
            tenant_id=TENANT,
            orden=1,
            episode_id=EPISODIO,
            ejercicio_id=EJ,
            codigo=codigo,
            language="python",
            sha256=_sha(codigo),
        )
    ]
    return entrega


def _sesion_falsa(entrega: Entrega) -> Any:
    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID) -> Any:
        db = MagicMock()
        db.execute = AsyncMock(
            return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=entrega))
        )
        yield db

    return _tenant_session


def _pendiente(entrega: Entrega) -> Entrega:
    entrega.ejercicio_estados = [
        _estado(
            pruebas_pasadas=3,
            pruebas_total=3,
            verificacion_servidor=sin_verificar("pendiente", sha256=_sha(CODIGO)),
        )
    ]
    return _con_artefacto(entrega)


async def test_la_tarea_guarda_el_resultado_del_servidor_aparte_del_declarado() -> None:
    entrega = _pendiente(_entrega("submitted", []))
    correr = AsyncMock(return_value=ResultadoTests(compila=True, total=5, passed=2, failed=3))
    headers = vs.headers_del_alumno(
        tenant_id=TENANT, student_pseudonym=entrega.student_pseudonym, email="a@utn.edu.ar"
    )
    with (
        patch.object(vs, "tenant_session", _sesion_falsa(entrega)),
        patch.object(vs, "correr_tests", correr),
    ):
        await vs.verificar_entrega(tenant_id=TENANT, entrega_id=entrega.id, headers=headers)

    est = (entrega.ejercicio_estados or [{}])[0]
    assert est["verificacion_servidor"]["estado"] == "ok"
    assert (est["verificacion_servidor"]["pasadas"], est["verificacion_servidor"]["total"]) == (
        2,
        5,
    )
    assert (est["pruebas_pasadas"], est["pruebas_total"]) == (3, 3)
    # Se pidió con la identidad del alumno, sin episodio y con su comisión.
    assert correr.call_args.kwargs["headers"]["X-User-Id"] == str(entrega.student_pseudonym)
    assert correr.call_args.kwargs["comision_id"] == COMISION
    assert correr.call_args.kwargs["ejercicio_id"] == EJ


async def test_la_tarea_con_el_sandbox_caido_deja_sin_verificar_y_no_levanta() -> None:
    entrega = _pendiente(_entrega("submitted", []))
    correr = AsyncMock(side_effect=PreEjecucionError("caido", error_code="SANDBOX_UNREACHABLE"))
    with (
        patch.object(vs, "tenant_session", _sesion_falsa(entrega)),
        patch.object(vs, "correr_tests", correr),
    ):
        await vs.verificar_entrega(tenant_id=TENANT, entrega_id=entrega.id, headers={})

    ver = (entrega.ejercicio_estados or [{}])[0]["verificacion_servidor"]
    assert ver["estado"] == "sin_verificar"
    assert ver["motivo"] == "falla_de_infraestructura"
    assert ver["pasadas"] is None
    leido = con_origen(list(entrega.ejercicio_estados or []))[0]
    assert leido["pruebas_vigentes"]["origen"] == "declarado_por_cliente"


async def test_la_tarea_no_levanta_si_la_base_falla() -> None:
    @asynccontextmanager
    async def _rota(_tenant_id: UUID) -> Any:
        raise RuntimeError("sin base")
        yield  # pragma: no cover

    with patch.object(vs, "tenant_session", _rota):
        await vs.verificar_entrega(tenant_id=TENANT, entrega_id=uuid4(), headers={})


# ── Por HTTP, con el execution-service caído ─────────────────────────────


def test_la_entrega_responde_igual_con_el_execution_service_caido() -> None:
    """FastAPI inyecta `BackgroundTasks`, la entrega sale 200 y queda `sin_verificar`."""
    from evaluation_service.auth import get_db as _get_db
    from evaluation_service.auth.dependencies import get_current_user
    from evaluation_service.main import app
    from fastapi.testclient import TestClient

    entrega = _entrega("returned", [_estado(pruebas_pasadas=3, pruebas_total=3)])
    db = _db_submit(entrega)

    def _despues_del_submit(_tenant_id: UUID) -> Any:
        return _sesion_falsa(entrega)(_tenant_id)

    app.dependency_overrides[get_current_user] = lambda: _alumno(entrega)
    app.dependency_overrides[_get_db] = lambda: db
    try:
        with (
            # Un puerto donde no escucha nadie: conexión rechazada de verdad.
            patch.object(vs.settings, "execution_service_url", "http://127.0.0.1:9"),
            patch.object(vs, "tenant_session", _despues_del_submit),
            TestClient(app) as client,
        ):
            r = client.post(
                f"/api/v1/entregas/{entrega.id}/submit",
                json={"artefactos": [{"orden": 1, "ejercicio_id": str(EJ), "codigo": CODIGO}]},
            )
    finally:
        app.dependency_overrides.clear()

    assert r.status_code == 200, r.text
    assert r.json()["estado"] == "submitted"
    db.commit.assert_awaited()
    ver = (entrega.ejercicio_estados or [{}])[0]["verificacion_servidor"]
    assert ver["estado"] == "sin_verificar"
    assert ver["motivo"] == "falla_de_infraestructura"
    assert (entrega.ejercicio_estados or [{}])[0]["pruebas_pasadas"] == 3
