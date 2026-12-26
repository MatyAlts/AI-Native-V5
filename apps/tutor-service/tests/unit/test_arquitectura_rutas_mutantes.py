"""Toda ruta de escritura del tutor-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

Acá casi todo es `Propio`: cada ruta escribe sobre un episodio y solo puede
hacerlo su alumno. El control es `TutorCore.sesion_del_emisor`. Que un episodio
ajeno responde 403 lo prueba `test_pertenencia_ataque.py`; este test cuida que
ninguna ruta nueva quede afuera.
"""

from __future__ import annotations

from platform_test_utils.rutas_mutantes import (
    Control,
    Membresia,
    Propio,
    Reglas,
    errores_de_arquitectura,
)
from tutor_service.main import app

_EP = "/api/v1/episodes/{episode_id}"
_MOTIVO = "solo escribe sobre un episodio del que llama"

# El handler llama a `sesion_del_emisor` directamente.
_EMISOR = Propio(_MOTIVO, helper="sesion_del_emisor")
# El handler emite por `_emitir_con_heal`, que llama a `sesion_del_emisor`.
_EVENTO = Propio(
    _MOTIVO, helper="sesion_del_emisor", en="tutor_service.routes.episodes:_emitir_con_heal"
)

RUTAS: dict[str, Control] = {
    # `TutorCore.open_episode` pregunta al academic-service si quien abre está
    # inscripto en la comisión o es de su equipo docente.
    "POST /api/v1/episodes": Membresia(
        "_assert_acceso_a_la_comision",
        en="tutor_service.services.tutor_core:TutorCore.open_episode",
    ),
    f"POST {_EP}/message": _EMISOR,
    f"POST {_EP}/close": _EMISOR,
    f"POST {_EP}/abandoned": Propio(
        _MOTIVO,
        helper="sesion_del_emisor",
        en="tutor_service.services.tutor_core:TutorCore.record_episodio_abandonado",
    ),
    # Estas dos comparan el dueño dentro de `TutorCore` (`resume_episode` y
    # `record_reflexion_completada`), sin helper: el handler les pasa `user.id`.
    f"POST {_EP}/resume": Propio(_MOTIVO + "; el dueño se compara en `TutorCore.resume_episode`"),
    f"POST {_EP}/reflection": Propio(
        _MOTIVO + "; el dueño se compara en `TutorCore.record_reflexion_completada`"
    ),
    f"POST {_EP}/run-tests": _EVENTO,
    f"POST {_EP}/events/codigo_ejecutado": _EVENTO,
    f"POST {_EP}/events/edicion_codigo": _EVENTO,
    f"POST {_EP}/events/lectura_enunciado": _EVENTO,
    f"POST {_EP}/events/anotacion_creada": _EVENTO,
    f"POST {_EP}/events/pestana_perdida": _EVENTO,
    f"POST {_EP}/events/pestana_recuperada": _EVENTO,
    f"POST {_EP}/events/copia_intentada": _EVENTO,
    f"POST {_EP}/events/pega_intentada": _EVENTO,
}

REGLAS = Reglas(
    helpers_de_membresia=frozenset({"_assert_acceso_a_la_comision"}),
    helpers_de_propiedad=frozenset({"sesion_del_emisor"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
