"""Suite «una cuenta que no es docente de la comisión no entra como docente».

Con Clerk toda cuenta trae `estudiante,docente`: lo único que separa a un alumno
de un docente es estar cargado en `usuarios_comision`, con vigencia. Esta suite
EJECUTA cada ruta de una app con tres cuentas, todas con esos dos roles:

- `ajena`: docente de OTRA comisión, de otra materia;
- `alumno`: inscripto en la comisión, sin asignación docente;
- `docente`: asignado a la comisión.

Cada servicio tiene un test
(`apps/<servicio>/tests/unit/test_alumno_no_entra_como_docente.py`) con una
tabla que clasifica TODAS sus rutas HTTP, enumeradas desde la app: una ruta
nueva sin clasificar hace fallar la prueba.

No se reemplaza el chequeo de membresía. La base es SQLite (`motor_sqlite`) y
las consultas de membresía del servicio corren de verdad contra las filas
sembradas. Contra el falso verde, la MISMA petición se manda con el `docente`,
que no puede recibir 401, 403, 404 ni 422: eso prueba que el objeto existe, que
el pedido es válido y que el rechazo de las otras dos cuentas sale de la
membresía. Qué NO prueba: el SQL contra Postgres ni el aislamiento por RLS.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import BigInteger, Uuid, event, insert
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.ext.compiler import compiles

CUENTAS = ("ajena", "alumno", "docente")


# ── Tipos de Postgres que SQLite no conoce ────────────────────────────
@compiles(JSONB, "sqlite")
def _jsonb(*_a: Any, **_k: Any) -> str:
    return "JSONDOC_TEXT"  # con conversor propio: el SQL crudo recibe el dict


@compiles(ARRAY, "sqlite")
def _array(*_a: Any, **_k: Any) -> str:
    return "JSON"


@compiles(INET, "sqlite")
def _inet(*_a: Any, **_k: Any) -> str:
    return "TEXT"


@compiles(BigInteger, "sqlite")
def _bigint(*_a: Any, **_k: Any) -> str:
    return "INTEGER"  # solo así SQLite autonumera la clave


def _desde_json(valor: Any) -> Any:
    return json.loads(valor) if isinstance(valor, str | bytes) else valor


sqlite3.register_converter("JSONDOC_TEXT", _desde_json)

_CAST = re.compile(r"::[a-z_]+(\[\])?")
_INTERVALO = re.compile(r"now\(\) - make_interval\(secs => \?\)")
_HACE_N_SEGUNDOS = "datetime(now(), '-' || ? || ' seconds')"
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class _UuidDeTexto(Uuid):
    """asyncpg acepta el UUID como texto; el tipo genérico de SQLite, no."""

    cache_ok = True

    def bind_processor(self, dialect: Any) -> Any:
        return lambda v: None if v is None else uuid.UUID(str(v)).hex


def _param(valor: Any, uuid_sin_guiones: bool) -> Any:
    if isinstance(valor, uuid.UUID):
        return valor.hex if uuid_sin_guiones else str(valor)
    if uuid_sin_guiones and isinstance(valor, str) and _UUID.match(valor):
        return valor.replace("-", "")
    return valor


def motor_sqlite(archivo: Path, *, uuid_sin_guiones: bool = False) -> AsyncEngine:
    """Engine SQLite que acepta lo que los servicios le mandan a Postgres.

    `uuid_sin_guiones` hace falta en los servicios que mezclan ORM (que en SQLite
    guarda el UUID en 32 hex) con SQL crudo (que lo pasa con guiones).
    """
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{archivo.as_posix()}",
        connect_args={"detect_types": sqlite3.PARSE_DECLTYPES},
        json_deserializer=_desde_json,
        native_datetime=True,
    )
    dialecto = engine.sync_engine.dialect
    dialecto.colspecs = {**dialecto.colspecs, Uuid: _UuidDeTexto}

    @event.listens_for(engine.sync_engine, "connect")
    def _funciones(conexion: Any, _registro: Any) -> None:
        conexion.create_function("set_config", 3, lambda _n, valor, _l: valor)
        conexion.create_function("jsonb_array_length", 1, lambda v: len(json.loads(v or "[]")))
        conexion.create_function("char_length", 1, lambda v: None if v is None else len(v))
        conexion.create_function("uuid_generate_v4", 0, lambda: uuid.uuid4().hex)
        conexion.create_function("gen_random_uuid", 0, lambda: uuid.uuid4().hex)
        conexion.create_function("now", 0, lambda: datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S"))

    @event.listens_for(engine.sync_engine, "before_cursor_execute", retval=True)
    def _traducir(_c: Any, _cur: Any, sql: str, params: Any, _ctx: Any, _many: Any) -> Any:
        if sql.startswith("SET LOCAL"):
            return "SELECT 1", ()
        if not _many:
            params = tuple(_param(p, uuid_sin_guiones) for p in params)
        return _INTERVALO.sub(_HACE_N_SEGUNDOS, _CAST.sub("", sql)), params

    return engine


async def insertar(engine: AsyncEngine, tabla: Any, **valores: Any) -> None:
    """Inserta una fila completando las columnas obligatorias que no se pasan."""
    relleno: dict[type, Any] = {
        str: "x",
        int: 1,
        float: 1.0,
        bool: False,
        Decimal: Decimal("1"),
        dict: {},
        list: [],
        uuid.UUID: uuid.uuid4(),
        datetime: datetime.now(UTC),
        date: date.today(),
    }
    fila = dict(valores)
    for columna in tabla.columns:
        if columna.name in fila or columna.nullable:
            continue
        if columna.default is not None or columna.server_default is not None:
            continue
        fila[columna.name] = relleno[columna.type.python_type]
    async with engine.begin() as conexion:
        await conexion.execute(insert(tabla).values(**fila))


# ── Clasificación de rutas ────────────────────────────────────────────
@dataclass(frozen=True)
class Pedido:
    """Cómo pedir una ruta. `"$clave"` se reemplaza por el valor del mundo.

    Los `{parametros}` del path salen del mundo por su nombre; `ids` los
    redirige a otra clave.
    """

    query: Mapping[str, Any] = field(default_factory=dict)
    json: Any = None
    # Texto crudo (o el contenido de `archivo`), con `$clave` en cualquier parte.
    cuerpo: str | None = None
    archivo: str | None = None
    datos: Mapping[str, Any] = field(default_factory=dict)
    ids: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Docente:
    """Ruta de docente: `ajena` y `alumno` reciben `deniega`."""

    pedido: Pedido = field(default_factory=Pedido)
    deniega: int = 403
    # 5xx que el docente puede recibir después del control (servicio externo).
    docente_admite: tuple[int, ...] = ()


@dataclass(frozen=True)
class Compartida:
    """También la usa el alumno inscripto: recibe 2xx y solo `ajena` recibe `deniega`."""

    pedido: Pedido = field(default_factory=Pedido)
    deniega: int = 403
    # Texto que recibe el docente y el alumno NO: un caso oculto, un borrador.
    solo_staff: str | None = None


@dataclass(frozen=True)
class Filtrada:
    """No responde 403: responde 200 sin ningún dato de la comisión."""

    pedido: Pedido = field(default_factory=Pedido)
    # Texto que solo aparece con datos; si es `None`, los `secretos` del mundo.
    marca: str | None = None


@dataclass(frozen=True)
class Cerrada:
    """Ni `ajena` ni `alumno` pasan y ningún docente de comisión tampoco."""

    motivo: str
    pedido: Pedido = field(default_factory=Pedido)
    deniega: tuple[int, ...] = (403,)


@dataclass(frozen=True)
class Exenta:
    """No es una ruta de docente. No se pide; el motivo dice quién decide."""

    motivo: str


@dataclass(frozen=True)
class Hallazgo:
    """Hoy deja pasar a `ajena`. Queda fijado: al arreglarla hay que reclasificar."""

    motivo: str
    pedido: Pedido = field(default_factory=Pedido)
    # Texto reservado y qué cuentas lo reciben hoy; las demás no.
    reservado: str | None = None
    lo_ven: tuple[str, ...] = ("ajena", "docente")


@dataclass(frozen=True)
class Vacia:
    """Listado de supervisión: las tres cuentas reciben 200 con `data` vacía."""

    pedido: Pedido = field(default_factory=Pedido)


Clase = Docente | Compartida | Filtrada | Cerrada | Exenta | Hallazgo | Vacia


def rutas_http(app: Any) -> list[str]:
    """Todas las rutas `"MÉTODO /path"` de la app, con las de los routers incluidos."""
    return sorted(
        {
            f"{metodo} {contexto.path}"
            for contexto in iter_route_contexts(app.routes)
            if isinstance(contexto.original_route, APIRoute)
            for metodo in (contexto.methods or set()) - {"HEAD"}
        }
    )


def errores_de_clasificacion(app: Any, tabla: Mapping[str, Clase]) -> list[str]:
    reales = set(rutas_http(app))
    return [f"sin clasificar: {r}" for r in sorted(reales - set(tabla))] + [
        f"declarada y ya no existe: {r}" for r in sorted(set(tabla) - reales)
    ]


def _resolver(valor: Any, mundo: Mapping[str, Any]) -> Any:
    if isinstance(valor, str) and valor.startswith("$"):
        return str(mundo[valor[1:]])
    if isinstance(valor, Mapping):
        return {k: _resolver(v, mundo) for k, v in valor.items()}
    if isinstance(valor, list | tuple):
        return [_resolver(v, mundo) for v in valor]
    return valor


async def pedir(app: Any, ruta: str, pedido: Pedido, mundo: Mapping[str, Any], cuenta: str) -> Any:
    import httpx

    metodo, path = ruta.split(" ", 1)
    path = re.sub(
        r"\{(\w+)(?::\w+)?\}",
        lambda m: str(mundo.get(pedido.ids.get(m[1], m[1]), uuid.uuid4())),
        path,
    )
    headers = {
        "X-User-Id": str(mundo[cuenta]),
        "X-Tenant-Id": str(mundo["tenant"]),
        "X-User-Email": f"{cuenta}@example.test",
        "X-User-Roles": "estudiante,docente",
    }
    kwargs: dict[str, Any] = {"params": _resolver(dict(pedido.query), mundo), "headers": headers}
    if pedido.json is not None:
        kwargs["json"] = _resolver(pedido.json, mundo)
    if pedido.cuerpo is not None:
        texto = re.sub(r"\$(\w+)", lambda m: str(mundo[m[1]]), pedido.cuerpo).encode()
        if pedido.archivo is None:
            kwargs["content"] = texto
        else:
            kwargs["files"] = {"file": (pedido.archivo, texto)}
            kwargs["data"] = _resolver(dict(pedido.datos), mundo)
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://test") as cliente:
        return await cliente.request(metodo, path, **kwargs)


async def recorrer(
    app: Any,
    tabla: Mapping[str, Clase],
    mundo_nuevo: Callable[[], Any],
) -> tuple[list[str], list[str]]:
    """Pide cada ruta con cada cuenta. Devuelve `(informe, fallas)`.

    `mundo_nuevo` es una corrutina que siembra una base limpia y devuelve el
    dict con `tenant`, `ajena`, `alumno`, `docente`, `secretos` y los ids. Se
    llama antes de cada pedido: lo que escribe uno no afecta al siguiente.
    """
    informe: list[str] = []
    fallas = errores_de_clasificacion(app, tabla)
    for ruta in rutas_http(app):
        clase = tabla.get(ruta)
        if clase is None:
            continue
        if isinstance(clase, Exenta):
            informe.append(f"EXENTA     {ruta}  ({clase.motivo})")
            continue
        codigos: dict[str, int] = {}
        cuerpos: dict[str, str] = {}
        secretos: list[str] = []
        for cuenta in CUENTAS:
            mundo = await mundo_nuevo()
            respuesta = await pedir(app, ruta, clase.pedido, mundo, cuenta)
            codigos[cuenta] = respuesta.status_code
            cuerpos[cuenta] = respuesta.text
            secretos = [str(s) for s in mundo["secretos"]]
        if isinstance(clase, Compartida) and clase.solo_staff is not None:
            clase = replace(clase, solo_staff=str(_resolver(clase.solo_staff, mundo)))
        mal = _evaluar(clase, codigos, cuerpos, secretos)
        etiqueta = type(clase).__name__.upper()
        detalle = " ".join(f"{c}={codigos[c]}" for c in CUENTAS)
        informe.append(f"{etiqueta:<10} {ruta}  {detalle}  {'FALLA: ' + mal if mal else 'ok'}")
        if mal:
            fallas.append(f"{ruta}: {mal} ({detalle}) {cuerpos['docente'][:200]}")
    return informe, fallas


def _docente_entra(codigo: int, admite: tuple[int, ...] = ()) -> bool:
    return codigo in admite or (codigo < 500 and codigo not in (401, 403, 404, 422))


def _problemas_del_alumno(
    clase: Compartida, codigos: dict[str, int], cuerpos: dict[str, str]
) -> list[str]:
    problemas = [] if 200 <= codigos["alumno"] < 300 else ["el alumno inscripto no entra"]
    marca = clase.solo_staff
    if marca is not None and marca not in cuerpos["docente"]:
        problemas.append(f"el docente no recibe `{marca}`")
    if marca is not None and marca in cuerpos["alumno"]:
        problemas.append(f"el alumno recibe `{marca}`, que es solo del staff")
    return problemas


def _problemas_de_lo_reservado(clase: Hallazgo, cuerpos: dict[str, str]) -> list[str]:
    if clase.reservado is None:
        return []
    return [
        f"`{c}` {'no ' if c in clase.lo_ven else ''}recibe `{clase.reservado}`"
        for c in CUENTAS
        if (clase.reservado in cuerpos[c]) != (c in clase.lo_ven)
    ]


def _evaluar(
    clase: Clase, codigos: dict[str, int], cuerpos: dict[str, str], secretos: list[str]
) -> str:
    def filtra(cuenta: str) -> bool:
        marca = clase.marca if isinstance(clase, Filtrada) else None
        return any(s in cuerpos[cuenta] for s in ([marca] if marca else secretos))

    problemas: list[str] = []
    if isinstance(clase, Docente | Compartida):
        rechazadas = ("ajena", "alumno") if isinstance(clase, Docente) else ("ajena",)
        problemas += [
            f"`{c}` no recibe {clase.deniega}" for c in rechazadas if codigos[c] != clase.deniega
        ]
        admite = clase.docente_admite if isinstance(clase, Docente) else ()
        if clase.deniega in admite:
            problemas.append("`docente_admite` incluye el código de rechazo: no prueba nada")
        if isinstance(clase, Compartida):
            problemas += _problemas_del_alumno(clase, codigos, cuerpos)
    elif isinstance(clase, Filtrada):
        for cuenta in ("ajena", "alumno"):
            if codigos[cuenta] != 200 or filtra(cuenta):
                problemas.append(f"`{cuenta}` recibe datos o no recibe 200")
        if codigos["docente"] != 200 or not filtra("docente"):
            problemas.append("el docente no ve los datos: el control positivo no prueba nada")
    elif isinstance(clase, Cerrada):
        problemas += [
            f"`{c}` no recibe {clase.deniega}" for c in CUENTAS if codigos[c] not in clase.deniega
        ]
    elif isinstance(clase, Vacia):
        problemas += [
            f"`{c}` no recibe una lista vacía"
            for c in CUENTAS
            if codigos[c] != 200 or json.loads(cuerpos[c])["data"] != []
        ]
    elif isinstance(clase, Hallazgo):
        if not _docente_entra(codigos["ajena"]):
            problemas.append("ya no deja pasar: reclasificar")
        problemas += _problemas_de_lo_reservado(clase, cuerpos)
    return "; ".join(problemas)
