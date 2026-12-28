"""Corre en el servidor el código entregado y guarda el resultado (ADR-066).

**Qué cierra** (ANV5-INTEG-001): para Python y PSeInt las pruebas corren en el
navegador, así que el «x/y pruebas» que el docente ve junto a un ejercicio es
lo que el cliente declaró. Acá el servidor corre el código que quedó en la
entrega contra TODOS los casos del ejercicio (públicos y ocultos) y guarda su
propio conteo en `ejercicio_estados[i]["verificacion_servidor"]`, al lado del
declarado y sin pisarlo.

**Cuándo corre**: después del submit, que es cuando el servidor recibe el
código (`entrega_artefactos`). Al cerrar un ejercicio (el PATCH) el servidor
todavía no lo tiene: ahí la verificación queda `sin_verificar` con motivo
`codigo_no_entregado`.

**Reglas que no se negocian**:

- Es best-effort y va en segundo plano. Nunca bloquea ni hace fallar el cierre
  ni la entrega, y `verificar_entrega` nunca levanta.
- Una falla de infraestructura, el cupo agotado o un lenguaje sin runtime
  dejan `sin_verificar` con su motivo. NUNCA se traducen a pruebas falladas
  (misma regla que el ADR-060).
- El resultado se escribe solo si el código verificado sigue siendo el de la
  entrega (se compara el `sha256`): un cierre o una re-entrega en el medio
  descartan el resultado viejo.
- Corre con la identidad y el tenant del alumno dueño de la entrega, sin
  `episode_id`: no es actividad del alumno y no emite nada al CTR.
"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from evaluation_service.config import settings
from evaluation_service.db import tenant_session
from evaluation_service.models.entregas import Entrega, EntregaArtefacto
from evaluation_service.services.correccion_ia import ROL_CORRECCION_IA
from evaluation_service.services.correccion_pre_ejecucion import (
    PreEjecucionError,
    ResultadoTests,
    correr_tests,
)
from evaluation_service.services.origen_pruebas import (
    CLAVE_VERIFICACION,
    ESTADO_OK,
    MOTIVO_CASOS_NO_EJECUTADOS,
    MOTIVO_CUPO_AGOTADO,
    MOTIVO_EJECUCION_NO_DISPONIBLE,
    MOTIVO_FALLA_DE_INFRAESTRUCTURA,
    MOTIVO_PENDIENTE,
    MOTIVO_SIN_CASOS,
    MOTIVO_SIN_EJERCICIO,
    sin_verificar,
    verificado,
)

log = structlog.get_logger()

_MOTIVO_POR_ERROR = {
    "SANDBOX_QUOTA": MOTIVO_CUPO_AGOTADO,
    "SANDBOX_DISABLED": MOTIVO_EJECUCION_NO_DISPONIBLE,
}

# Verificaciones a la vez en este proceso. Una tanda de entregas sobre la hora
# no puede ocupar la cola del sandbox, que también atiende al editor de Java y
# a la corrección con IA.
_semaforo: asyncio.Semaphore | None = None


def _get_semaforo() -> asyncio.Semaphore:
    global _semaforo
    if _semaforo is None:
        _semaforo = asyncio.Semaphore(settings.verificacion_servidor_concurrencia)
    return _semaforo


@dataclass(frozen=True)
class Pendiente:
    """Un ejercicio cuyo código hay que correr."""

    orden: int
    ejercicio_id: UUID
    codigo: str
    sha256: str


def _estado_del_artefacto(
    estados: list[dict[str, Any]], artefacto: EntregaArtefacto
) -> dict[str, Any] | None:
    """El estado al que pertenece el artefacto: por UUID y, si no, por orden."""
    if artefacto.ejercicio_id is not None:
        for est in estados:
            if est.get("ejercicio_id") == str(artefacto.ejercicio_id):
                return est
    for est in estados:
        if est.get("orden") == artefacto.orden:
            return est
    return None


def marcar_pendientes(
    estados: list[dict[str, Any]], artefactos: list[EntregaArtefacto]
) -> list[Pendiente]:
    """Deja anotado en `estados` qué se va a verificar y devuelve la lista.

    MUTA `estados`: el caller le pasa la copia que va a guardar.

    Idempotente: un ejercicio que ya tiene una verificación `ok` del MISMO
    código (mismo `sha256`) se saltea. Es el caso del ejercicio que el docente
    no pidió corregir en una devolución parcial, y el de un submit repetido.

    Un artefacto sin `ejercicio_id` (TP monolítica) no tiene casos contra los
    cuales correr: queda `sin_verificar` con ese motivo y no entra a la lista.
    """
    pendientes: list[Pendiente] = []
    for artefacto in artefactos:
        est = _estado_del_artefacto(estados, artefacto)
        if est is None:
            continue
        if artefacto.ejercicio_id is None:
            est[CLAVE_VERIFICACION] = sin_verificar(MOTIVO_SIN_EJERCICIO, sha256=artefacto.sha256)
            continue
        previa = est.get(CLAVE_VERIFICACION)
        if (
            isinstance(previa, dict)
            and previa.get("estado") == ESTADO_OK
            and previa.get("sha256") == artefacto.sha256
        ):
            continue
        est[CLAVE_VERIFICACION] = sin_verificar(MOTIVO_PENDIENTE, sha256=artefacto.sha256)
        pendientes.append(
            Pendiente(
                orden=artefacto.orden,
                ejercicio_id=artefacto.ejercicio_id,
                codigo=artefacto.codigo,
                sha256=artefacto.sha256,
            )
        )
    return pendientes


def verificacion_desde_resultado(resultado: ResultadoTests, sha256: str) -> dict[str, Any]:
    """Traduce lo que devolvió el sandbox a lo que se guarda."""
    if not resultado.ejecutado:
        # Había casos y no corrió ninguno (lenguaje sin runtime, o casos de un
        # tipo que el servidor no ejecuta). No es «falló todo».
        return sin_verificar(MOTIVO_CASOS_NO_EJECUTADOS, sha256=sha256)
    if not resultado.compila:
        # Que no compile SÍ es información sobre el código entregado.
        return verificado(pasadas=0, total=resultado.total, compila=False, sha256=sha256)
    if resultado.total <= 0:
        return sin_verificar(MOTIVO_SIN_CASOS, sha256=sha256)
    return verificado(pasadas=resultado.passed, total=resultado.total, compila=True, sha256=sha256)


def verificacion_desde_error(error: Exception, sha256: str) -> dict[str, Any]:
    """Cualquier cosa que no sea un resultado es `sin_verificar`, nunca fallas."""
    codigo = error.error_code if isinstance(error, PreEjecucionError) else ""
    motivo = _MOTIVO_POR_ERROR.get(codigo, MOTIVO_FALLA_DE_INFRAESTRUCTURA)
    return sin_verificar(motivo, sha256=sha256)


def aplicar_verificaciones(
    estados: list[dict[str, Any]], resultados: dict[int, dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """Copia de `estados` con las verificaciones de `resultados` (por `orden`).

    Solo se escribe sobre el estado que sigue esperando ESE código: su
    `verificacion_servidor` tiene que llevar el mismo `sha256`. Si el alumno
    volvió a cerrar el ejercicio o re-entregó mientras corría, el `sha256` ya
    no coincide y el resultado se descarta.

    Devuelve los estados nuevos y cuántos se escribieron.
    """
    nuevos = copy.deepcopy(estados)
    escritos = 0
    for est in nuevos:
        resultado = resultados.get(est.get("orden"))  # type: ignore[arg-type]
        if resultado is None:
            continue
        actual = est.get(CLAVE_VERIFICACION)
        if not isinstance(actual, dict) or actual.get("sha256") != resultado.get("sha256"):
            continue
        est[CLAVE_VERIFICACION] = resultado
        escritos += 1
    return nuevos, escritos


def headers_del_alumno(*, tenant_id: UUID, student_pseudonym: UUID, email: str) -> dict[str, str]:
    """La identidad con la que se le pide la corrida al execution-service.

    Es la del alumno DUEÑO de la entrega, no la de quien hizo el pedido (un
    docente también puede cerrar o entregar por el alumno). El rol interno
    `correccion_ia` hace que la corrida se cobre del cupo de corrección de ESE
    alumno (`exec:quota-correccion:{tenant}:{alumno}`): no toca el cupo de su
    editor ni el cupo de corrección de ningún docente. Nadie lo puede mandar
    desde afuera: el api-gateway pisa `X-User-Roles`.
    """
    return {
        "X-Tenant-Id": str(tenant_id),
        "X-User-Id": str(student_pseudonym),
        "X-User-Roles": ",".join(sorted({"estudiante", ROL_CORRECCION_IA})),
        "X-User-Email": email,
    }


async def _verificar_uno(
    pendiente: Pendiente, *, comision_id: UUID, headers: dict[str, str]
) -> dict[str, Any]:
    try:
        resultado = await correr_tests(
            ejercicio_id=pendiente.ejercicio_id,
            codigo=pendiente.codigo,
            comision_id=comision_id,
            headers=headers,
        )
    except Exception as e:
        log.warning(
            "verificacion_servidor_sin_verificar",
            orden=pendiente.orden,
            error=type(e).__name__,
            error_code=getattr(e, "error_code", None),
        )
        return verificacion_desde_error(e, pendiente.sha256)
    return verificacion_desde_resultado(resultado, pendiente.sha256)


async def _guardar(tenant_id: UUID, entrega_id: UUID, resultados: dict[int, dict[str, Any]]) -> int:
    async with tenant_session(tenant_id) as db:
        entrega = (
            await db.execute(select(Entrega).where(Entrega.id == entrega_id).with_for_update())
        ).scalar_one_or_none()
        if entrega is None:
            return 0
        nuevos, escritos = aplicar_verificaciones(list(entrega.ejercicio_estados or []), resultados)
        if escritos:
            entrega.ejercicio_estados = nuevos
        return escritos


async def _leer_pendientes(
    tenant_id: UUID, entrega_id: UUID
) -> tuple[list[Pendiente], UUID] | None:
    """Los ejercicios que el submit dejó `pendiente`, con el código ya guardado."""
    async with tenant_session(tenant_id) as db:
        entrega = (
            await db.execute(
                select(Entrega)
                .where(Entrega.id == entrega_id)
                .options(selectinload(Entrega.artefactos))
            )
        ).scalar_one_or_none()
        if entrega is None:
            return None
        pendientes: list[Pendiente] = []
        estados = list(entrega.ejercicio_estados or [])
        for artefacto in entrega.artefactos:
            est = _estado_del_artefacto(estados, artefacto)
            ver = est.get(CLAVE_VERIFICACION) if est else None
            if (
                artefacto.ejercicio_id is not None
                and isinstance(ver, dict)
                and ver.get("motivo") == MOTIVO_PENDIENTE
                and ver.get("sha256") == artefacto.sha256
            ):
                pendientes.append(
                    Pendiente(
                        orden=artefacto.orden,
                        ejercicio_id=artefacto.ejercicio_id,
                        codigo=artefacto.codigo,
                        sha256=artefacto.sha256,
                    )
                )
        return pendientes, entrega.comision_id


async def verificar_entrega(*, tenant_id: UUID, entrega_id: UUID, headers: dict[str, str]) -> None:
    """Verifica los ejercicios pendientes de la entrega. NUNCA levanta.

    Corre en segundo plano con sus propias sesiones cortas: no sostiene una
    conexión mientras espera al sandbox. Los ejercicios van de a uno, y el
    resultado de cada uno se guarda apenas llega: si el proceso se reinicia en
    el medio, los que faltan quedan `sin_verificar` con motivo `pendiente`.
    """
    try:
        async with _get_semaforo():
            leido = await _leer_pendientes(tenant_id, entrega_id)
            if leido is None:
                return
            pendientes, comision_id = leido
            for pendiente in pendientes:
                resultado = await _verificar_uno(
                    pendiente, comision_id=comision_id, headers=headers
                )
                escritos = await _guardar(tenant_id, entrega_id, {pendiente.orden: resultado})
                log.info(
                    "verificacion_servidor_registrada",
                    entrega_id=str(entrega_id),
                    orden=pendiente.orden,
                    estado=resultado["estado"],
                    motivo=resultado["motivo"],
                    escrita=bool(escritos),
                )
    except Exception as e:
        log.error(
            "verificacion_servidor_fallo",
            entrega_id=str(entrega_id),
            error=type(e).__name__,
        )
