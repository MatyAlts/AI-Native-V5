"""Corre los test cases del ejercicio contra el artefacto entregado (3.5, 3.6).

**Por qué re-ejecutar en vez de leer la corrida del alumno**: el detalle de
aquélla vive en Redis con `_TTL_SECONDS = 600`, así que a los diez minutos ya
no existe — y el payload que llega al CTR sólo lleva `total/passed/failed`,
sin el detalle por caso. Re-ejecutar además hace la corrección **reproducible**:
el resultado que se le manda a Active-IA se puede volver a producir.

**Por qué antes de contactar a Active-IA** (y no porque corte — desde el 19/08
ya no corta): el resultado viaja CON el envío, así que hay que tenerlo antes. Si el código no compila, la
corrección no puede decir nada útil, y pagarla igual es tirar plata. Se corta
con el error de compilación, que además es la devolución más accionable que
puede recibir el alumno.

El resultado va a `correcciones_ia.tests_snapshot` y viaja en el payload: el
motor cuenta presencia, no vínculo, así que un criterio del tipo "el programa
funciona" necesita algo objetivo detrás.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import httpx
import structlog
from platform_observability import service_token_headers

from evaluation_service.config import settings

log = structlog.get_logger()

# Cuánto esperamos a que el sandbox termine. El wall time por corrida es de
# 10s (ADR-060); con N casos y la cola, 90s es holgado sin ser eterno.
#
# **Bajado de 120 a 90 el 2026-09-03, y es aritmética, no gusto.** El paso 1 de
# una corrección puede consumir, en el peor caso: 30s del POST inicial + este
# presupuesto + una última consulta de 15s. Con 120 eso daba 166,5s de un
# `PRESUPUESTO_TOTAL_S` de 180 — o sea que un sandbox lento se comía el
# presupuesto entero y la corrección moría por cancelación ANTES de pedirle
# nada al motor, sin logear el motivo. Que es exactamente el síntoma que el
# arreglo del presupuesto por reloj vino a cerrar.
#
# Con 90 quedan ~43s para el motor. Sigue siendo justo: la llamada al gateway
# tiene su propio timeout de 90s, así que el peor caso teórico todavía supera
# los 180. Cerrar eso del todo es subir `PRESUPUESTO_TOTAL_S`, y esa es una
# decisión aparte — cambia cuánto espera un docente frente a la pantalla.
_POLL_TIMEOUT_S = 90.0
_POLL_INTERVAL_S = 1.5


class PreEjecucionError(Exception):
    """No se pudo correr los tests. NUNCA se traduce a una nota."""

    def __init__(self, mensaje: str, *, error_code: str = "SANDBOX_ERROR") -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje
        self.error_code = error_code


@dataclass
class ResultadoTests:
    """Lo que se le manda a Active-IA además del código."""

    compila: bool
    total: int = 0
    passed: int = 0
    failed: int = 0
    # Detalle por caso, SIN la salida esperada de los ocultos: lo mismo que
    # aplica al enunciado aplica acá.
    casos: list[dict[str, Any]] = field(default_factory=list)
    error_compilacion: str | None = None
    # `False` cuando el sandbox no ejecutó NINGÚN caso (lenguaje sin runtime:
    # todos `skipped`). No es lo mismo que "falló todo": sin esto la IA leía
    # `total: 0` con casos `paso: false` y le bajaba puntos a código correcto
    # (HU-015, hallazgo F11 de HU-014). Se persiste en `tests_snapshot` para
    # que el docente vea "Pruebas no ejecutadas" junto a la nota sugerida.
    ejecutado: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "compila": self.compila,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "casos": self.casos,
            "error_compilacion": self.error_compilacion,
            "ejecutado": self.ejecutado,
        }


async def correr_tests(
    *,
    ejercicio_id: UUID,
    codigo: str,
    comision_id: UUID,
    headers: dict[str, str],
) -> ResultadoTests:
    """Dispara la ejecución en el sandbox y espera el resultado.

    `headers` lleva la identidad que el execution-service exige. NO se manda
    el `episode_id`: esta corrida no es actividad del alumno —la disparó un
    docente al corregir— y emitir `tests_ejecutados` por ella contaminaría la
    traza cognitiva con un evento que el alumno no produjo.
    """
    base = settings.execution_service_url.rstrip("/")
    # Llamada directa (no pasa por el gateway): sin el token de service-account,
    # un execution-service con `REQUIRE_GATEWAY_SIGNATURE` prendido la rechaza.
    headers = {**headers, **service_token_headers(settings.internal_service_token)}
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            resp = await http.post(
                f"{base}/api/v1/executions",
                headers=headers,
                json={
                    "ejercicio_id": str(ejercicio_id),
                    "source_code": codigo,
                    "comision_id": str(comision_id),
                },
            )
    except httpx.HTTPError as e:
        raise PreEjecucionError(
            f"No se pudo contactar al sandbox: {type(e).__name__}", error_code="SANDBOX_UNREACHABLE"
        ) from e

    if resp.status_code == 429:
        raise PreEjecucionError(
            "El sandbox está sin cuota para ejecutar los tests.", error_code="SANDBOX_QUOTA"
        )
    if resp.status_code == 503:
        raise PreEjecucionError(
            "La ejecución de código está desactivada.", error_code="SANDBOX_DISABLED"
        )
    if resp.status_code != 202:
        raise PreEjecucionError(
            f"El sandbox respondió {resp.status_code}.", error_code="SANDBOX_ERROR"
        )

    execution_id = resp.json()["execution_id"]
    return await _esperar_resultado(base, execution_id, headers)


async def _esperar_resultado(
    base: str, execution_id: str, headers: dict[str, str]
) -> ResultadoTests:
    """Poletea hasta que el sandbox termine, con un presupuesto de RELOJ.

    Total y no por intento: N intentos de 30s son 30s o son diez minutos según
    cuántos hagan falta, y un docente esperando no puede depender de eso.

    **Se mide contra el reloj, no descontando la siesta.** Hasta el 2026-09-03
    esto hacía `restante -= _POLL_INTERVAL_S`, o sea que sólo contaba el
    `sleep` y no lo que tardaba el request — que puede llegar a los 15s de su
    propio timeout. Con las consultas lentas, el bucle daba 80 vueltas de 16,5
    segundos reales cada una (veintidós minutos de reloj) mientras el contador
    creía haber gastado 120.

    El efecto no era "tarda un poco más": el que terminaba cortando era el
    presupuesto de 180s de `con_semaforo_y_presupuesto`, que **cancela sin
    logear el motivo**. Así que un sandbox lento se veía igual que un sandbox
    colgado, y en los dos casos el docente leía "quedó a medias".
    """
    limite = time.monotonic() + _POLL_TIMEOUT_S
    fallos = 0
    while time.monotonic() < limite:
        await asyncio.sleep(_POLL_INTERVAL_S)
        try:
            async with httpx.AsyncClient(timeout=15.0) as http:
                r = await http.get(f"{base}/api/v1/executions/{execution_id}", headers=headers)
        except httpx.HTTPError as e:
            # Un fallo de red suelto no cancela; el presupuesto manda. Pero se
            # LOGEA: tragárselo en silencio hacía que un sandbox inalcanzable
            # se viera exactamente igual que uno que tarda, y las dos cosas se
            # arreglan de formas distintas.
            #
            # **Sólo el primero.** Un `connection refused` falla en
            # milisegundos, así que logear cada vuelta serían ~80 warnings por
            # corrección × 3 concurrentes. El resumen con el total va al salir.
            fallos += 1
            if fallos == 1:
                log.warning(
                    "correccion_sandbox_consulta_fallo",
                    execution_id=execution_id,
                    error=type(e).__name__,
                )
            continue
        if r.status_code != 200:
            continue
        cuerpo = r.json()
        if cuerpo.get("state") in ("done", "DONE"):
            return _mapear(cuerpo.get("result") or {})
        if cuerpo.get("state") in ("error", "ERROR"):
            # Defensivo: `ExecutionState` sólo tiene `queued|running|done`, así
            # que hoy esto no se alcanza. Un fallo del sandbox llega como
            # `state=done` con `outcome=infrastructure_failure`, y lo corta
            # `_mapear`. Se conserva por si el contrato del otro lado crece.
            raise PreEjecucionError("El sandbox terminó con error.", error_code="SANDBOX_ERROR")

    if fallos:
        log.warning(
            "correccion_sandbox_inalcanzable",
            execution_id=execution_id,
            consultas_fallidas=fallos,
        )
    raise PreEjecucionError(
        "El sandbox no devolvió resultado a tiempo.", error_code="SANDBOX_TIMEOUT"
    )


# Tope del texto de error de un caso público que viaja a la corrección.
_ERROR_CASO_MAX = 300


def _mapear_caso(c: dict[str, Any]) -> dict[str, Any]:
    """Un caso del sandbox en la forma que viaja a la corrección.

    `estado` y `error` existen desde HU-079. En la corrida 07 el primer caso
    de PSeInt volvió `status="error"` por tiempo agotado y acá solo se
    guardaba `paso: false` con salida vacía: la IA leyó «falló», inventó un
    motivo y bajó la nota de un TP correcto. Con `estado` el motor distingue
    un `fail` (la salida no coincide) de un `error` (no terminó o se rompió),
    y con `error` sabe por qué.

    El texto del error va SOLO en los públicos: el de un oculto puede traer
    el valor esperado o el nombre de lo que se evalúa (mismo criterio que
    `executor.to_client_payload`, que ya lo manda en `None`).
    """
    estado = str(c.get("status") or "").lower()
    publico = c.get("is_public", True) is not False
    caso: dict[str, Any] = {
        "id": c.get("id"),
        "nombre": c.get("name"),
        "paso": estado == "pass",
        "estado": estado,
        # La salida REAL del alumno sí va: es su código, no el enunciado.
        # Lo que no va es la esperada de un caso oculto.
        "salida_obtenida": str(c.get("got") or "")[:2000],
        "es_publico": publico,
    }
    if estado == "error" and publico:
        caso["error"] = str(c.get("error") or "")[:_ERROR_CASO_MAX] or None
    return caso


def _mapear(result: dict[str, Any]) -> ResultadoTests:
    """Traduce el resultado del sandbox a lo que viaja en la corrección.

    **Las claves son las que el `execution-service` produce de verdad**, y eso
    hay que decirlo porque hasta el 2026-08-27 no lo eran. Esta función leía
    `compile_error`, `test_results`, `passed` por caso y `actual` — ninguna de
    las cuatro existe. El productor es `execution_service.services.executor`
    (`to_client_payload`) y emite `outcome`, `cases`, `status` y `got`.

    Ni una clave coincidía, así que `casos_raw` salía SIEMPRE vacío y, al no
    encontrar `compile_error`, la función salía por el camino feliz. **Toda
    corrección de producción mandaba a Active-IA el mismo objeto:**
    `{"compila": true, "error_compilacion": null, "total": 0, "pasados": 0,
    "casos": []}`. Un alumno cuyo Java no compilaba viajaba como `compila: true`.

    Y rompía la regla de oro del epic por la puerta de atrás: un
    `infrastructure_failure` del sandbox se guarda con `state=done` (ver
    `executions.py`), así que llegaba acá, no matcheaba ninguna clave, y volvía
    como `compila=True` con cero tests. **Un fallo de infraestructura entraba
    como evidencia positiva sobre la que el motor calcula una nota.** El CHECK
    de la base protege el ESTADO; no protegía la EVIDENCIA.

    Por eso ahora el `outcome` gobierna, y el default es cerrado: un `outcome`
    que no reconocemos levanta en vez de devolver un resultado optimista. Es la
    misma postura que el resto del epic — sin dato, no hay nota.
    """
    outcome = str(result.get("outcome") or "").lower()

    # El sandbox no pudo correr. NO es información sobre el código del alumno,
    # así que no puede viajar como resultado: se levanta y la corrección cierra
    # en `error` sin nota.
    if outcome == "infrastructure_failure":
        raise PreEjecucionError(
            "El sandbox no pudo ejecutar los tests. No se envió nada a corregir.",
            error_code="SANDBOX_ERROR",
        )

    # Un fallo de COMPILACIÓN sí es información sobre el código del alumno, y de
    # las más accionables. Vuelve como resultado, no como excepción — y desde el
    # 19/08 tampoco corta: se manda igual, con el estado explícito.
    if outcome == "compilation_error":
        return ResultadoTests(
            compila=False,
            error_compilacion=str(result.get("compile_output") or "")[:4000] or None,
        )

    if outcome != "completed":
        # Un contrato que no reconocemos es exactamente el bug que esto viene a
        # cerrar. Falla cerrado y deja rastro con el valor crudo.
        raise PreEjecucionError(
            f"El sandbox devolvió un resultado que no se entiende (outcome={outcome!r}).",
            error_code="SANDBOX_ERROR",
        )

    crudos = [c for c in result.get("cases") or [] if isinstance(c, dict)]
    # Un caso `skipped` NO corrió: no es evidencia de que el código pase ni de
    # que falle. Hasta HU-015 se traducía a `paso: false` con salida vacía, y
    # el motor lo leía como un fallo del alumno. Se descarta del detalle.
    ejecutados = [c for c in crudos if str(c.get("status") or "").lower() != "skipped"]
    if crudos and not ejecutados:
        # Había casos y no se ejecutó ninguno: la nota va a salir de leer el
        # código. Se dice explícito en vez de mandar ceros que parecen fallos.
        return ResultadoTests(compila=True, ejecutado=False)

    casos = [_mapear_caso(c) for c in ejecutados]

    # Los conteos salen del sandbox, no se recalculan desde `casos`: dos
    # números que pueden contradecirse le dan al motor la chance de creerle al
    # equivocado. El `total` del sandbox ya excluye los `skipped`
    # (`RunResult.total`), así que coincide con los casos de arriba.
    total = int(result.get("total") or 0)
    passed = int(result.get("passed") or 0)
    failed = int(result.get("failed") or max(total - passed, 0))
    return ResultadoTests(
        compila=True,
        total=total,
        passed=passed,
        failed=failed,
        casos=casos,
    )
