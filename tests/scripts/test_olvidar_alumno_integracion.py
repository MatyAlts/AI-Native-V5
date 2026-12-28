"""El script de olvido contra las cuatro bases sembradas (ANV5-PRIV-001).

La pregunta es la que importa en un procedimiento de cumplimiento: **despues
del olvido, que queda del alumno?** Se siembra un alumno con filas en cada
tabla del inventario, se corre `scripts/olvidar-alumno.py` como lo correria
quien opera (un proceso aparte, con sus variables) y se revisa cada base.

El script entra con los roles de aplicacion SIN privilegios (ni superusuario ni
BYPASSRLS): asi se prueba tambien que funciona con el RLS aplicado.

Necesita las cuatro bases migradas. Las prepara
`scripts/preparar-bases-rls.sh` y lo corre el job `rls-cuatro-bases` del CI.
Sin las variables se saltea:

  ACADEMIC_ADMIN_URL, CTR_ADMIN_URL, CLASSIFIER_ADMIN_URL, CONTENT_ADMIN_URL
      administrador, solo para sembrar y para revisar el resultado
  ACADEMIC_DB_URL, CTR_DB_URL, CLASSIFIER_DB_URL, CONTENT_DB_URL
      roles de aplicacion: con estos corre el script
  AISLAMIENTO_BASE_DESCARTABLE=1
      siembra filas: solo contra bases descartables
  OLVIDO_INTEGRACION_OBLIGATORIA=1
      (el CI) sin las variables de arriba falla en vez de saltearse
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

RAIZ = Path(__file__).resolve().parents[2]

BASES = {
    "academic_main": ("ACADEMIC_ADMIN_URL", "ACADEMIC_DB_URL", "OLVIDO_ACADEMIC_DB_URL"),
    "ctr_store": ("CTR_ADMIN_URL", "CTR_DB_URL", "OLVIDO_CTR_DB_URL"),
    "classifier_db": ("CLASSIFIER_ADMIN_URL", "CLASSIFIER_DB_URL", "OLVIDO_CLASSIFIER_DB_URL"),
    "content_db": ("CONTENT_ADMIN_URL", "CONTENT_DB_URL", "OLVIDO_CONTENT_DB_URL"),
}
_FALTAN = [v for admin, app, _ in BASES.values() for v in (admin, app) if not os.environ.get(v)]

_DESCARTABLE = os.environ.get("AISLAMIENTO_BASE_DESCARTABLE") == "1"
# En el CI un test salteado se ve verde: ahi la falta de bases tiene que fallar.
_OBLIGATORIA = os.environ.get("OLVIDO_INTEGRACION_OBLIGATORIA") == "1"

pytestmark = pytest.mark.skipif(
    not _OBLIGATORIA and (bool(_FALTAN) or not _DESCARTABLE),
    reason="Sin las cuatro bases descartables (ver el docstring): no se puede sembrar",
)

NOMBRE = "Juan Perez Olvidable"


def _relleno(tipo: str) -> str:
    """Valor SQL para una columna obligatoria que al test no le importa."""
    t = tipo.lower()
    if t == "uuid":
        return "gen_random_uuid()"
    if t == "text" or t.startswith("character varying"):
        largo = int(t.split("(")[1].rstrip(")")) if "(" in t else 32
        return f"substr(md5(random()::text), 1, {min(largo, 32)})"
    if t in ("integer", "bigint", "smallint", "double precision", "real") or t.startswith(
        "numeric"
    ):
        return "0"
    if t.startswith(("timestamp", "date")):
        return "now()"
    if t == "boolean":
        return "false"
    if t in ("jsonb", "json"):
        return "'{}'"
    raise AssertionError(f"no se como rellenar una columna {tipo}")


def _literal(valor: Any, tipo: str) -> str:
    if valor is None:
        return "NULL"
    texto = json.dumps(valor) if isinstance(valor, dict | list) else str(valor)
    return "'" + texto.replace("'", "''") + f"'::{tipo}"


async def _insertar(conn: AsyncConnection, tabla: str, **valores: Any) -> None:
    """Inserta una fila: lo que se pasa, mas un relleno en el resto de lo obligatorio."""
    columnas = await conn.exec_driver_sql(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
        "a.atthasdef OR a.attidentity <> '' "
        "FROM pg_attribute a "
        f"WHERE a.attrelid = 'public.{tabla}'::regclass "
        "AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '' ORDER BY a.attnum"
    )
    nombres: list[str] = []
    expresiones: list[str] = []
    vistos: set[str] = set()
    for nombre, tipo, obligatoria, tiene_default in columnas:
        vistos.add(nombre)
        if nombre in valores:
            nombres.append(f'"{nombre}"')
            expresiones.append(_literal(valores[nombre], tipo))
        elif obligatoria and not tiene_default:
            nombres.append(f'"{nombre}"')
            expresiones.append(_relleno(tipo))
    sobran = set(valores) - vistos
    assert not sobran, f"{tabla} no tiene las columnas {sobran}"
    await conn.exec_driver_sql(
        f"INSERT INTO {tabla} ({', '.join(nombres)}) VALUES ({', '.join(expresiones)})"
    )


async def _uno(conn: AsyncConnection, sql: str) -> Any:
    return (await conn.exec_driver_sql(sql)).scalar_one()


async def _filas(conn: AsyncConnection, sql: str) -> list[tuple[Any, ...]]:
    return [tuple(f) for f in await conn.exec_driver_sql(sql)]


async def _con_admin(base: str, tarea: Any) -> Any:
    engine = create_async_engine(os.environ[BASES[base][0]])
    try:
        async with engine.connect() as conn:
            resultado = await tarea(conn)
            await conn.commit()
            return resultado
    finally:
        await engine.dispose()


class Escenario:
    """Un alumno con datos en cada tabla, otro alumno y otro tenant como control."""

    def __init__(self) -> None:
        self.tenant = uuid.uuid4()
        self.otro_tenant = uuid.uuid4()
        # uuid5, como los pseudonimos reales (se derivan del id de la cuenta).
        self.alumno = uuid.uuid5(uuid.NAMESPACE_URL, f"alumno-{uuid.uuid4()}")
        self.otro = uuid.uuid5(uuid.NAMESPACE_URL, f"otro-{uuid.uuid4()}")
        self.docente = uuid.uuid4()
        self.entrega = uuid.uuid4()
        self.entrega_del_otro = uuid.uuid4()
        self.episodio = uuid.uuid4()
        self.episodio_del_otro = uuid.uuid4()
        self.episodio_otro_tenant = uuid.uuid4()

    async def sembrar_academic(self, conn: AsyncConnection) -> None:
        t, a, b = self.tenant, self.alumno, self.otro
        # Sin FK ni triggers: solo importan las filas del alumno.
        await conn.exec_driver_sql("SET session_replication_role = replica")
        await _insertar(
            conn,
            "student_profiles",
            tenant_id=t,
            student_pseudonym=a,
            full_name=NOMBRE,
            email="juan.olvidable@example.org",
        )
        await _insertar(
            conn, "student_profiles", tenant_id=t, student_pseudonym=b, full_name="Otra Persona"
        )
        for tenant, alumno in ((t, a), (t, b), (self.otro_tenant, a)):
            await _insertar(conn, "inscripciones", tenant_id=tenant, student_pseudonym=alumno)
        for tabla in (
            "declaraciones_unidad",
            "respuestas_cuestionario_ia",
            "respuestas_pretest_autoeficacia",
        ):
            await _insertar(conn, tabla, tenant_id=t, student_pseudonym=a)
        await _insertar(
            conn,
            "respuestas_test_transferencia",
            tenant_id=t,
            student_pseudonym=a,
            group_assignment="experimental",
        )
        await _insertar(
            conn,
            "pedidos_ayuda",
            tenant_id=t,
            student_pseudonym=a,
            categoria="otro",
            mensaje=f"soy {NOMBRE} y no me anda",
            contexto={"codigo": f"print('{NOMBRE}')"},
        )
        for entrega, alumno, nombre in (
            (self.entrega, a, NOMBRE),
            (self.entrega_del_otro, b, "Otra Persona"),
        ):
            # La entrega se actualiza dos veces en la misma transaccion (se borra
            # su hash y se rota): la segunda vuelve a comprobar sus FK, asi que
            # la TP y la comision tienen que existir.
            tarea = uuid.uuid4()
            comision = uuid.uuid4()
            await _insertar(conn, "comisiones", id=comision, tenant_id=t)
            await _insertar(
                conn,
                "tareas_practicas",
                id=tarea,
                tenant_id=t,
                estado="draft",
                peso=1,
                version=1,
            )
            await _insertar(
                conn,
                "entregas",
                id=entrega,
                tenant_id=t,
                tarea_practica_id=tarea,
                comision_id=comision,
                student_pseudonym=alumno,
                estado="submitted",
                artefacto_sha256="a" * 64,
            )
            await _insertar(
                conn,
                "entrega_artefactos",
                tenant_id=t,
                entrega_id=entrega,
                orden=1,
                codigo=f"print('{nombre}')",
            )
            await _insertar(
                conn,
                "correcciones_ia",
                tenant_id=t,
                entrega_id=entrega,
                orden=1,
                estado="error",
                tests_snapshot={"salida_obtenida": f"Hola, soy {nombre}"},
                desglose=[{"criterio": "claridad", "comentario": f"{nombre} no comenta"}],
                artefacto_sha256="a" * 64,
            )
            await _insertar(
                conn,
                "calificaciones",
                tenant_id=t,
                entrega_id=entrega,
                nota_final=7,
                feedback_general=f"Bien, {nombre}",
                detalle_criterios=[{"criterio": "x", "comentario": f"{nombre} mejora"}],
            )
        # Una accion del alumno y una del docente que lo nombra en `changes`.
        await _insertar(
            conn,
            "audit_log",
            tenant_id=t,
            user_id=a,
            action="inscripcion.self_enroll",
            resource_type="inscripcion",
            ip_address="10.1.2.3",
        )
        await _insertar(
            conn,
            "audit_log",
            tenant_id=t,
            user_id=self.docente,
            action="inscripcion.create",
            resource_type="inscripcion",
            changes={"after": {"student_pseudonym": str(a), "rol": "regular"}},
            ip_address="10.9.9.9",
        )

    async def sembrar_ctr(self, conn: AsyncConnection) -> None:
        t, a = self.tenant, self.alumno
        await conn.exec_driver_sql("SET session_replication_role = replica")
        for episodio, tenant, alumno in (
            (self.episodio, t, a),
            (self.episodio_del_otro, t, self.otro),
            (self.episodio_otro_tenant, self.otro_tenant, a),
        ):
            await _insertar(
                conn, "episodes", id=episodio, tenant_id=tenant, student_pseudonym=alumno
            )
        await _insertar(
            conn,
            "events",
            tenant_id=t,
            episode_id=self.episodio,
            seq=0,
            event_type="episodio_abierto",
            payload={"student_pseudonym": str(a)},
        )
        await _insertar(
            conn,
            "events",
            tenant_id=t,
            episode_id=self.episodio,
            seq=1,
            event_type="prompt_enviado",
            payload={"content": "no entiendo el for"},
        )
        await _insertar(
            conn,
            "events",
            tenant_id=t,
            episode_id=self.episodio_del_otro,
            seq=0,
            event_type="episodio_abierto",
            payload={"student_pseudonym": str(self.otro)},
        )

    async def sembrar_classifier(self, conn: AsyncConnection) -> None:
        await conn.exec_driver_sql("SET session_replication_role = replica")
        for episodio in (self.episodio, self.episodio_del_otro):
            await _insertar(conn, "classifications", tenant_id=self.tenant, episode_id=episodio)

    def sembrar(self) -> None:
        asyncio.run(_con_admin("academic_main", self.sembrar_academic))
        asyncio.run(_con_admin("ctr_store", self.sembrar_ctr))
        asyncio.run(_con_admin("classifier_db", self.sembrar_classifier))


def _correr(*argumentos: str, **reemplazos: str) -> subprocess.CompletedProcess[str]:
    """El script, en un proceso aparte y con los roles de aplicacion."""
    entorno = dict(os.environ)
    for _, app, olvido in BASES.values():
        entorno[olvido] = os.environ[app]
    entorno.update(reemplazos)
    entorno["ENVIRONMENT"] = "development"
    return subprocess.run(  # noqa: S603
        [sys.executable, str(RAIZ / "scripts" / "olvidar-alumno.py"), *argumentos],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def _nuevo_de(salida: str) -> uuid.UUID:
    encontrado = re.search(r"pseudonimo nuevo : ([0-9a-f-]{36})", salida)
    assert encontrado, salida
    return uuid.UUID(encontrado.group(1))


async def _tablas_que_nombran(conn: AsyncConnection, tenant: uuid.UUID, texto: str) -> list[str]:
    """Tablas del tenant con alguna fila que contiene `texto` en cualquier columna."""
    tablas = await _filas(
        conn,
        "SELECT c.table_name FROM information_schema.columns c "
        "JOIN pg_class r ON r.relname = c.table_name AND r.relkind = 'r' "
        "AND r.relnamespace = 'public'::regnamespace "
        "WHERE c.column_name = 'tenant_id' AND c.table_schema = 'public' ORDER BY 1",
    )
    con_el_texto = []
    for (tabla,) in tablas:
        n = await _uno(
            conn,
            f"SELECT count(*) FROM \"{tabla}\" AS fila WHERE tenant_id = '{tenant}' "
            f"AND CAST(fila AS text) LIKE '%{texto}%'",
        )
        if n:
            con_el_texto.append(tabla)
    return con_el_texto


async def _eventos(conn: AsyncConnection) -> list[tuple[Any, ...]]:
    return await _filas(
        conn,
        "SELECT id, episode_id, seq, event_type, CAST(payload AS text), self_hash, chain_hash, "
        "prev_chain_hash FROM events ORDER BY id",
    )


def test_las_cuatro_bases_estan_configuradas() -> None:
    assert not _FALTAN, f"faltan variables: {_FALTAN}"
    assert _DESCARTABLE, "falta AISLAMIENTO_BASE_DESCARTABLE=1"


def test_el_olvido_no_deja_nada_del_alumno_fuera_de_los_eventos_inmutables() -> None:
    e = Escenario()
    e.sembrar()
    t, a = e.tenant, e.alumno
    eventos_antes = asyncio.run(_con_admin("ctr_store", _eventos))

    # 1. En seco: cuenta y no escribe.
    seco = _correr(str(a), str(t))
    assert seco.returncode == 0, seco.stdout + seco.stderr
    assert "EN SECO" in seco.stdout
    assert "student_profiles_borrados" in seco.stdout

    async def nombran_al_alumno(conn: AsyncConnection) -> list[str]:
        return await _tablas_que_nombran(conn, t, str(a))

    assert "student_profiles" in asyncio.run(_con_admin("academic_main", nombran_al_alumno))

    # 2. De verdad.
    corrida = _correr(str(a), str(t), "--confirmar")
    assert corrida.returncode == 0, corrida.stdout + corrida.stderr
    assert "ESTADO: completo" in corrida.stdout
    assert corrida.stdout.isascii()
    nuevo = _nuevo_de(corrida.stdout)
    assert nuevo not in (a, e.otro)

    async def revisar_academic(conn: AsyncConnection) -> None:
        # Ni el pseudonimo ni el nombre quedan en NINGUNA tabla del tenant.
        assert await _tablas_que_nombran(conn, t, str(a)) == []
        assert await _tablas_que_nombran(conn, t, NOMBRE) == []
        # El otro alumno no se toco.
        assert await _uno(
            conn, f"SELECT full_name FROM student_profiles WHERE student_pseudonym = '{e.otro}'"
        )
        assert (
            await _uno(
                conn,
                "SELECT count(*) FROM entrega_artefactos "
                f"WHERE entrega_id = '{e.entrega_del_otro}'",
            )
            == 1
        )
        assert (
            await _uno(
                conn,
                f"SELECT count(*) FROM entregas WHERE id = '{e.entrega_del_otro}' "
                f"AND student_pseudonym = '{e.otro}' AND artefacto_sha256 IS NOT NULL",
            )
            == 1
        )
        # El mismo pseudonimo en OTRO tenant tampoco.
        assert (
            await _uno(
                conn,
                "SELECT count(*) FROM inscripciones "
                f"WHERE tenant_id = '{e.otro_tenant}' AND student_pseudonym = '{a}'",
            )
            == 1
        )
        # Lo que se conserva queda con el pseudonimo nuevo.
        for tabla in (
            "inscripciones",
            "declaraciones_unidad",
            "respuestas_cuestionario_ia",
            "respuestas_pretest_autoeficacia",
            "respuestas_test_transferencia",
            "pedidos_ayuda",
            "entregas",
        ):
            n = await _uno(
                conn,
                f"SELECT count(*) FROM {tabla} "
                f"WHERE tenant_id = '{t}' AND student_pseudonym = '{nuevo}'",
            )
            assert n == 1, tabla
        assert await _filas(
            conn,
            f"SELECT deleted_at IS NOT NULL FROM inscripciones WHERE student_pseudonym = '{nuevo}'",
        ) == [(True,)]
        assert await _filas(
            conn,
            "SELECT mensaje, CAST(contexto AS text) FROM pedidos_ayuda "
            f"WHERE student_pseudonym = '{nuevo}'",
        ) == [(None, "{}")]
        assert (
            await _uno(
                conn,
                f"SELECT count(*) FROM entrega_artefactos WHERE entrega_id = '{e.entrega}'",
            )
            == 0
        )
        assert await _filas(
            conn,
            "SELECT artefacto_sha256, CAST(tests_snapshot AS text), CAST(desglose AS text) "
            f"FROM correcciones_ia WHERE entrega_id = '{e.entrega}'",
        ) == [(None, "{}", "[]")]
        # La nota queda; lo que el docente escribio sobre el alumno, no.
        assert await _filas(
            conn,
            "SELECT nota_final = 7, feedback_general, CAST(detalle_criterios AS text) "
            f"FROM calificaciones WHERE entrega_id = '{e.entrega}'",
        ) == [(True, None, "[]")]
        assert (
            await _uno(
                conn,
                "SELECT count(*) FROM calificaciones "
                f"WHERE entrega_id = '{e.entrega_del_otro}' AND feedback_general IS NOT NULL",
            )
            == 1
        )
        # Auditoria: sus acciones quedan con el pseudonimo nuevo y sin IP; la del
        # docente conserva la suya.
        assert await _filas(
            conn,
            f"SELECT ip_address IS NULL FROM audit_log WHERE user_id = '{nuevo}'",
        ) == [(True,)]
        assert await _filas(
            conn,
            "SELECT ip_address IS NOT NULL, changes -> 'after' ->> 'student_pseudonym' "
            f"FROM audit_log WHERE user_id = '{e.docente}'",
        ) == [(True, str(nuevo))]

    asyncio.run(_con_admin("academic_main", revisar_academic))

    async def revisar_ctr(conn: AsyncConnection) -> None:
        episodios = await _filas(
            conn,
            "SELECT id, student_pseudonym FROM episodes "
            f"WHERE id IN ('{e.episodio}', '{e.episodio_del_otro}', '{e.episodio_otro_tenant}')",
        )
        assert {(str(i), str(p)) for i, p in episodios} == {
            (str(e.episodio), str(nuevo)),
            (str(e.episodio_del_otro), str(e.otro)),
            (str(e.episodio_otro_tenant), str(a)),
        }
        # La cadena no se toco: ni una fila de `events` cambio.
        assert await _eventos(conn) == eventos_antes
        # Lo unico que sigue nombrando al alumno es el payload inmutable.
        assert await _tablas_que_nombran(conn, t, str(a)) == ["events"]

    asyncio.run(_con_admin("ctr_store", revisar_ctr))
    assert "eventos_con_el_pseudonimo_original" in corrida.stdout
    assert "inmutables (ADR-010)" in corrida.stdout
    assert re.search(r"clasificaciones_conservadas\s+: 1\b", corrida.stdout)

    # 3. Otra vez: no cambia nada (no vuelve a rotar lo ya rotado).
    repetida = _correr(str(a), str(t), "--confirmar")
    assert repetida.returncode == 0, repetida.stdout + repetida.stderr
    asyncio.run(_con_admin("academic_main", revisar_academic))
    asyncio.run(_con_admin("ctr_store", revisar_ctr))


def test_una_base_que_falla_se_informa_y_se_retoma_con_el_mismo_pseudonimo() -> None:
    e = Escenario()
    e.sembrar()
    t, a = e.tenant, e.alumno

    # La URL del CTR apunta a OTRA base: se puede entrar, pero `episodes` no
    # esta ahi. Es el defecto original, ahora informado en vez de silencioso.
    rota = _correr(str(a), str(t), "--confirmar", OLVIDO_CTR_DB_URL=os.environ["CLASSIFIER_DB_URL"])
    assert rota.returncode == 1, rota.stdout + rota.stderr
    assert "[ctr_store] FALLO" in rota.stdout
    assert "[academic_main] OK" in rota.stdout
    assert "ESTADO: INCOMPLETO" in rota.stdout
    nuevo = _nuevo_de(rota.stdout)
    assert f"--nuevo-seudonimo {nuevo}" in rota.stdout

    async def episodio(conn: AsyncConnection) -> Any:
        return await _uno(
            conn,
            f"SELECT student_pseudonym FROM episodes WHERE id = '{e.episodio}'",
        )

    # academic_main quedo hecha; ctr_store, como estaba.
    assert str(asyncio.run(_con_admin("ctr_store", episodio))) == str(a)

    retomada = _correr(str(a), str(t), "--confirmar", "--nuevo-seudonimo", str(nuevo))
    assert retomada.returncode == 0, retomada.stdout + retomada.stderr
    assert "ESTADO: completo" in retomada.stdout

    # El MISMO pseudonimo nuevo en las dos bases: los datos siguen ligados
    # entre si, y ya no con la persona.
    assert str(asyncio.run(_con_admin("ctr_store", episodio))) == str(nuevo)

    async def inscripcion(conn: AsyncConnection) -> Any:
        return await _uno(
            conn,
            "SELECT count(*) FROM inscripciones "
            f"WHERE tenant_id = '{t}' AND student_pseudonym = '{nuevo}'",
        )

    assert asyncio.run(_con_admin("academic_main", inscripcion)) == 1
