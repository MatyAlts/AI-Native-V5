"""El filtro de Sentry del backend no deja pasar datos en los mensajes."""

from __future__ import annotations

from platform_observability.sentry_filtro import LARGO_MAXIMO, limpiar_evento, limpiar_texto


def test_corta_el_sql_los_parametros_y_el_detalle() -> None:
    texto = (
        "(IntegrityError) duplicate key value violates unique constraint\n"
        "DETAIL:  Key (email)=(ana@uni.edu) already exists.\n"
        "[SQL: INSERT INTO t VALUES ($1)]\n[parameters: ('print(\"mi codigo\")',)]"
    )
    limpio = limpiar_texto(texto)
    assert limpio.startswith("(IntegrityError) duplicate key value")
    for dato in ("ana@uni.edu", "mi codigo", "INSERT INTO"):
        assert dato not in limpio


def test_tapa_valores_de_validacion_correos_y_query() -> None:
    assert "secreto" not in limpiar_texto("1 validation error [input_value='secreto']")
    assert limpiar_texto("sin acceso para ana@uni.edu") == "sin acceso para [correo]"
    assert limpiar_texto("GET /x?studentId=abc fallo") == "GET /x?[omitido] fallo"


def test_acota_el_largo() -> None:
    assert len(limpiar_texto("a" * 1000)) == LARGO_MAXIMO + 3


def test_evento_sin_breadcrumbs_extra_ni_datos_del_pedido() -> None:
    evento = {
        "exception": {"values": [{"type": "ValueError", "value": "mail ana@uni.edu"}]},
        "logentry": {"message": "fallo para %s", "params": ["ana@uni.edu"]},
        "request": {"url": "http://x/y", "data": "codigo", "query_string": "a=1"},
        "breadcrumbs": {"values": [{"message": "codigo"}]},
        "extra": {"prompt": "texto"},
        "tags": {"service": "tutor-service"},
    }
    limpio = limpiar_evento(evento)
    assert limpio["exception"]["values"][0] == {"type": "ValueError", "value": "mail [correo]"}
    assert limpio["logentry"] == {"message": "fallo para %s"}
    assert limpio["request"] == {"url": "http://x/y"}
    assert "breadcrumbs" not in limpio and "extra" not in limpio
    assert limpio["tags"] == {"service": "tutor-service"}
