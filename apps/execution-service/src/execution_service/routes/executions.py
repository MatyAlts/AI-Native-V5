"""Endpoints de ejecucion (tareas 3.1 y 3.2).

Asincrono con consulta de estado (D2), no peticion-respuesta bloqueante.

Compilar y arrancar una JVM no es instantaneo, y a eso se le suma la latencia de
red y la cola del sandbox. Con una comision entera ejecutando en la misma
ventana de dos minutos —el caso real, no el peor teorico— una peticion sincrona
deja el editor congelado sin poder distinguir "esta compilando" de "se colgo".
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from execution_service.auth import User, require_role
from execution_service.config import settings
from execution_service.services import execution_store, metrics
from execution_service.services.academic_client import (
    AcademicClient,
    AcademicUnavailableError,
    Ejercicio,
    SinAccesoAlEjercicioError,
)
from execution_service.services.ctr_emitter import build_payload, should_emit
from execution_service.services.execution_store import ExecutionState
from execution_service.services.executor import (
    LENGUAJES_DE_NAVEGADOR,
    CorridaLibre,
    casos_a_ejecutar,
    run_cases,
    run_libre,
    sin_ejecutar,
    to_client_payload,
)
from execution_service.services.quotas import (
    ROL_CORRECCION_IA,
    QuotaUnavailableError,
    check_and_consume,
    soltar_turno,
    tomar_turno,
)
from execution_service.services.result_mapper import RunResult, infrastructure_failure
from execution_service.services.tutor_client import (
    EpisodioAjenoError,
    EpisodioDelUsuario,
    EpisodioNoEncontradoError,
    TutorClient,
    TutorUnavailableError,
)

router = APIRouter(prefix="/api/v1/executions", tags=["executions"])

logger = logging.getLogger(__name__)

_ROLES = ("estudiante", "docente", "docente_admin", "jtp", "auxiliar", "superadmin")

# Corridas aceptadas y sin terminar en este proceso (corriendo o esperando lugar
# en el sandbox). El servicio corre con UNA replica (ver el compose de
# produccion), asi que un contador en memoria alcanza. Acota la cola: sin el,
# `BackgroundTasks` aceptaba pedidos sin limite y todos esperaban el semaforo
# del runner.
_en_curso = 0


def unidades_de_cuota(req: ExecutionRequest, ejercicio: Ejercicio) -> int:
    """Unidades que consume el pedido: una por caso que va a ejecutar.

    Minimo 1: la corrida libre ejecuta el programa una vez, y un pedido que no
    corre nada (lenguaje de navegador dentro de un episodio, ejercicio sin
    casos) igual cuenta como un pedido.
    """
    if req.modo == "libre":
        return 1
    if ejercicio.language in LENGUAJES_DE_NAVEGADOR and req.episode_id is not None:
        return 1
    return max(1, casos_a_ejecutar(ejercicio))


class ExecutionRequest(BaseModel):
    ejercicio_id: UUID
    source_code: str = Field(min_length=1, max_length=100_000)
    # Para la habilitacion progresiva (9.3). Opcional: sin lista configurada el
    # servicio esta habilitado para todas y este campo no se mira.
    comision_id: UUID | None = None
    # Episodio al que pertenece la corrida (tarea 5.1). Sin esto no hay a que
    # cadena adjuntar `tests_ejecutados`, y era la razon de fondo por la que el
    # emisor nunca se cableo: `ctr_emitter` armaba el payload y no habia destino.
    #
    # Opcional a proposito: el panel del docente prueba ejercicios FUERA de un
    # episodio, y esa corrida no es actividad de ningun alumno — no debe generar
    # evento. `None` => no se emite.
    episode_id: UUID | None = None
    # "tests" corre los casos del ejercicio; "libre" corre el programa una sola
    # vez con `stdin` y devuelve su salida, sin evaluar nada.
    #
    # Existe porque en un lenguaje remoto "Ejecutar" y "Probar" eran la MISMA
    # llamada: el navegador no tiene runtime de Java, asi que la unica corrida
    # posible era contra los casos. El alumno de Python puede escribir, correr y
    # ver que sale; el de Java no tenia ese ciclo. Ahora "Ejecutar" manda
    # `libre` y "Probar" manda `tests`.
    #
    # Default `tests` para no cambiarle el significado a ningun cliente viejo:
    # una request sin el campo se comporta EXACTAMENTE como antes.
    modo: Literal["tests", "libre"] = "tests"
    # Entrada por adelantado, no interactiva. En Python el `input()` se
    # intercepta en el navegador y se le pregunta al alumno en el momento; un
    # contenedor efimero no tiene canal de vuelta, asi que lo que el programa
    # vaya a leer tiene que viajar entero con la request.
    stdin: str = Field(default="", max_length=10_000)


class ExecutionAccepted(BaseModel):
    execution_id: UUID
    state: str
    quota_remaining: int


def datos_para_emitir(
    *,
    modo: str,
    episode_id: UUID | None,
    run: RunResult | None,
    ejercicio: Ejercicio | None,
) -> tuple[UUID, RunResult, Ejercicio] | None:
    """Los datos para emitir `tests_ejecutados`, o `None` si no corresponde.

    Devuelve la tupla en vez de un `bool` para que la decision y la prueba de
    que los datos existen sean el MISMO acto. Con un booleano el llamador
    quedaba sabiendo que puede emitir pero sin poder demostrarselo al type
    checker —mypy no cruza el limite de la funcion— y la salida facil ahi es un
    `assert` que calla al chequeador sin agregar garantia. Asi el `if` estrecha
    los tipos de verdad.

    Vive fuera de `_run_and_store` a proposito. Adentro, la decision dependia
    de variables locales que ningun test podia armar, y eso tuvo una
    consecuencia concreta: el 2026-08-28 se verifico con un mutante que sacar
    el termino del modo **no mataba ningun test**. La propiedad se sostenia por
    accidente —en modo libre `run` queda en `None` y el `run is not None`
    cortaba primero— y no por decision. Un refactor que hiciera a `run_libre`
    devolver un `RunResult` la habria borrado en silencio.

    Los cuatro terminos, y que tapa cada uno:

    - `modo != "libre"`: una corrida libre no evaluo nada. Su payload lleva
      `failed=0` porque no hubo casos, no porque el alumno los haya pasado, y
      el labeler v1.2.0 no distingue esas dos cosas: lee `failed == 0` y
      etiqueta N4, el nivel mas alto del modelo.
    - `episode_id is not None`: el panel del docente prueba ejercicios fuera de
      todo episodio. Esa corrida no es actividad de ningun alumno.
    - `run is not None`: sin corrida no hay conteos.
    - `should_emit(run)`: el guard anti-inflacion. Cubre el sandbox caido y la
      corrida vacia. Ver `ctr_emitter`.

    Ninguno es redundante, aunque hoy dos de ellos se solapen. Cada uno tapa
    una forma distinta de que un episodio quede mal nivelado en los datos de la
    tesis, y el solapamiento es lo que hace que sacar uno no se note.
    """
    if modo == "libre":
        return None
    if episode_id is None or run is None or ejercicio is None:
        return None
    if not should_emit(run):
        return None
    return (episode_id, run, ejercicio)


def _payload_libre(libre: CorridaLibre) -> dict[str, Any]:
    """Payload de una corrida libre, con la MISMA forma que el de tests.

    Comparte las claves (`outcome`, `total`, `passed`, `failed`, `cases`,
    `compile_output`) para que el cliente no tenga que ramificar al leer el
    GET, y los tres conteos van en cero **porque no se evaluo nada** — no
    porque haya fallado. Esa distincion la lleva `modo`, no los numeros.

    Nada de esto llega al labeler: la corrida libre no emite
    `tests_ejecutados`. Si algun dia alguien cablea este payload a un emisor,
    el `failed=0` de acá vuelve a significar "aprobo todo". Es el motivo por el
    que el candado esta en la ruta y ademas el tipo es distinto.
    """
    if not libre.ejecutado:
        return {
            "outcome": "completed",
            "total": 0,
            "passed": 0,
            "failed": 0,
            "cases": [],
            "compile_output": "",
            "modo": "libre",
            "stdout": "",
            "stderr": libre.stderr,
            "exit_code": 0,
            "timed_out": False,
            "sin_runtime": True,
        }
    return {
        "outcome": "completed",
        "total": 0,
        "passed": 0,
        "failed": 0,
        "cases": [],
        # El error de compilacion va en su campo de siempre: es donde el
        # cliente ya lo busca, y una corrida libre que no compila es
        # exactamente el caso en que el alumno mas necesita verlo.
        "compile_output": libre.stderr if libre.compile_failed else "",
        "modo": "libre",
        "stdout": libre.stdout,
        "stderr": libre.stderr,
        "exit_code": libre.exit_code,
        "timed_out": libre.timed_out,
        "sin_runtime": False,
    }


async def _correr_y_liberar(
    execution_id: UUID,
    *,
    req: ExecutionRequest,
    user: User,
    ejercicio: Ejercicio,
    correccion: bool,
) -> None:
    """Corre la ejecucion y, pase lo que pase, libera el turno del usuario y
    el lugar en la cola del servicio.

    Se libera ANTES de publicar el resultado: el cliente que esta consultando
    (el editor, o la correccion con IA, que pide la corrida siguiente apenas ve
    esta terminada) no puede encontrarse con su propio turno todavia tomado.
    """
    liberado = False

    async def _liberar() -> None:
        global _en_curso
        nonlocal liberado
        if liberado:
            return
        liberado = True
        _en_curso -= 1
        await soltar_turno(tenant_id=user.tenant_id, user_id=user.id, correccion=correccion)

    try:
        await _run_and_store(
            execution_id, req=req, user=user, ejercicio=ejercicio, antes_de_publicar=_liberar
        )
    finally:
        await _liberar()


async def _run_and_store(
    execution_id: UUID,
    *,
    req: ExecutionRequest,
    user: User,
    ejercicio: Ejercicio | None = None,
    antes_de_publicar: Callable[[], Awaitable[None]] | None = None,
) -> None:
    """Corre la ejecucion y persiste el resultado. Nunca propaga excepciones.

    Es una tarea de fondo: si explota, nadie la ve. Cualquier fallo se guarda
    como resultado de infraestructura para que el cliente lo lea en el GET.

    `ejercicio` llega ya leido desde la ruta, que lo necesita para cobrar la
    cuota por caso. Sin el se lee aca.

    `antes_de_publicar` se llama justo antes de guardar el resultado final.
    """
    import time as _time

    started = _time.perf_counter()
    metrics.record_started()
    outcome = "infrastructure_failure"
    # Solo quedan no-None si la corrida llego a ejecutarse de verdad. Es la
    # condicion para emitir: sin `ejercicio` no se sabe que casos eran ocultos,
    # y sin `run` no hay conteos.
    run: RunResult | None = None
    try:
        await execution_store.put(
            execution_id,
            state=ExecutionState.RUNNING,
            owner_id=user.id,
            tenant_id=user.tenant_id,
        )
        if ejercicio is None:
            ejercicio = await AcademicClient().get_ejercicio(req.ejercicio_id, user.tenant_id)
        if ejercicio.language in LENGUAJES_DE_NAVEGADOR and req.episode_id is not None:
            # HU-015, C11 (y HU-030, C08 para PSeInt). Python y PSeInt se
            # ejecutan server-side SOLO para la correccion con IA, que llega sin
            # episodio. Dentro de un episodio el alumno prueba en el navegador
            # (Pyodide, o el interprete de `packages/pseint`) y ese es el evento
            # que vale: correrlo
            # aca tambien gastaria un cupo del sandbox y podria emitir un
            # segundo `tests_ejecutados` sobre la misma accion. `run` queda en
            # None: no hay nada que emitir.
            if req.modo == "libre":
                payload = _payload_libre(
                    CorridaLibre(
                        stdout="",
                        stderr=(
                            "Este lenguaje se ejecuta en el navegador: dentro de un "
                            "episodio el servidor no lo corre."
                        ),
                        exit_code=0,
                        timed_out=False,
                        compile_failed=False,
                        ejecutado=False,
                    )
                )
            else:
                payload = to_client_payload(sin_ejecutar(ejercicio), ejercicio)
            outcome = "completed"
        elif req.modo == "libre":
            # `run` queda en None a proposito: sin `RunResult` no hay conteos
            # que puedan filtrarse al emisor, aunque alguien toque el `if` de
            # mas abajo. El tipo distinto de `CorridaLibre` es la otra mitad de
            # esa barrera.
            libre = await run_libre(
                source_code=req.source_code,
                language=ejercicio.language,
                stdin=req.stdin,
            )
            payload = _payload_libre(libre)
            outcome = "completed"
        else:
            run = await run_cases(source_code=req.source_code, ejercicio=ejercicio)
            payload = to_client_payload(run, ejercicio)
            outcome = run.outcome.value
    except AcademicUnavailableError as exc:
        logger.warning("execution_academic_unavailable id=%s: %s", execution_id, exc)
        payload = {
            "outcome": "infrastructure_failure",
            "total": 0,
            "passed": 0,
            "failed": 0,
            "cases": [],
            "compile_output": "",
        }
    except Exception as exc:
        logger.exception("execution_failed id=%s", execution_id)
        run = infrastructure_failure(f"{type(exc).__name__}")
        payload = {
            "outcome": run.outcome.value,
            "total": 0,
            "passed": 0,
            "failed": 0,
            "cases": [],
            "compile_output": "",
        }

    ejecucion_ms = int((_time.perf_counter() - started) * 1000)
    metrics.record_finished(outcome=outcome, duration_seconds=_time.perf_counter() - started)

    # Tarea 5.1 — el evento de trazabilidad. Va DESPUES de medir y ANTES de
    # guardar el resultado: emitir es lo unico que el alumno no ve, asi que si
    # falla no puede retrasarle la respuesta ni tumbar la corrida.
    #
    # `should_emit` es el guard anti-inflacion: si no se ejecuto NINGUN caso no
    # se emite, porque el labeler lee `failed == 0` como "paso todo" y etiquetaria
    # N4 —el nivel mas alto del modelo— un episodio donde no corrio nada. Cubre
    # las dos formas de que no corra nada: el sandbox caido
    # (`INFRASTRUCTURE_FAILURE`) y la corrida vacia (ejercicio sin casos, o
    # lenguaje sin runtime con todo `skipped`). Ver `ctr_emitter`.
    #
    # El alumno IGUAL ve el resultado: `to_client_payload` ya se calculo y se
    # guarda mas abajo. Lo unico que no ocurre es el evento CTR.
    a_emitir = datos_para_emitir(
        modo=req.modo, episode_id=req.episode_id, run=run, ejercicio=ejercicio
    )
    if a_emitir is not None:
        episodio_destino, run_emitido, ejercicio_emitido = a_emitir
        await TutorClient().emit_tests_ejecutados(
            episode_id=episodio_destino,
            execution_id=execution_id,
            user_id=user.id,
            tenant_id=user.tenant_id,
            payload=build_payload(
                run_emitido,
                hidden_case_ids={c.id for c in ejercicio_emitido.hidden_cases},
                ejecucion_ms=ejecucion_ms,
                # Informativo (el classifier no lo lee). Java sigue en
                # "docker-java"; un Python con episodio diria "docker-python".
                engine=f"docker-{ejercicio_emitido.language}",
            ),
        )

    if antes_de_publicar is not None:
        await antes_de_publicar()

    try:
        await execution_store.put(
            execution_id,
            state=ExecutionState.DONE,
            owner_id=user.id,
            tenant_id=user.tenant_id,
            result=payload,
        )
    except execution_store.ExecutionStoreUnavailableError:
        logger.exception("execution_result_lost id=%s", execution_id)


# Estados del episodio en los que se ejecuta. Son los que el tutor-service
# acepta reanudar (`TutorCore.resume_episode`): reanudar no emite evento, asi que
# el CTR sigue diciendo `paused` hasta el primer evento posterior, y un alumno
# que retoma y ejecuta enseguida no puede quedar afuera. `closed` no esta: en un
# episodio cerrado el `tests_ejecutados` ya se rechazaba.
_ESTADOS_EJECUTABLES = frozenset({"open", "paused", "integrity_compromised"})


# La espera entre intentos, con nombre propio para que un test la reemplace.
_esperar = asyncio.sleep


async def _buscar_episodio(episode_id: UUID, user: User) -> EpisodioDelUsuario:
    """El episodio, con un reintento corto si todavia no aparece.

    El CTR guarda el `episodio_abierto` de forma asincrona. Un alumno que
    ejecuta apenas abre el ejercicio puede llegar antes que ese evento, y el
    tutor-service responde que el episodio no existe. Se vuelve a preguntar
    despues de cada espera configurada y recien entonces se da por no
    encontrado.

    Solo se reintenta ese caso. Un episodio ajeno y un tutor que no responde
    salen en el primer intento.
    """
    esperas = settings.esperas_reintento_episodio()
    intento = 0
    while True:
        try:
            return await TutorClient().get_episodio(
                episode_id=episode_id, user_id=user.id, tenant_id=user.tenant_id
            )
        except EpisodioAjenoError:
            raise
        except EpisodioNoEncontradoError:
            if intento >= len(esperas):
                raise
            await _esperar(esperas[intento])
            intento += 1


async def _comprobar_episodio(req: ExecutionRequest, user: User, *, no_disponible: str) -> None:
    """Corta el pedido si el episodio no es de quien pide o el ejercicio no es
    el de ese episodio.

    Sin esto, el `episode_id` no ataba nada: el servicio leia cualquier
    ejercicio del tenant con su cuenta de servicio y lo corria con los casos
    ocultos.

    Falla CERRADO, igual que la lectura del ejercicio: si el tutor-service no
    responde, no se ejecuta.
    """
    if req.episode_id is None:
        return
    try:
        episodio = await _buscar_episodio(req.episode_id, user)
    except EpisodioNoEncontradoError as exc:
        # 404 tambien para el episodio ajeno: no se confirma que el id existe.
        logger.warning("execution_episodio_ajeno user=%s episodio=%s", user.id, req.episode_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Episodio no encontrado"
        ) from exc
    except TutorUnavailableError as exc:
        logger.warning("execution_tutor_unavailable user=%s: %s", user.id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=no_disponible
        ) from exc

    if episodio.estado not in _ESTADOS_EJECUTABLES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El episodio ya esta cerrado. Abri el ejercicio de nuevo para ejecutar.",
        )
    if episodio.ejercicio_id != req.ejercicio_id:
        logger.warning(
            "execution_ejercicio_ajeno user=%s episodio=%s ejercicio=%s",
            user.id,
            req.episode_id,
            req.ejercicio_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El ejercicio no corresponde a este episodio.",
        )


@router.post("", response_model=ExecutionAccepted, status_code=status.HTTP_202_ACCEPTED)
async def request_execution(
    req: ExecutionRequest,
    background: BackgroundTasks,
    user: User = Depends(require_role(*_ROLES)),
) -> ExecutionAccepted:
    """Encola una ejecucion y responde de inmediato con su identificador."""
    global _en_curso
    no_disponible = (
        "El servicio de ejecucion no esta disponible en este momento. "
        "Podes seguir escribiendo codigo y consultando al tutor."
    )

    # Habilitacion progresiva / apagado (9.2 y 9.3). Va ANTES que la cuota: si
    # el lenguaje no esta habilitado para esta comision, no se consume nada.
    #
    # Sin excepcion por rol. Antes el personal docente se salteaba el filtro por
    # comision, y se lo reconocia por el rol `docente`: con Clerk ese rol lo trae
    # TODA cuenta, asi que el filtro no se le aplicaba a nadie. Con la lista
    # configurada pasan solo las comisiones listadas, para cualquiera; el panel
    # de prueba del docente tiene que mandar `comision_id` mientras dure.
    if not settings.comision_habilitada(str(req.comision_id) if req.comision_id else None):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "La ejecucion de codigo no esta habilitada para esta comision todavia. "
                "Podes seguir escribiendo codigo y consultando al tutor."
            ),
        )

    # Cola acotada: pasado el tope no se encola. No consume cuota ni turno.
    if _en_curso >= settings.execution_max_in_flight:
        metrics.record_quota_rejection(reason="queue_full")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Hay muchas ejecuciones en curso. Espera unos segundos y volve a intentar. "
                "Podes seguir escribiendo codigo y consultando al tutor."
            ),
        )

    # La correccion con IA (rol interno `correccion_ia`, que solo agrega el
    # evaluation-service) tiene su propio cupo y su propio tope de corridas a la
    # vez (HU-108). Los dos fallan cerrado: el `except` vale para ambos.
    correccion = ROL_CORRECCION_IA in user.roles

    # Una corrida a la vez por usuario (tres para la correccion). Va antes de
    # leer el ejercicio y de cobrar: la que sobra no consume nada.
    try:
        con_turno = await tomar_turno(
            tenant_id=user.tenant_id, user_id=user.id, correccion=correccion
        )
    except QuotaUnavailableError as exc:
        logger.error("quota_unavailable user=%s: %s", user.id, exc)
        metrics.record_quota_rejection(reason="counter_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=no_disponible
        ) from exc
    if not con_turno:
        metrics.record_quota_rejection(reason="concurrent_limit")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "La correccion con IA ya tiene el maximo de ejecuciones en curso."
                if correccion
                else "Ya tenes una ejecucion en curso. Espera a que termine."
            ),
        )

    # Desde aca el turno esta tomado: cualquier salida que no encole lo suelta.
    try:
        # Con episodio, el ejercicio se lee con la cuenta de servicio, que trae
        # los casos ocultos. Antes hay que saber que el episodio es de quien
        # pide y que el ejercicio es el de ese episodio: va antes de leer el
        # ejercicio y de cobrar, asi lo que se rechaza no gasta nada.
        if req.episode_id is not None:
            await _comprobar_episodio(req, user, no_disponible=no_disponible)

        # El ejercicio se lee ANTES de cobrar: la cuota es por caso, y sin el
        # ejercicio no se sabe cuantos casos va a ejecutar el pedido.
        try:
            if req.episode_id is not None or correccion:
                ejercicio = await AcademicClient().get_ejercicio(req.ejercicio_id, user.tenant_id)
            else:
                # Sin episodio (panel de prueba del docente) no hay nada que
                # ate el pedido a un ejercicio: se lee con la identidad de quien
                # pide y el academic-service decide. El staff vigente de la
                # materia recibe el ejercicio entero; el resto, 403 (HU-120).
                ejercicio = await AcademicClient().get_ejercicio(
                    req.ejercicio_id, user.tenant_id, como=user
                )
        except SinAccesoAlEjercicioError as exc:
            # HU-120: no es una caida del academic, es que quien pide no puede
            # leer el ejercicio. Sale antes de cobrar y de encolar.
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No tenes acceso a este ejercicio.",
            ) from exc
        except AcademicUnavailableError as exc:
            logger.warning("execution_academic_unavailable user=%s: %s", user.id, exc)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=no_disponible
            ) from exc

        try:
            decision = await check_and_consume(
                tenant_id=user.tenant_id,
                user_id=user.id,
                correccion=correccion,
                unidades=unidades_de_cuota(req, ejercicio),
            )
        except QuotaUnavailableError as exc:
            # Fallo CERRADO (D5). 503 y no 429: no es que el alumno se paso, es
            # que no podemos garantizar el techo de costo.
            logger.error("quota_unavailable user=%s: %s", user.id, exc)
            metrics.record_quota_rejection(reason="counter_unavailable")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=no_disponible
            ) from exc

        if not decision.allowed:
            metrics.record_quota_rejection(reason="limit_reached")
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=decision.reason
            )

        execution_id = uuid4()
        await execution_store.put(
            execution_id,
            state=ExecutionState.QUEUED,
            owner_id=user.id,
            tenant_id=user.tenant_id,
        )
    except BaseException:
        await soltar_turno(tenant_id=user.tenant_id, user_id=user.id, correccion=correccion)
        raise

    _en_curso += 1
    background.add_task(
        _correr_y_liberar,
        execution_id,
        req=req,
        user=user,
        ejercicio=ejercicio,
        correccion=correccion,
    )

    return ExecutionAccepted(
        execution_id=execution_id,
        state=ExecutionState.QUEUED.value,
        quota_remaining=decision.remaining,
    )


@router.get("/{execution_id}")
async def get_execution(
    execution_id: UUID,
    user: User = Depends(require_role(*_ROLES)),
) -> dict[str, Any]:
    """Estado y resultado de una ejecucion."""
    entry = await execution_store.get(execution_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ejecucion no encontrada")

    # Un id ajeno no alcanza para leer el resultado de otro alumno. Se responde
    # 404 y no 403 para no confirmar que el id existe.
    if entry.get("owner_id") != str(user.id) or entry.get("tenant_id") != str(user.tenant_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ejecucion no encontrada")

    return {
        "execution_id": str(execution_id),
        "state": entry["state"],
        "result": entry.get("result"),
    }
