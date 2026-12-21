"""Toda ruta de escritura del classifier-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

Dos familias de membresía:
- La de la comisión: `assert_docente_de_comision` (`usuarios_comision`), y
  para clasificar, la lectura del episodio en el ctr-service, que deja pasar al
  dueño, al staff de la comisión y a la supervisión.
- La del estudio de codificación ciega (ADR-063): cada ruta resuelve la
  membresía del que llama en el estudio, por rol de investigador o codificador.

`require_role` y `require_gateway_auth` no cuentan.
"""

from __future__ import annotations

from classifier_service.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Membresia,
    Reglas,
    SupervisionRol,
    errores_de_arquitectura,
)

_EST = "/api/v1/interrater/estudios/{clave}"
_DOCENTE_DE_LA_COMISION = Membresia("assert_docente_de_comision")
# Supervisión, o investigador del estudio.
_GESTIONA_EL_ESTUDIO = Membresia("_estudio_para_gestionar")
_INVESTIGADOR = Membresia("investigador_con_estudio_bloqueado")
_CODIFICADOR = Membresia("bloquear_para_codificar")

RUTAS: dict[str, Control] = {
    # ── Clasificación y revisión ──────────────────────────────────────
    "POST /api/v1/classify_episode/{episode_id}": Membresia(
        "_fetch_episode_from_ctr",
        en="classifier_service.routes.classify_ep:clasificar_episodio",
    ),
    "POST /api/v1/classifications/{episode_id}/review": _DOCENTE_DE_LA_COMISION,
    "POST /api/v1/interrater/ratings": _DOCENTE_DE_LA_COMISION,
    # ── Estudio de codificación ciega ─────────────────────────────────
    "POST /api/v1/interrater/estudios": SupervisionRol("_es_admin"),
    f"POST {_EST}/membresias": _GESTIONA_EL_ESTUDIO,
    f"DELETE {_EST}/membresias/{{membresia_id}}": _GESTIONA_EL_ESTUDIO,
    f"POST {_EST}/codebook": _INVESTIGADOR,
    f"PUT {_EST}/codebook/{{etiqueta}}": _INVESTIGADOR,
    f"POST {_EST}/codebook/{{etiqueta}}/congelar": _INVESTIGADOR,
    f"PUT {_EST}/codebook-vigente": _INVESTIGADOR,
    f"POST {_EST}/muestra": _INVESTIGADOR,
    f"POST {_EST}/enunciados": _INVESTIGADOR,
    f"POST {_EST}/enunciados/{{enunciado_id}}/revision": _INVESTIGADOR,
    f"POST {_EST}/codebook/{{etiqueta}}/anclas": _INVESTIGADOR,
    f"PUT {_EST}/codebook/{{etiqueta}}/anclas/{{item_id}}": _INVESTIGADOR,
    f"DELETE {_EST}/codebook/{{etiqueta}}/anclas/{{item_id}}": _INVESTIGADOR,
    f"PUT {_EST}/items/{{item_id}}/mi-etiqueta": _CODIFICADOR,
    f"POST {_EST}/mi-codificacion/cerrar": _CODIFICADOR,
    f"POST {_EST}/entrenamiento/{{item_id}}/respuesta": Membresia("require_membresia"),
}

REGLAS = Reglas(
    helpers_de_membresia=frozenset(
        {
            "assert_docente_de_comision",
            "_fetch_episode_from_ctr",
            "_estudio_para_gestionar",
            "investigador_con_estudio_bloqueado",
            "bloquear_para_codificar",
            "require_membresia",
        }
    ),
    helpers_de_supervision=frozenset({"_es_admin"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
