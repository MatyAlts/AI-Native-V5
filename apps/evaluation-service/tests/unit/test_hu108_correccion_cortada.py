"""Aceptacion HU-108 · La correccion con IA usa su cupo, y una cortada se puede repetir.

Piloto 08/12/2026, dos problemas de la correccion con IA:

1. Corria las pruebas con la identidad del docente y gastaba el cupo de un
   alumno (30 cada 10 min). El execution-service ahora le da un cupo propio al
   rol interno `correccion_ia` (ver `test_hu108_cupo_correccion.py` alla); este
   lado tiene que pedirlo.
2. Un caso cortado (el arranque en frio del contenedor se comio el tiempo, o
   el sandbox se cayo a mitad) quedaba en una correccion `done` con nota, y
   «volver a corregir» la devolvia igual: `reabrir_para_reintento` solo
   reabria las `error`. El reintento automatico del executor (HU-079) cubre un
   arranque en frio por corrida; si igual se corta, el docente necesita poder
   repetirla.

C04  El pedido al sandbox lleva el rol `correccion_ia` ademas de los del
     docente, y la identidad sigue siendo la del docente.
C05  Volver a pedir una correccion `done` que tiene algun caso en `error`
     (cortado o caido) la reabre: vuelve a `pending`, sin nota, y se registra
     el trabajo de nuevo.
N03  Una correccion `done` sin casos en `error` (todo paso, o fallo por
     salida distinta) NO se reabre: se devuelve la que hay y no se paga otra.
N04  Una correccion en vuelo (`running`) no se reabre.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from evaluation_service.models.correcciones_ia import CorreccionIA
from evaluation_service.models.entregas import Entrega, EntregaArtefacto
from evaluation_service.services.correccion_ia import RubricaElegida
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.dml import Update
from starlette.background import BackgroundTasks

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
MOTIVO_TIEMPO = "La ejecucion supero el tiempo limite y fue interrumpida (posible bucle infinito)."


def _caso(estado: str, *, publico: bool = True) -> dict[str, Any]:
    c: dict[str, Any] = {
        "id": f"c-{uuid4().hex[:6]}",
        "nombre": "caso",
        "paso": estado == "pass",
        "estado": estado,
        "salida_obtenida": "" if estado == "error" else "5",
        "es_publico": publico,
    }
    if estado == "error" and publico:
        c["error"] = MOTIVO_TIEMPO
    return c


def _snapshot(*estados: str) -> dict[str, Any]:
    casos = [_caso(e) for e in estados]
    passed = sum(1 for e in estados if e == "pass")
    return {
        "compila": True,
        "total": len(casos),
        "passed": passed,
        "failed": len(casos) - passed,
        "casos": casos,
        "error_compilacion": None,
        "ejecutado": True,
    }


def _entrega() -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=uuid4(),
        student_pseudonym=uuid4(),
        comision_id=COMISION,
        estado="submitted",
        ejercicio_estados=[],
    )
    e.legacy = False
    return e


def _existente(entrega: Entrega, *, estado: str, snapshot: dict[str, Any]) -> CorreccionIA:
    c = CorreccionIA(
        id=uuid4(),
        tenant_id=TENANT,
        entrega_id=entrega.id,
        tp_ejercicio_id=uuid4(),
        orden=1,
        disparado_por=uuid4(),
        rubrica_id="nativa:abc",
        estado=estado,
        nota_100=Decimal("40.00") if estado == "done" else None,
        desglose=[],
        tests_snapshot=snapshot,
        artefacto_sha256="sha-del-codigo",
    )
    c.created_at = datetime.now(UTC)
    return c


def _scalar(v: Any) -> MagicMock:
    return MagicMock(scalar_one_or_none=MagicMock(return_value=v))


class _Escenario:
    def __init__(self, client: Any, db: MagicMock, docente: Any) -> None:
        self.client = client
        self.db = db
        self.docente = docente
        self.trabajos: list[tuple[Any, ...]] = []
        self.updates: list[Update] = []
        self.ejecutar = MagicMock(return_value=None)

    def pedir(self, existente_de: Any = None):
        entrega = _entrega()
        art = EntregaArtefacto(
            tenant_id=TENANT,
            entrega_id=entrega.id,
            orden=1,
            codigo="Algoritmo a\nFinAlgoritmo",
            sha256="sha-del-codigo",
            ejercicio_id=uuid4(),
        )
        art.language = "pseint"
        existente = existente_de(entrega) if existente_de else None
        primeras = [
            _scalar(entrega),
            MagicMock(first=MagicMock(return_value=(1,))),
            _scalar(art),
            _scalar(existente),
        ]

        async def _execute(stmt: Any, *a: Any, **k: Any) -> Any:
            if primeras:
                return primeras.pop(0)
            if isinstance(stmt, Update):
                self.updates.append(stmt)
            return MagicMock(rowcount=1)

        self.db.execute = AsyncMock(side_effect=_execute)

        def _anotar(_self: Any, *a: Any, **k: Any) -> None:
            self.trabajos.append(a)

        with (
            patch("evaluation_service.routes.correccion_ia.settings") as st,
            patch(
                "evaluation_service.routes.correccion_ia.resolver_rubrica_del_motor",
                AsyncMock(
                    return_value=RubricaElegida(
                        rubrica_id="nativa:abc", external_ref="", estado="local", simulada=False
                    )
                ),
            ),
            patch(
                "evaluation_service.routes.correccion_ia.assert_cuota_disponible",
                AsyncMock(return_value=99),
            ),
            patch("evaluation_service.routes.correccion_ia.ejecutar_correccion", self.ejecutar),
            patch.object(BackgroundTasks, "add_task", autospec=True, side_effect=_anotar),
        ):
            st.correccion_motor = "nativa"
            st.activeia_enabled = False
            r = self.client.post(
                f"/api/v1/entregas/{entrega.id}/correccion-ia",
                json={"ejercicio_orden": 1, "confirmado": True},
            )
            # El trabajo registrado es `(con_semaforo_y_presupuesto, lambda)`:
            # se corre la lambda para ver con que la armo la ruta.
            for t in self.trabajos:
                for f in t[1:]:
                    if callable(f):
                        f()
        return r, existente


@pytest.fixture
def escenario():
    from evaluation_service.auth import get_db as _get_db
    from evaluation_service.auth.dependencies import User, get_current_user
    from evaluation_service.main import app
    from fastapi.testclient import TestClient

    docente = User(
        id=uuid4(),
        tenant_id=TENANT,
        email="d@utn.edu.ar",
        roles=frozenset({"estudiante", "docente"}),
        realm="utn",
    )
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()

    async def _refresh(c: Any, *a: Any, **k: Any) -> None:
        c.id = c.id or uuid4()
        c.created_at = c.created_at or datetime.now(UTC)
        c.desglose = c.desglose if c.desglose is not None else []
        c.tests_snapshot = c.tests_snapshot if c.tests_snapshot is not None else {}

    db.refresh = AsyncMock(side_effect=_refresh)
    app.dependency_overrides[get_current_user] = lambda: docente
    app.dependency_overrides[_get_db] = lambda: db
    with TestClient(app) as c:
        yield _Escenario(c, db, docente)
    app.dependency_overrides.clear()


def _valores_del_update(stmt: Update) -> dict[str, Any]:
    compilado = stmt.compile(dialect=postgresql.dialect())
    return {c.key: v.value for c, v in stmt._values.items()} | {
        k: v for k, v in compilado.params.items() if k in ("estado", "nota_100")
    }


def test_C04_el_sandbox_se_pide_con_el_rol_de_la_correccion(escenario: _Escenario) -> None:
    r, _ = escenario.pedir()
    assert r.status_code == 202, r.text
    assert escenario.ejecutar.called, "la ruta no armo el trabajo de correccion"
    headers = escenario.ejecutar.call_args.kwargs["headers_sandbox"]
    roles = set(headers["X-User-Roles"].split(","))
    assert "correccion_ia" in roles, headers
    assert {"estudiante", "docente"} <= roles
    assert headers["X-User-Id"] == str(escenario.docente.id)


def test_C05_una_correccion_con_un_caso_cortado_se_puede_repetir(
    escenario: _Escenario,
) -> None:
    r, _ = escenario.pedir(
        lambda e: _existente(e, estado="done", snapshot=_snapshot("error", "pass", "pass"))
    )
    assert r.status_code == 202, r.text
    assert escenario.trabajos, "no se volvio a registrar el trabajo: se devolvio la cortada"
    assert escenario.updates, "no se reabrio la fila"
    valores = _valores_del_update(escenario.updates[-1])
    assert valores.get("estado") == "pending", valores
    assert "nota_100" in valores and valores["nota_100"] is None, valores


@pytest.mark.parametrize(
    "snapshot",
    [_snapshot("pass", "pass", "pass"), _snapshot("fail", "pass", "pass")],
    ids=["todo-paso", "fallo-por-salida"],
)
def test_N03_una_correccion_sin_casos_cortados_no_se_repite(
    escenario: _Escenario, snapshot: dict[str, Any]
) -> None:
    r, existente = escenario.pedir(lambda e: _existente(e, estado="done", snapshot=snapshot))
    assert r.status_code == 202, r.text
    assert escenario.trabajos == []
    assert escenario.updates == []
    assert r.json()["id"] == str(existente.id)
    assert r.json()["estado"] == "done"


def test_N04_una_correccion_en_vuelo_no_se_reabre(escenario: _Escenario) -> None:
    r, _ = escenario.pedir(
        lambda e: _existente(e, estado="running", snapshot=_snapshot("error", "pass"))
    )
    assert r.status_code == 202, r.text
    assert escenario.trabajos == []
    assert escenario.updates == []
