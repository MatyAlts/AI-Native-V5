"""El inventario del olvido conoce todas las tablas con datos de una persona.

Guarda sobre los MODELOS, sin base de datos (ANV5-PRIV-001). El procedimiento
de olvido quedo desactualizado una vez porque el modelo de datos crecio y nadie
lo acompano: una tabla nueva con `student_pseudonym` (o con otra columna que
identifica a una persona) tiene que entrar a `INVENTARIO_OLVIDO` con su
decision, o este archivo falla.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
import sys
from pathlib import Path

from platform_ops.privacy import (
    BASE_ACADEMIC,
    BASE_CLASSIFIER,
    BASE_CONTENT,
    BASE_CTR,
    BASES_OBLIGATORIAS,
    FUERA_DE_ALCANCE,
    INMUTABLE,
    INVENTARIO_OLVIDO,
    ORDEN_BASES,
    PASOS_OLVIDO,
    TRATAMIENTOS_QUE_ESCRIBEN,
)

RAIZ = Path(__file__).resolve().parents[3]

# Paquete de modelos de cada servicio y la base donde viven sus tablas.
MODELOS = {
    "academic_service.models": ("academic-service", BASE_ACADEMIC),
    "evaluation_service.models": ("evaluation-service", BASE_ACADEMIC),
    "ai_gateway.services.byok": ("ai-gateway", BASE_ACADEMIC),
    "ctr_service.models": ("ctr-service", BASE_CTR),
    "classifier_service.models": ("classifier-service", BASE_CLASSIFIER),
    "content_service.models": ("content-service", BASE_CONTENT),
}

# Una columna con uno de estos nombres identifica a una persona.
IDENTIFICA_A_UNA_PERSONA = re.compile(
    r"pseudonym|user_id|email|full_name|_by$|_por$|^rater_id$|^reviewer_id$"
)


def _columnas_por_tabla() -> dict[tuple[str, str], set[str]]:
    """`{(base, tabla): columnas}` de todos los modelos del repo."""
    tablas: dict[tuple[str, str], set[str]] = {}
    for paquete, (servicio, base) in MODELOS.items():
        src = str(RAIZ / "apps" / servicio / "src")
        if src not in sys.path:
            sys.path.insert(0, src)
        modulos = [importlib.import_module(paquete)]
        # Cada submodulo, no solo lo que exporta el `__init__`: hay modelos
        # (correcciones_ia, activeia) que no estan en el `__all__`.
        for info in pkgutil.iter_modules(getattr(modulos[0], "__path__", [])):
            modulos.append(importlib.import_module(f"{paquete}.{info.name}"))
        for modulo in modulos:
            for objeto in vars(modulo).values():
                tabla = getattr(objeto, "__table__", None)
                if isinstance(objeto, type) and tabla is not None:
                    tablas[(base, tabla.name)] = {c.name for c in tabla.columns}
    return tablas


TABLAS = _columnas_por_tabla()
INVENTARIO = {(t.base, t.tabla): t for t in INVENTARIO_OLVIDO}


def test_los_modelos_se_cargaron() -> None:
    # Si un import fallara en silencio, el resto del archivo no probaria nada.
    for esperada in (
        (BASE_ACADEMIC, "student_profiles"),
        (BASE_ACADEMIC, "correcciones_ia"),
        (BASE_ACADEMIC, "activeia_credenciales"),
        (BASE_ACADEMIC, "byok_keys"),
        (BASE_CTR, "episodes"),
        (BASE_CLASSIFIER, "estudio_membresia"),
        (BASE_CONTENT, "materiales"),
    ):
        assert esperada in TABLAS, esperada


def test_toda_tabla_con_student_pseudonym_tiene_un_tratamiento_que_escribe() -> None:
    con_pseudonimo = {clave for clave, cols in TABLAS.items() if "student_pseudonym" in cols}

    assert con_pseudonimo, "ningun modelo tiene student_pseudonym: el test no probo nada"
    for clave in sorted(con_pseudonimo):
        assert clave in INVENTARIO, (
            f"{clave[0]}.{clave[1]} tiene student_pseudonym y el olvido no la conoce: "
            "agregala a INVENTARIO_OLVIDO y a PASOS_OLVIDO (platform_ops/privacy.py)"
        )
        assert INVENTARIO[clave].tratamiento in TRATAMIENTOS_QUE_ESCRIBEN, clave


def test_toda_tabla_que_identifica_a_una_persona_esta_declarada() -> None:
    sin_declarar = sorted(
        (base, tabla, sorted(c for c in cols if IDENTIFICA_A_UNA_PERSONA.search(c)))
        for (base, tabla), cols in TABLAS.items()
        if any(IDENTIFICA_A_UNA_PERSONA.search(c) for c in cols) and (base, tabla) not in INVENTARIO
    )

    assert not sin_declarar, (
        "tablas con columnas que identifican a una persona y sin decision en "
        f"INVENTARIO_OLVIDO: {sin_declarar}"
    )


def test_el_inventario_no_nombra_tablas_que_ya_no_existen() -> None:
    assert not sorted(set(INVENTARIO) - set(TABLAS))
    assert len(INVENTARIO) == len(INVENTARIO_OLVIDO), "hay una tabla repetida en el inventario"


def test_cada_tabla_que_se_escribe_tiene_su_paso_y_en_su_base() -> None:
    escritas = {(p.base, p.tabla) for p in PASOS_OLVIDO if p.aplicar is not None or p.por_adaptador}
    declaradas = {
        clave for clave, t in INVENTARIO.items() if t.tratamiento in TRATAMIENTOS_QUE_ESCRIBEN
    }

    assert escritas == declaradas


def test_ningun_paso_nombra_una_tabla_de_otra_base() -> None:
    # El defecto original: `episodes` consultada en `academic_main`.
    for paso in PASOS_OLVIDO:
        assert (paso.base, paso.tabla) in TABLAS, (paso.base, paso.tabla)
        for sql in (paso.contar, paso.aplicar or ""):
            for tabla in re.findall(r"\b(?:FROM|UPDATE|JOIN|INTO)\s+([a-z_]+)", sql):
                assert (paso.base, tabla) in TABLAS, f"{paso.clave}: {tabla} no vive en {paso.base}"


def test_ningun_paso_escribe_en_events_ni_en_lo_que_esta_fuera_de_alcance() -> None:
    for paso in PASOS_OLVIDO:
        decision = INVENTARIO[(paso.base, paso.tabla)].tratamiento
        if decision in (INMUTABLE, FUERA_DE_ALCANCE):
            assert paso.aplicar is None and not paso.por_adaptador, paso.clave
    assert INVENTARIO[(BASE_CTR, "events")].tratamiento == INMUTABLE
    assert not re.search(
        r"\b(UPDATE|DELETE FROM|TRUNCATE)\s+events\b",
        " ".join(p.aplicar or "" for p in PASOS_OLVIDO),
    )


def test_solo_se_escribe_en_las_bases_obligatorias() -> None:
    con_escritura = {p.base for p in PASOS_OLVIDO if p.aplicar is not None or p.por_adaptador}

    assert con_escritura == BASES_OBLIGATORIAS
    assert set(ORDEN_BASES) == {BASE_ACADEMIC, BASE_CTR, BASE_CLASSIFIER, BASE_CONTENT}


def test_toda_sentencia_filtra_por_tenant() -> None:
    # La credencial del olvido puede saltear el RLS (rol de migracion): el
    # filtro por tenant va escrito en cada sentencia.
    for paso in PASOS_OLVIDO:
        for sql in (paso.contar, paso.aplicar or ""):
            if sql:
                assert "tenant_id = :t" in sql, paso.clave
