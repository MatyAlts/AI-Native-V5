"""Test de arquitectura: toda ruta de escritura declara su control de acceso.

Con Clerk toda cuenta trae los roles `estudiante,docente`: un chequeo del rol
`docente` no separa a un alumno de un docente. Lo que separa es la membresía
(`usuarios_comision`, `inscripciones`, la membresía de un estudio), ser el
dueño del recurso, o un rol que solo tiene la supervisión.

Este módulo es el motor. Cada servicio tiene un test
(`apps/<servicio>/tests/unit/test_arquitectura_rutas_mutantes.py`) que declara,
para CADA ruta de escritura (POST, PUT, PATCH, DELETE) de su app, qué control
la protege, y le pide al motor que compare esa declaración con el código.

No se infiere nada por nombre: hay funciones `_assert_*` que solo miran el rol.
Un helper cuenta solo si el servicio lo puso en su lista blanca.

Qué comprueba el motor
----------------------
- Toda ruta de escritura de la app está declarada, y no hay declaraciones de
  rutas que ya no existen.
- `Membresia`, `Propio` con helper y `SupervisionRol`: la función donde se
  declara el control llama al helper, y hay un camino de llamadas desde la
  ruta hasta esa función (por el cuerpo del handler o por sus dependencias).
- `Propio` sin helper: la función declarada usa `user.id`.
- `SupervisionCasbin`: el handler pide ese permiso y el seed de policies no se
  lo da a ningún rol fuera de la supervisión.
- `Pendiente`: nombra un hallazgo abierto.

Qué NO comprueba
----------------
Es un análisis del texto del código, no una ejecución. Prueba que el helper se
llama en la función declarada; no que se llame antes de escribir, ni en todas
las ramas, ni que un flag de configuración no lo apague. El comportamiento lo
prueban los tests de cada ruta.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import textwrap
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

METODOS_DE_ESCRITURA = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Roles que ven y administran todo el tenant. Un permiso que solo ellos tienen
# no necesita membresía.
ROLES_DE_SUPERVISION = frozenset({"superadmin", "docente_admin"})


@dataclass(frozen=True)
class Membresia:
    """Un helper de membresía corre para esta ruta.

    `en` es la función que llama al helper, como `"paquete.modulo:Clase.metodo"`;
    `None` si lo llama el propio handler. `via` son las funciones intermedias,
    en orden, cuando el handler no llama a `en` directamente.
    """

    helper: str
    en: str | None = None
    via: tuple[str, ...] = ()


@dataclass(frozen=True)
class Propio:
    """La ruta solo actúa sobre recursos del propio usuario.

    Con `helper`, se comprueba igual que `Membresia` (por ejemplo, el helper
    que verifica que el episodio es de quien llama). Sin `helper`, se comprueba
    que la función `en` (o el handler) use `user.id`.
    """

    motivo: str
    helper: str | None = None
    en: str | None = None
    via: tuple[str, ...] = ()


@dataclass(frozen=True)
class SupervisionRol:
    """Un helper deja pasar solo a los roles de supervisión."""

    helper: str
    en: str | None = None
    via: tuple[str, ...] = ()


@dataclass(frozen=True)
class SupervisionCasbin:
    """El permiso de Casbin que pide la ruta lo tiene solo la supervisión."""

    recurso: str
    accion: str


@dataclass(frozen=True)
class Especial:
    """Ruta que no entra en los otros tipos. La cubre un test propio.

    `cubierta_por` es el nombre de ese test, en el mismo archivo.
    """

    motivo: str
    cubierta_por: str


@dataclass(frozen=True)
class Pendiente:
    """La ruta todavía no tiene un control que discrimine.

    `hallazgo` es el código del hallazgo de seguridad que la va a cerrar. El
    arreglo saca la ruta de esta categoría en el mismo cambio.
    """

    hallazgo: str
    motivo: str


Control = Membresia | Propio | SupervisionRol | SupervisionCasbin | Especial | Pendiente


@dataclass(frozen=True)
class Reglas:
    """Lo que cada servicio le reconoce al motor como control válido."""

    helpers_de_membresia: frozenset[str] = frozenset()
    helpers_de_propiedad: frozenset[str] = frozenset()
    helpers_de_supervision: frozenset[str] = frozenset()
    # Policies de Casbin como tuplas (rol, dominio, objeto, accion).
    policies: tuple[tuple[str, str, str, str], ...] = ()
    hallazgos_abiertos: frozenset[str] = frozenset()
    tests_del_archivo: frozenset[str] = field(default_factory=frozenset)


# ── Lectura de la app ─────────────────────────────────────────────────


def _todas_las_rutas(app: Any) -> Iterable[Any]:
    """Las rutas de la app, con los routers incluidos ya desplegados.

    Desde FastAPI 0.139 `app.routes` no lista las rutas de un router incluido:
    quedan dentro de un contenedor. `iter_route_contexts` las recorre y da cada
    una con su path completo y sus dependencias, también las del router.
    """
    try:
        from fastapi.routing import iter_route_contexts
    except ImportError:  # FastAPI anterior: `app.routes` ya viene plano.
        return list(app.routes)
    return list(iter_route_contexts(app.routes))


def rutas_de_escritura(app: Any) -> dict[str, Any]:
    """`"MÉTODO /path"` -> ruta, para cada ruta de escritura de la app."""
    encontradas: dict[str, Any] = {}
    for ruta in _todas_las_rutas(app):
        metodos = getattr(ruta, "methods", None)
        if not metodos or getattr(ruta, "endpoint", None) is None:
            continue
        for metodo in sorted(set(metodos) & METODOS_DE_ESCRITURA):
            encontradas[f"{metodo} {ruta.path}"] = ruta
    return encontradas


def _dependencias(ruta: Any) -> list[Callable[..., Any]]:
    """Todas las funciones que FastAPI resuelve como dependencia de la ruta."""
    vistas: list[Callable[..., Any]] = []
    pila = list(getattr(getattr(ruta, "dependant", None), "dependencies", []) or [])
    while pila:
        dep = pila.pop()
        if dep.call is not None:
            vistas.append(dep.call)
        pila.extend(dep.dependencies or [])
    return vistas


# ── Lectura del código ────────────────────────────────────────────────


def resolver(ruta_del_simbolo: str) -> Callable[..., Any]:
    """`"paquete.modulo:Clase.metodo"` -> la función."""
    modulo, _, calificado = ruta_del_simbolo.partition(":")
    if not calificado:
        raise ValueError(f"se esperaba 'modulo:funcion', llegó {ruta_del_simbolo!r}")
    objeto: Any = importlib.import_module(modulo)
    for parte in calificado.split("."):
        objeto = getattr(objeto, parte)
    return objeto


def _arbol(funcion: Callable[..., Any]) -> ast.AST:
    fuente = textwrap.dedent(inspect.getsource(inspect.unwrap(funcion)))
    return ast.parse(fuente)


def nombres_llamados(funcion: Callable[..., Any]) -> set[str]:
    """Nombres de todo lo que `funcion` llama: `f(...)` y `x.f(...)` dan `f`."""
    nombres: set[str] = set()
    for nodo in ast.walk(_arbol(funcion)):
        if isinstance(nodo, ast.Call):
            if isinstance(nodo.func, ast.Name):
                nombres.add(nodo.func.id)
            elif isinstance(nodo.func, ast.Attribute):
                nombres.add(nodo.func.attr)
    return nombres


def usa_user_id(funcion: Callable[..., Any]) -> bool:
    """`True` si el código de `funcion` lee `user.id`."""
    for nodo in ast.walk(_arbol(funcion)):
        if (
            isinstance(nodo, ast.Attribute)
            and nodo.attr == "id"
            and isinstance(nodo.value, ast.Name)
            and nodo.value.id == "user"
        ):
            return True
    return False


def pide_permiso(funcion: Callable[..., Any], recurso: str, accion: str) -> bool:
    """`True` si `funcion` contiene `require_permission("recurso", "accion")`."""
    for nodo in ast.walk(_arbol(funcion)):
        if not isinstance(nodo, ast.Call):
            continue
        nombre = getattr(nodo.func, "id", None) or getattr(nodo.func, "attr", None)
        if nombre != "require_permission":
            continue
        valores = [a.value for a in nodo.args if isinstance(a, ast.Constant)]
        if valores == [recurso, accion]:
            return True
    return False


def roles_con_permiso(
    policies: Iterable[tuple[str, str, str, str]], recurso: str, accion: str
) -> set[str]:
    """Roles a los que el seed les da `accion` sobre `recurso`."""
    objetos = {recurso, f"{recurso}:*", "*"}
    return {
        rol.removeprefix("role:")
        for rol, _dominio, objeto, acc in policies
        if objeto in objetos and acc in (accion, "*")
    }


# ── Verificación ──────────────────────────────────────────────────────


def _camino(
    ruta: Any, control: Membresia | Propio | SupervisionRol
) -> tuple[list[str], Callable[..., Any]]:
    """Recorre ruta -> via... -> en.

    Devuelve los errores del camino y la última función, que es donde tiene
    que estar el control.
    """
    eslabones: list[Callable[..., Any]] = []
    try:
        eslabones.extend(resolver(v) for v in control.via)
        if control.en is not None:
            eslabones.append(resolver(control.en))
    except (ImportError, AttributeError, ValueError) as exc:
        return [f"no se pudo resolver una función declarada: {exc}"], ruta.endpoint

    errores: list[str] = []
    dependencias = _dependencias(ruta)
    anterior = ruta.endpoint
    for i, eslabon in enumerate(eslabones):
        nombre = eslabon.__name__
        llega = nombre in nombres_llamados(anterior)
        if i == 0:
            # El primer eslabón también puede ser una dependencia de la ruta.
            llega = llega or any(inspect.unwrap(d) is inspect.unwrap(eslabon) for d in dependencias)
        if not llega:
            errores.append(f"`{anterior.__name__}` no llama a `{nombre}`")
        anterior = eslabon
    return errores, anterior


def _camino_con_helper(
    ruta: Any, control: Membresia | Propio | SupervisionRol, helper: str
) -> list[str]:
    errores, ultima = _camino(ruta, control)
    if helper not in nombres_llamados(ultima):
        errores.append(f"`{ultima.__name__}` no llama al helper `{helper}`")
    return errores


def _verificar_helper(
    ruta: Any,
    control: Membresia | Propio | SupervisionRol,
    helper: str,
    permitidos: frozenset[str],
    lista: str,
) -> list[str]:
    if helper not in permitidos:
        return [f"`{helper}` no está en la lista de helpers de {lista}"]
    return _camino_con_helper(ruta, control, helper)


def _verificar_propio(ruta: Any, control: Propio, reglas: Reglas) -> list[str]:
    if not control.motivo.strip():
        return ["`Propio` sin motivo"]
    if control.helper is not None:
        return _verificar_helper(
            ruta, control, control.helper, reglas.helpers_de_propiedad, "propiedad"
        )
    # Sin helper: la última función del camino tiene que usar `user.id`.
    errores, ultima = _camino(ruta, control)
    if not usa_user_id(ultima):
        errores.append(f"`{ultima.__name__}` no usa `user.id`")
    return errores


def _verificar_casbin(ruta: Any, control: SupervisionCasbin, reglas: Reglas) -> list[str]:
    errores = []
    if not pide_permiso(ruta.endpoint, control.recurso, control.accion):
        errores.append(
            f"el handler no pide `require_permission({control.recurso!r}, {control.accion!r})`"
        )
    de_mas = roles_con_permiso(reglas.policies, control.recurso, control.accion) - set(
        ROLES_DE_SUPERVISION
    )
    if de_mas:
        errores.append(
            f"el seed le da `{control.recurso}:{control.accion}` a roles fuera de la "
            f"supervisión: {sorted(de_mas)}"
        )
    return errores


def _verificar_especial(control: Especial, reglas: Reglas) -> list[str]:
    if not control.motivo.strip():
        return ["`Especial` sin motivo"]
    if control.cubierta_por not in reglas.tests_del_archivo:
        return [f"no existe el test `{control.cubierta_por}` que dice cubrirla"]
    return []


def _verificar_pendiente(control: Pendiente, reglas: Reglas) -> list[str]:
    errores = []
    if not control.motivo.strip():
        errores.append("`Pendiente` sin motivo")
    if control.hallazgo not in reglas.hallazgos_abiertos:
        errores.append(f"`{control.hallazgo}` no es un hallazgo abierto de este servicio")
    return errores


def _verificar(ruta: Any, control: Control, reglas: Reglas) -> list[str]:
    if isinstance(control, Membresia):
        return _verificar_helper(
            ruta, control, control.helper, reglas.helpers_de_membresia, "membresía"
        )
    if isinstance(control, SupervisionRol):
        return _verificar_helper(
            ruta, control, control.helper, reglas.helpers_de_supervision, "supervisión"
        )
    if isinstance(control, Propio):
        return _verificar_propio(ruta, control, reglas)
    if isinstance(control, SupervisionCasbin):
        return _verificar_casbin(ruta, control, reglas)
    if isinstance(control, Especial):
        return _verificar_especial(control, reglas)
    return _verificar_pendiente(control, reglas)


def errores_de_arquitectura(app: Any, tabla: Mapping[str, Control], reglas: Reglas) -> list[str]:
    """Todo lo que no cierra entre la app, la tabla y el código. Vacío = bien."""
    rutas = rutas_de_escritura(app)
    errores: list[str] = []

    for clave in sorted(set(rutas) - set(tabla)):
        errores.append(
            f"{clave}: ruta de escritura sin declarar. Agregala a la tabla con el control que "
            f"la protege (handler `{rutas[clave].endpoint.__name__}`)."
        )
    for clave in sorted(set(tabla) - set(rutas)):
        errores.append(f"{clave}: está declarada pero la app ya no tiene esa ruta.")

    for clave in sorted(set(rutas) & set(tabla)):
        for error in _verificar(rutas[clave], tabla[clave], reglas):
            errores.append(f"{clave}: {error}")
    return errores


def pendientes(tabla: Mapping[str, Control]) -> dict[str, str]:
    """`"MÉTODO /path"` -> hallazgo, para las rutas todavía sin control."""
    return {
        clave: control.hallazgo
        for clave, control in sorted(tabla.items())
        if isinstance(control, Pendiente)
    }
