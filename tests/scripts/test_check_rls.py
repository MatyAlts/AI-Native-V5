"""Pruebas de la validacion de expresiones de policy de scripts/check-rls.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_RUTA = Path(__file__).resolve().parents[2] / "scripts" / "check-rls.py"
_spec = importlib.util.spec_from_file_location("check_rls", _RUTA)
assert _spec is not None and _spec.loader is not None
check_rls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_rls)

# Expresiones tal como las devuelve pg_policies sobre las migraciones reales.
CON_TRUE = "(tenant_id = (current_setting('app.current_tenant'::text, true))::uuid)"
SIN_TRUE = "(tenant_id = (current_setting('app.current_tenant'::text))::uuid)"
COMO_TEXTO = "((tenant_id)::text = current_setting('app.current_tenant'::text, true))"


@pytest.mark.parametrize("expr", [CON_TRUE, SIN_TRUE, COMO_TEXTO])
def test_la_policy_de_tenant_pasa(expr: str) -> None:
    assert check_rls.evaluar_policies("t", [("tenant_isolation", expr, None)]) == []


def test_with_check_igual_a_la_expresion_pasa() -> None:
    assert check_rls.evaluar_policies("events", [("p", COMO_TEXTO, COMO_TEXTO)]) == []


@pytest.mark.parametrize(
    "expr",
    [
        "true",
        "(tenant_id IS NOT NULL)",
        "((tenant_id = (current_setting('app.current_tenant'::text, true))::uuid) OR true)",
        "(current_setting('app.current_tenant'::text, true) IS NOT NULL)",
        "(tenant_id = (current_setting('app.otro'::text, true))::uuid)",
        None,
    ],
)
def test_una_policy_abierta_falla(expr: str | None) -> None:
    problemas = check_rls.evaluar_policies("t", [("tenant_isolation", expr, None)])
    assert problemas


def test_with_check_abierto_falla() -> None:
    assert check_rls.evaluar_policies("t", [("p", CON_TRUE, "true")])


def test_una_policy_extra_no_declarada_falla() -> None:
    problemas = check_rls.evaluar_policies(
        "t", [("tenant_isolation", CON_TRUE, None), ("extra", "true", None)]
    )
    assert len(problemas) == 1 and "extra" in problemas[0]


def test_una_policy_adicional_declarada_pasa() -> None:
    adicional = "(current_setting('app.reconciliador'::text, true) = 'on'::text)"
    assert (
        check_rls.evaluar_policies(
            "correcciones_ia",
            [
                ("tenant_isolation", CON_TRUE, None),
                ("correcciones_ia_reconciliador_lectura", adicional, None),
            ],
        )
        == []
    )


def test_la_adicional_declarada_en_otra_tabla_falla() -> None:
    adicional = "(current_setting('app.reconciliador'::text, true) = 'on'::text)"
    assert check_rls.evaluar_policies(
        "otra",
        [
            ("tenant_isolation", CON_TRUE, None),
            ("correcciones_ia_reconciliador_lectura", adicional, None),
        ],
    )


def test_solo_la_adicional_sin_policy_de_tenant_falla() -> None:
    adicional = "(current_setting('app.reconciliador'::text, true) = 'on'::text)"
    problemas = check_rls.evaluar_policies(
        "correcciones_ia", [("correcciones_ia_reconciliador_lectura", adicional, None)]
    )
    assert any("ninguna policy" in p for p in problemas)


def test_sin_policies_no_agrega_problemas_de_expresion() -> None:
    # La ausencia de policy ya la informa check_database ("sin policy RLS").
    assert check_rls.evaluar_policies("t", []) == []
