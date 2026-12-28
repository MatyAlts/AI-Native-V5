"""El olvido de un alumno, base por base (ANV5-PRIV-001).

El defecto que cierra: el script consultaba `episodes` con la URL de
`academic_main`, donde esa tabla no existe, y no tocaba el perfil (nombre y
email) ni las demas tablas con pseudonimo. Aca se prueba, con sesiones falsas,
que cada sentencia va a la base donde vive su tabla, que nada se escribe sin
confirmar, que un fallo en una base no arrastra a las otras y que el script
se puede retomar.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID, uuid4

import pytest
from platform_ops.privacy import (
    BASE_ACADEMIC,
    BASE_CLASSIFIER,
    BASE_CONTENT,
    BASE_CTR,
    ORDEN_BASES,
    FuenteSQL,
    InformeOlvido,
    ResultadoBase,
    olvidar_alumno,
)

RAIZ = Path(__file__).resolve().parents[3]
TENANT = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
ALUMNO = UUID("11111111-1111-5111-8111-111111111111")
NUEVO = UUID("22222222-2222-4222-8222-222222222222")
EPISODIO = UUID("33333333-3333-4333-8333-333333333333")

# En que base vive cada tabla que nombran las sentencias.
TABLAS_DE = {
    BASE_ACADEMIC: {
        "student_profiles",
        "inscripciones",
        "declaraciones_unidad",
        "respuestas_cuestionario_ia",
        "respuestas_pretest_autoeficacia",
        "respuestas_test_transferencia",
        "pedidos_ayuda",
        "calificaciones",
        "audit_log",
        "entregas",
        "entrega_artefactos",
        "correcciones_ia",
        "usuarios_comision",
        "presencias_correccion",
        "activeia_credenciales",
    },
    BASE_CTR: {"episodes", "events", "dead_letters"},
    BASE_CLASSIFIER: {"classifications"},
    BASE_CONTENT: {"materiales"},
}


class _Resultado:
    def __init__(self, valor: int, filas: list[tuple[Any, ...]] | None = None) -> None:
        self.rowcount = valor
        self._valor = valor
        self._filas = filas or []

    def scalar_one(self) -> int:
        return self._valor

    def all(self) -> list[tuple[Any, ...]]:
        return self._filas


class SesionFalsa:
    """Registra lo que se le pide. Cada conteo y cada escritura devuelven `filas`."""

    def __init__(self, base: str, registro: BaseFalsa) -> None:
        self.base = base
        self._registro = registro

    async def __aenter__(self) -> SesionFalsa:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, statement: Any, params: Any = None) -> _Resultado:
        sql = str(statement)
        self._registro.sentencias.append((sql, dict(params or {})))
        if self._registro.falla_en and self._registro.falla_en in sql:
            raise RuntimeError("se cayo la conexion\nSQL: UPDATE secreto")
        if "FROM student_profiles" in sql and "student_pseudonym = :n" in sql:
            return _Resultado(self._registro.perfiles_del_nuevo)
        if sql.startswith("SELECT id FROM episodes"):
            return _Resultado(0, [(EPISODIO,)])
        return _Resultado(self._registro.filas)

    async def commit(self) -> None:
        self._registro.commits += 1

    async def rollback(self) -> None:
        self._registro.rollbacks += 1


class BaseFalsa:
    def __init__(self, base: str, *, filas: int = 2, falla_en: str | None = None) -> None:
        self.base = base
        self.filas = filas
        self.falla_en = falla_en
        self.perfiles_del_nuevo = 0
        self.sentencias: list[tuple[str, dict[str, Any]]] = []
        self.commits = 0
        self.rollbacks = 0

    def abrir(self) -> SesionFalsa:
        return SesionFalsa(self.base, self)

    @property
    def escrituras(self) -> list[str]:
        return [s for s, _ in self.sentencias if s.startswith(("UPDATE", "DELETE", "INSERT"))]


def _bases(**opciones: Any) -> dict[str, BaseFalsa]:
    return {b: BaseFalsa(b, **opciones.get(b, {})) for b in ORDEN_BASES}


def _fuentes(bases: dict[str, BaseFalsa], extra: Any = None) -> dict[str, Any]:
    return {
        b: FuenteSQL(b, falsa.abrir, TENANT, extra=extra if b == BASE_ACADEMIC else None)
        for b, falsa in bases.items()
    }


async def _extra_sin_nada(
    db: Any, original: UUID, nuevo: UUID, confirmar: bool
) -> tuple[dict[str, int], list[str]]:
    return {}, []


def _de(informe: InformeOlvido, base: str) -> ResultadoBase:
    return next(b for b in informe.bases if b.base == base)


# ── En seco ───────────────────────────────────────────────────────────


async def test_sin_confirmar_no_escribe_en_ninguna_base() -> None:
    bases = _bases()

    informe = await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada))

    assert informe.confirmado is False
    assert informe.completo is False
    for falsa in bases.values():
        assert falsa.escrituras == []
        assert falsa.commits == 0
        assert falsa.rollbacks == 1


async def test_en_seco_informa_cuantas_filas_tocaria() -> None:
    bases = _bases()

    informe = await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada))

    academica = _de(informe, BASE_ACADEMIC).conteos
    assert academica["student_profiles_borrados"] == 2
    assert academica["inscripciones_rotadas"] == 2
    assert academica["artefactos_borrados"] == 2
    assert _de(informe, BASE_CTR).conteos["episodes_rotadas"] == 2


# ── Cada paso en su base ──────────────────────────────────────────────


async def test_cada_sentencia_va_a_la_base_donde_vive_su_tabla() -> None:
    bases = _bases()

    await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True)

    for base, falsa in bases.items():
        nombradas = {
            tabla
            for sql, _ in falsa.sentencias
            for tabla in re.findall(r"\b(?:FROM|UPDATE|JOIN)\s+([a-z_]+)", sql)
        }
        assert nombradas, base
        assert nombradas <= TABLAS_DE[base], f"{base}: {nombradas - TABLAS_DE[base]}"


async def test_episodes_se_rota_en_ctr_store_y_no_en_academic_main() -> None:
    bases = _bases()

    await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True)

    assert not any("episodes" in s for s, _ in bases[BASE_ACADEMIC].sentencias)
    rotaciones = [s for s in bases[BASE_CTR].escrituras if s.startswith("UPDATE episodes")]
    assert len(rotaciones) == 1
    # Los eventos son append-only: se leen, nunca se escriben.
    assert not any(re.search(r"\b(events|dead_letters)\b", s) for s in bases[BASE_CTR].escrituras)


async def test_el_perfil_con_nombre_y_email_se_borra() -> None:
    bases = _bases()

    await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True)

    borrados = [s for s in bases[BASE_ACADEMIC].escrituras if s.startswith("DELETE")]
    assert borrados == [
        "DELETE FROM student_profiles WHERE tenant_id = :t AND student_pseudonym = :o"
    ]


async def test_el_mismo_pseudonimo_nuevo_va_a_todas_las_bases() -> None:
    bases = _bases()

    informe = await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), confirmar=True)

    assert informe.nuevo != ALUMNO
    for base in (BASE_ACADEMIC, BASE_CTR):
        usados = {p["n"] for s, p in bases[base].sentencias if s.startswith("UPDATE") and "n" in p}
        assert usados == {informe.nuevo}, base


async def test_cada_base_fija_el_tenant_antes_de_cualquier_otra_cosa() -> None:
    bases = _bases()

    await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True)

    for falsa in bases.values():
        sql, params = falsa.sentencias[0]
        assert "set_config('app.current_tenant'" in sql
        assert params == {"tt": str(TENANT)}
        assert falsa.commits == 1


async def test_las_bases_de_lectura_no_reciben_escrituras() -> None:
    bases = _bases()

    await olvidar_alumno(ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True)

    assert bases[BASE_CLASSIFIER].escrituras == []
    assert bases[BASE_CONTENT].escrituras == []
    # Las clasificaciones se cuentan por los episodios que devolvio ctr_store.
    _, params = next(s for s in bases[BASE_CLASSIFIER].sentencias if "classifications" in s[0])
    assert params["eps"] == [EPISODIO]


# ── Fallos y reintento ────────────────────────────────────────────────


async def test_si_una_base_falla_las_otras_siguen_y_el_informe_lo_dice() -> None:
    bases = _bases(**{BASE_CTR: {"falla_en": "UPDATE episodes"}})

    informe = await olvidar_alumno(
        ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True
    )

    assert informe.bases_con_fallo == [BASE_CTR]
    assert informe.completo is False
    assert _de(informe, BASE_ACADEMIC).estado == "ok"
    assert bases[BASE_ACADEMIC].commits == 1
    # La base que fallo no confirmo nada: se puede reintentar entera.
    assert bases[BASE_CTR].commits == 0
    assert bases[BASE_CTR].rollbacks >= 1
    # El error se resume: sin la sentencia ni sus parametros.
    assert _de(informe, BASE_CTR).error == "RuntimeError: se cayo la conexion"


async def test_reintentar_con_el_mismo_nuevo_completa_la_base_que_fallo() -> None:
    # Primera corrida: academic_main se confirma, ctr_store falla.
    primera = _bases(**{BASE_CTR: {"falla_en": "UPDATE episodes"}})
    informe = await olvidar_alumno(ALUMNO, _fuentes(primera, _extra_sin_nada), confirmar=True)
    assert informe.bases_con_fallo == [BASE_CTR]

    # Segunda corrida: academic_main ya no tiene nada para el original.
    segunda = _bases(**{BASE_ACADEMIC: {"filas": 0}})
    retomado = await olvidar_alumno(
        ALUMNO, _fuentes(segunda, _extra_sin_nada), nuevo=informe.nuevo, confirmar=True
    )

    assert retomado.nuevo == informe.nuevo
    assert retomado.completo is True
    assert set(_de(retomado, BASE_ACADEMIC).conteos.values()) == {0}
    rotacion = next(p for s, p in segunda[BASE_CTR].sentencias if s.startswith("UPDATE episodes"))
    assert rotacion["n"] == informe.nuevo
    # Los episodios se buscan por el original Y por el nuevo: una corrida
    # retomada los encuentra aunque ya esten rotados.
    assert any("student_pseudonym IN (:o, :n)" in s for s, _ in segunda[BASE_CTR].sentencias)


async def test_sin_ctr_store_las_clasificaciones_no_se_cuentan_y_se_avisa() -> None:
    bases = _bases(**{BASE_CTR: {"falla_en": "SELECT id FROM episodes"}})

    informe = await olvidar_alumno(
        ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True
    )

    clasificador = _de(informe, BASE_CLASSIFIER)
    assert "clasificaciones_conservadas" not in clasificador.conteos
    assert any("ctr_store no respondio" in a for a in clasificador.avisos)


async def test_un_pseudonimo_nuevo_que_ya_tiene_perfil_no_se_usa() -> None:
    # Rotar hacia el pseudonimo de otra persona fundiria dos alumnos en uno.
    bases = _bases()
    bases[BASE_ACADEMIC].perfiles_del_nuevo = 1

    informe = await olvidar_alumno(
        ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True
    )

    assert BASE_ACADEMIC in informe.bases_con_fallo
    assert bases[BASE_ACADEMIC].escrituras == []
    assert bases[BASE_ACADEMIC].commits == 0


async def test_el_nuevo_no_puede_ser_el_original() -> None:
    with pytest.raises(ValueError, match="no puede ser el original"):
        await olvidar_alumno(ALUMNO, _fuentes(_bases()), nuevo=ALUMNO, confirmar=True)


async def test_sin_las_dos_bases_obligatorias_no_arranca() -> None:
    fuentes = _fuentes(_bases())
    fuentes[BASE_CTR] = None

    with pytest.raises(ValueError, match="ctr_store"):
        await olvidar_alumno(ALUMNO, fuentes, confirmar=True)


async def test_las_bases_de_lectura_pueden_faltar_y_quedan_sin_verificar() -> None:
    bases = _bases()
    fuentes = _fuentes(bases, _extra_sin_nada)
    fuentes[BASE_CLASSIFIER] = None
    del fuentes[BASE_CONTENT]

    informe = await olvidar_alumno(ALUMNO, fuentes, nuevo=NUEVO, confirmar=True)

    assert _de(informe, BASE_CLASSIFIER).estado == "sin_verificar"
    assert _de(informe, BASE_CONTENT).estado == "sin_verificar"
    assert informe.completo is True


# ── La correccion asistida y los avisos ───────────────────────────────


async def test_lo_que_el_adaptador_deja_pendiente_vuelve_incompleto_el_olvido() -> None:
    async def extra(
        db: Any, original: UUID, nuevo: UUID, confirmar: bool
    ) -> tuple[dict[str, int], list[str]]:
        return {"pdfs_borrados": 1}, ["PDF sin borrar del storage: k2.pdf"]

    informe = await olvidar_alumno(ALUMNO, _fuentes(_bases(), extra), nuevo=NUEVO, confirmar=True)

    academica = _de(informe, BASE_ACADEMIC)
    assert academica.conteos["pdfs_borrados"] == 1
    assert academica.pendientes == ["PDF sin borrar del storage: k2.pdf"]
    assert informe.completo is False


async def test_sin_adaptador_las_entregas_quedan_como_pendientes_y_no_como_exito() -> None:
    # Un informe exitoso con el codigo del alumno todavia en la base es lo que
    # este procedimiento no puede volver a hacer.
    informe = await olvidar_alumno(ALUMNO, _fuentes(_bases()), nuevo=NUEVO, confirmar=True)

    pendientes = _de(informe, BASE_ACADEMIC).pendientes
    assert any(p.startswith("entrega_artefactos: 2 fila(s) sin tratar") for p in pendientes)
    assert any(p.startswith("entregas: 2 fila(s) sin tratar") for p in pendientes)
    assert informe.completo is False


async def test_los_eventos_que_conservan_el_pseudonimo_original_se_avisan() -> None:
    informe = await olvidar_alumno(
        ALUMNO, _fuentes(_bases(), _extra_sin_nada), nuevo=NUEVO, confirmar=True
    )

    ctr = _de(informe, BASE_CTR)
    assert ctr.conteos["eventos_con_el_pseudonimo_original"] == 2
    assert any("inmutables (ADR-010)" in a for a in ctr.avisos)
    # Es un limite del diseno, no algo que se cierre reintentando.
    assert ctr.pendientes == []


async def test_sin_ninguna_fila_el_informe_dice_que_no_encontro_nada() -> None:
    bases = {b: BaseFalsa(b, filas=0) for b in ORDEN_BASES}

    informe = await olvidar_alumno(
        ALUMNO, _fuentes(bases, _extra_sin_nada), nuevo=NUEVO, confirmar=True
    )

    assert informe.sin_datos is True


# ── El script ─────────────────────────────────────────────────────────


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "olvidar_alumno_script", RAIZ / "scripts" / "olvidar-alumno.py"
    )
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


SCRIPT = _script()
_VARIABLES = (
    "OLVIDO_ACADEMIC_DB_URL",
    "OLVIDO_CTR_DB_URL",
    "OLVIDO_CLASSIFIER_DB_URL",
    "OLVIDO_CONTENT_DB_URL",
)


@pytest.fixture
def con_bases_falsas(monkeypatch: pytest.MonkeyPatch) -> dict[str, BaseFalsa]:
    """El script completo, con las cuatro bases reemplazadas por falsas."""
    bases = _bases()
    for var in _VARIABLES:
        monkeypatch.setenv(var, "postgresql+asyncpg://no-se-usa/x")

    def armar(tenant_id: UUID, urls: dict[str, str | None]) -> tuple[dict[str, Any], list[Any]]:
        assert tenant_id == TENANT
        return _fuentes(bases, _extra_sin_nada), []

    monkeypatch.setattr(SCRIPT, "armar_fuentes", armar)
    return bases


async def test_el_script_no_escribe_sin_confirmar(
    con_bases_falsas: dict[str, BaseFalsa], capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = await SCRIPT.main([str(ALUMNO), str(TENANT)])

    assert codigo == 0
    assert all(b.escrituras == [] for b in con_bases_falsas.values())
    assert "EN SECO" in capsys.readouterr().out


async def test_el_script_con_confirmar_escribe_e_informa_por_base(
    con_bases_falsas: dict[str, BaseFalsa], capsys: pytest.CaptureFixture[str]
) -> None:
    codigo = await SCRIPT.main([str(ALUMNO), str(TENANT), "--confirmar"])

    salida = capsys.readouterr().out
    assert codigo == 0
    assert con_bases_falsas[BASE_ACADEMIC].escrituras
    assert con_bases_falsas[BASE_CTR].escrituras
    for base in ORDEN_BASES:
        assert f"[{base}] OK" in salida
    assert "ESTADO: completo" in salida
    # La consola de Windows (cp1252) no imprime otra cosa que ASCII.
    assert salida.isascii()


async def test_el_script_dice_como_retomar_cuando_una_base_falla(
    con_bases_falsas: dict[str, BaseFalsa], capsys: pytest.CaptureFixture[str]
) -> None:
    con_bases_falsas[BASE_CTR].falla_en = "UPDATE episodes"

    codigo = await SCRIPT.main(
        [str(ALUMNO), str(TENANT), "--confirmar", "--nuevo-seudonimo", str(NUEVO)]
    )

    salida = capsys.readouterr().out
    assert codigo == 1
    assert "[ctr_store] FALLO" in salida
    assert f"--nuevo-seudonimo {NUEVO}" in salida
    assert "ESTADO: INCOMPLETO" in salida


async def test_el_script_no_arranca_sin_las_urls_obligatorias(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for var in _VARIABLES:
        monkeypatch.delenv(var, raising=False)
    # La URL del servicio no sirve de reemplazo: es una operacion administrativa.
    monkeypatch.setenv("ACADEMIC_DB_URL", "postgresql+asyncpg://no-se-usa/x")

    codigo = await SCRIPT.main([str(ALUMNO), str(TENANT), "--confirmar"])

    assert codigo == 3
    error = capsys.readouterr().err
    assert "OLVIDO_ACADEMIC_DB_URL" in error and "OLVIDO_CTR_DB_URL" in error


@pytest.mark.parametrize(
    "argumentos",
    [
        [],
        [str(ALUMNO)],
        ["no-es-un-uuid", str(TENANT)],
        [str(ALUMNO), str(TENANT), "--confirmar", "--dry-run"],
        # Un uuid5 es el pseudonimo de una cuenta real, no el que genera el script.
        [str(ALUMNO), str(TENANT), "--nuevo-seudonimo", str(ALUMNO)],
    ],
)
async def test_el_script_rechaza_argumentos_incorrectos(
    argumentos: list[str], con_bases_falsas: dict[str, BaseFalsa]
) -> None:
    assert await SCRIPT.main(argumentos) == 2
    assert all(b.sentencias == [] for b in con_bases_falsas.values())


async def test_el_script_no_escribe_si_no_puede_entrar_a_una_base(
    con_bases_falsas: dict[str, BaseFalsa],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def caidas(engines: list[Any]) -> list[str]:
        return ["ctr_store: ConnectionRefusedError"]

    monkeypatch.setattr(SCRIPT, "probar_conexiones", caidas)

    codigo = await SCRIPT.main([str(ALUMNO), str(TENANT), "--confirmar"])

    assert codigo == 3
    assert all(b.sentencias == [] for b in con_bases_falsas.values())
    assert "No se escribio nada" in capsys.readouterr().err


def test_la_copia_en_activeia_queda_pendiente_solo_si_hay_entregas_alla() -> None:
    assert SCRIPT._pendientes_externos([], None) == []
    assert SCRIPT._pendientes_externos(["e-1"], True) == []
    for no_borrado in (None, False):
        pendientes = SCRIPT._pendientes_externos(["e-1"], no_borrado)
        assert len(pendientes) == 1 and "e-1" in pendientes[0]


def test_un_pseudonimo_nuevo_al_azar_es_uuid4() -> None:
    # El script solo acepta retomar con un uuid4: es lo que genera.
    assert uuid4().version == 4
    assert ALUMNO.version == 5
