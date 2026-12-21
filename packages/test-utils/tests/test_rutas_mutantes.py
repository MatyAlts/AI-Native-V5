"""El motor del test de arquitectura tiene que poder FALLAR.

Un test de arquitectura que nunca se pone rojo no protege nada. Acá se arma
una app mínima y se comprueba, caso por caso, que el motor detecta cada cosa
que promete detectar, y que una declaración correcta pasa limpia.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from platform_test_utils.rutas_mutantes import (
    Control,
    Especial,
    Membresia,
    Pendiente,
    Propio,
    Reglas,
    SupervisionCasbin,
    SupervisionRol,
    errores_de_arquitectura,
    pendientes,
    roles_con_permiso,
    rutas_de_escritura,
)

AQUI = __name__


# ── Una app de juguete ────────────────────────────────────────────────


async def assert_miembro(user: Any, comision_id: str) -> None:
    """Hace de helper de membresía."""


def _assert_solo_rol(user: Any) -> None:
    """Tiene nombre de control, pero el servicio no lo reconoce como tal."""


def _es_admin(user: Any) -> bool:
    return True


def require_permission(recurso: str, accion: str) -> Any:
    async def checker() -> dict[str, str]:
        return {"id": "u"}

    return checker


async def solo_admin() -> dict[str, str]:
    _es_admin(None)
    return {"id": "admin"}


class Servicio:
    async def crear(self, user: Any, comision_id: str) -> None:
        await assert_miembro(user, comision_id)

    async def crear_sin_control(self, user: Any, comision_id: str) -> None:
        return None

    async def por_dentro(self, user: Any, comision_id: str) -> None:
        await self._interno(user, comision_id)

    async def _interno(self, user: Any, comision_id: str) -> None:
        await assert_miembro(user, comision_id)


router = APIRouter()


@router.get("/cosas")
async def listar() -> list[str]:
    return []


@router.post("/cosas")
async def crear_en_handler(comision_id: str) -> None:
    await assert_miembro(None, comision_id)


@router.put("/cosas/{cosa_id}")
async def crear_en_service(cosa_id: str) -> None:
    await Servicio().crear(None, cosa_id)


@router.patch("/cosas/{cosa_id}")
async def sin_control(cosa_id: str) -> None:
    _assert_solo_rol(None)
    await Servicio().crear_sin_control(None, cosa_id)


@router.delete("/cosas/{cosa_id}")
async def dos_niveles(cosa_id: str) -> None:
    await Servicio().por_dentro(None, cosa_id)


@router.post("/mias")
async def lo_mio(user: Any = None) -> str:
    return str(user.id)


@router.post("/ajenas")
async def lo_ajeno(otro_id: str) -> str:
    return otro_id


@router.post("/admin")
async def de_admin(actor: dict[str, str] = Depends(solo_admin)) -> None:
    return None


@router.post("/casbin")
async def con_casbin(
    user: dict[str, str] = Depends(require_permission("comision", "update")),
) -> None:
    return None


app = FastAPI()
app.include_router(router)

BUENA: dict[str, Control] = {
    "POST /cosas": Membresia("assert_miembro"),
    "PUT /cosas/{cosa_id}": Membresia("assert_miembro", en=f"{AQUI}:Servicio.crear"),
    "PATCH /cosas/{cosa_id}": Pendiente("X-001", "todavía sin control"),
    "DELETE /cosas/{cosa_id}": Membresia(
        "assert_miembro", en=f"{AQUI}:Servicio._interno", via=(f"{AQUI}:Servicio.por_dentro",)
    ),
    "POST /mias": Propio("devuelve el id del que llama"),
    "POST /ajenas": Pendiente("X-001", "todavía sin control"),
    "POST /admin": SupervisionRol("_es_admin", en=f"{AQUI}:solo_admin"),
    "POST /casbin": SupervisionCasbin("comision", "update"),
}

POLICIES = (
    ("role:superadmin", "*", "comision:*", "update"),
    ("role:docente_admin", "*", "comision:*", "update"),
    ("role:docente", "*", "comision:*", "read"),
)

REGLAS = Reglas(
    helpers_de_membresia=frozenset({"assert_miembro"}),
    helpers_de_supervision=frozenset({"_es_admin"}),
    policies=POLICIES,
    hallazgos_abiertos=frozenset({"X-001"}),
)


def _con(**cambios: Control) -> dict[str, Control]:
    tabla = dict(BUENA)
    tabla.update({clave.replace("__", " "): control for clave, control in cambios.items()})
    return tabla


def _errores(tabla: dict[str, Control], reglas: Reglas = REGLAS) -> list[str]:
    return errores_de_arquitectura(app, tabla, reglas)


# ── Lo que tiene que pasar limpio ─────────────────────────────────────


def test_solo_cuenta_las_rutas_de_escritura() -> None:
    assert set(rutas_de_escritura(app)) == set(BUENA)


def test_una_declaracion_correcta_no_da_errores() -> None:
    assert _errores(BUENA) == []


def test_lista_las_pendientes_con_su_hallazgo() -> None:
    assert pendientes(BUENA) == {"PATCH /cosas/{cosa_id}": "X-001", "POST /ajenas": "X-001"}


# ── Lo que tiene que fallar ───────────────────────────────────────────


def test_una_ruta_de_escritura_sin_declarar_es_un_error() -> None:
    tabla = dict(BUENA)
    del tabla["POST /cosas"]

    errores = _errores(tabla)

    assert len(errores) == 1
    assert "POST /cosas" in errores[0]
    assert "sin declarar" in errores[0]


def test_una_declaracion_de_una_ruta_que_no_existe_es_un_error() -> None:
    tabla = dict(BUENA)
    tabla["POST /fantasma"] = Membresia("assert_miembro")

    assert any("ya no tiene esa ruta" in e for e in _errores(tabla))


def test_declarar_membresia_donde_no_se_llama_al_helper_es_un_error() -> None:
    tabla = dict(BUENA)
    tabla["PATCH /cosas/{cosa_id}"] = Membresia("assert_miembro")

    errores = _errores(tabla)

    assert len(errores) == 1
    assert "no llama al helper `assert_miembro`" in errores[0]


def test_el_helper_en_un_service_al_que_la_ruta_no_llega_es_un_error() -> None:
    """El service tiene el control, pero esta ruta llama a otro método."""
    tabla = dict(BUENA)
    tabla["PATCH /cosas/{cosa_id}"] = Membresia("assert_miembro", en=f"{AQUI}:Servicio.crear")

    errores = _errores(tabla)

    assert errores == ["PATCH /cosas/{cosa_id}: `sin_control` no llama a `crear`"]


def test_un_helper_fuera_de_la_lista_blanca_no_cuenta() -> None:
    """`_assert_solo_rol` se llama de verdad, pero no es un control."""
    tabla = dict(BUENA)
    tabla["PATCH /cosas/{cosa_id}"] = Membresia("_assert_solo_rol")

    errores = _errores(tabla)

    assert len(errores) == 1
    assert "no está en la lista de helpers de membresía" in errores[0]


def test_propio_sin_usar_user_id_es_un_error() -> None:
    tabla = dict(BUENA)
    tabla["POST /ajenas"] = Propio("dice que es propio")

    assert _errores(tabla) == ["POST /ajenas: `lo_ajeno` no usa `user.id`"]


def test_casbin_que_le_da_el_permiso_a_docente_es_un_error() -> None:
    reglas = Reglas(
        helpers_de_membresia=REGLAS.helpers_de_membresia,
        helpers_de_supervision=REGLAS.helpers_de_supervision,
        policies=(*POLICIES, ("role:docente", "*", "comision:*", "update")),
        hallazgos_abiertos=REGLAS.hallazgos_abiertos,
    )

    errores = _errores(BUENA, reglas)

    assert len(errores) == 1
    assert "POST /casbin" in errores[0]
    assert "['docente']" in errores[0]


def test_casbin_declarado_sobre_un_permiso_que_el_handler_no_pide_es_un_error() -> None:
    tabla = dict(BUENA)
    tabla["POST /casbin"] = SupervisionCasbin("comision", "delete")

    assert any("no pide `require_permission('comision', 'delete')`" in e for e in _errores(tabla))


def test_supervision_declarada_sobre_una_dependencia_que_la_ruta_no_tiene() -> None:
    tabla = dict(BUENA)
    tabla["POST /cosas"] = SupervisionRol("_es_admin", en=f"{AQUI}:solo_admin")

    assert _errores(tabla) == ["POST /cosas: `crear_en_handler` no llama a `solo_admin`"]


def test_un_pendiente_tiene_que_nombrar_un_hallazgo_abierto() -> None:
    tabla = dict(BUENA)
    tabla["POST /ajenas"] = Pendiente("X-999", "inventado")

    assert any("`X-999` no es un hallazgo abierto" in e for e in _errores(tabla))


def test_especial_exige_que_exista_el_test_que_la_cubre() -> None:
    tabla = dict(BUENA)
    tabla["POST /ajenas"] = Especial("caso raro", cubierta_por="test_que_no_existe")

    assert any("no existe el test `test_que_no_existe`" in e for e in _errores(tabla))


def test_una_funcion_declarada_que_no_existe_es_un_error() -> None:
    tabla = dict(BUENA)
    tabla["POST /cosas"] = Membresia("assert_miembro", en=f"{AQUI}:Servicio.no_existe")

    assert any("no se pudo resolver" in e for e in _errores(tabla))


def test_roles_con_permiso_lee_el_seed() -> None:
    assert roles_con_permiso(POLICIES, "comision", "update") == {"superadmin", "docente_admin"}
    assert roles_con_permiso(POLICIES, "comision", "read") == {"docente"}
