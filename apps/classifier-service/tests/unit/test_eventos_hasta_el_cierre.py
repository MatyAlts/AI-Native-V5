"""HU-066: la cuenta de eventos que deciden si una clasificación se recalcula."""

from __future__ import annotations

from classifier_service.routes.classify_ep import _eventos_hasta_el_cierre


def _ev(seq: int | None, tipo: str = "edicion_codigo") -> dict:
    return {"seq": seq, "event_type": tipo}


def test_sin_cierre_cuentan_todos() -> None:
    assert _eventos_hasta_el_cierre([_ev(0), _ev(1), _ev(2)]) == 3


def test_lo_posterior_al_cierre_no_cuenta() -> None:
    eventos = [_ev(0), _ev(1), _ev(2, "episodio_cerrado"), _ev(3, "reflexion_completada")]
    assert _eventos_hasta_el_cierre(eventos) == 3


def test_un_evento_previo_al_cierre_al_final_de_la_lista_cuenta_por_seq() -> None:
    eventos = [_ev(0), _ev(2, "episodio_cerrado"), _ev(3, "reflexion_completada"), _ev(1)]
    assert _eventos_hasta_el_cierre(eventos) == 3


def test_sin_seq_usa_la_posicion() -> None:
    eventos = [_ev(None), _ev(None, "episodio_cerrado"), _ev(None, "tp_entregada")]
    assert _eventos_hasta_el_cierre(eventos) == 2
