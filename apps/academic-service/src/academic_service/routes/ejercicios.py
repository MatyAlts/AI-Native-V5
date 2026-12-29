"""Endpoints REST del banco de ejercicios reusables (ADR-047).

Biblioteca por tenant. Los ejercicios son entidades de primera clase
con UUID propio, schema pedagógico rico (ADR-048) y reusables entre TPs
via la tabla intermedia `tp_ejercicios`.

Incluye el wizard IA standalone (`POST /generate`) que invoca al
ai-gateway con el prompt `ejercicio_generator/v1.0.0` y devuelve un
borrador editable de `EjercicioCreate` con TODOS los campos pedagógicos.
NO persiste — el docente revisa y dispara `POST /ejercicios` para
guardar.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from platform_contracts.academic.ejercicio import (
    DEFAULT_LANGUAGE,
    EjercicioCreate,
    EjercicioRead,
    EjercicioUpdate,
    Language,
)
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.auth import User, get_db, require_permission
from academic_service.schemas import ListMeta, ListResponse
from academic_service.services.content_visibility import (
    assert_puede_leer_ejercicio,
    materias_legibles,
)
from academic_service.services.ejercicio_service import EjercicioService
from academic_service.services.prompt_variants import resolve_prompt_name

logger = logging.getLogger(__name__)

from academic_service.services.generacion_ia import (
    con_generacion_ia,
    generacion_actual,
)

router = APIRouter(prefix="/api/v1/ejercicios", tags=["ejercicios"])


@router.post("", response_model=EjercicioRead, status_code=status.HTTP_201_CREATED)
async def create_ejercicio(
    data: EjercicioCreate,
    user: User = Depends(require_permission("ejercicio", "create")),
    db: AsyncSession = Depends(get_db),
) -> EjercicioRead:
    svc = EjercicioService(db)
    obj = await svc.create(data, user)
    return EjercicioRead.model_validate(obj)


@router.get("", response_model=ListResponse[EjercicioRead])
async def list_ejercicios(
    limit: int = Query(50, ge=1, le=200),
    cursor: UUID | None = None,
    unidad_tematica: str | None = None,
    dificultad: Literal["basica", "intermedia", "avanzada"] | None = None,
    created_by: UUID | None = None,
    created_via_ai: bool | None = None,
    materia_id: UUID | None = None,
    language: Language | None = None,
    user: User = Depends(require_permission("ejercicio", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[EjercicioRead]:
    """Lista ejercicios del banco con filtros opcionales.

    - `materia_id`: filtra el banco por materia (Prog 1, Prog 2, …). El
      web-teacher lo deriva de la materia de la comisión activa del docente.
    - `unidad_tematica`: filtra por taxonomía pedagógica del ejercicio.
    - `dificultad`: filtra por dificultad declarada.
    - `created_by`: docente creador.
    - `created_via_ai`: filtra ejercicios generados con el wizard IA.
    - `language`: filtra por lenguaje de programación. Omitirlo devuelve
      ejercicios de todos los lenguajes (comportamiento previo intacto).

    HU-120: el banco se lee por materia. Sin asignación vigente (y sin rol de
    supervisión o de servicio) da 403; con `materia_id` de una materia de la
    que no es staff vigente, 403; sin `materia_id`, solo trae los ejercicios de
    sus materias y los que no tienen materia. El filtro va en la consulta para
    que el cursor pagine sobre lo que el caller puede ver.
    """
    materias = await materias_legibles(db, user)
    if materias is not None and materia_id is not None and materia_id not in materias:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenes acceso: el banco de esta materia es de su equipo docente.",
        )
    svc = EjercicioService(db)
    objs = await svc.list(
        unidad_tematica=unidad_tematica,
        dificultad=dificultad,
        created_by=created_by,
        created_via_ai=created_via_ai,
        materia_id=materia_id,
        language=language,
        materias_permitidas=materias,
        limit=limit,
        cursor=cursor,
    )
    items = [EjercicioRead.model_validate(o) for o in objs]
    next_cursor = str(objs[-1].id) if len(objs) == limit else None
    return ListResponse(data=items, meta=ListMeta(cursor_next=next_cursor))


@router.get("/{ejercicio_id}", response_model=EjercicioRead)
async def get_ejercicio(
    ejercicio_id: UUID,
    user: User = Depends(require_permission("ejercicio", "read")),
    db: AsyncSession = Depends(get_db),
) -> EjercicioRead:
    """Ejercicio completo, para quien puede leer el banco de su materia.

    HU-120: lo reciben la supervisión, las cuentas de servicio (tutor,
    ejecución) y el staff vigente de la materia del ejercicio; uno sin materia,
    cualquiera con alguna asignación vigente. El resto recibe 403 sin el
    ejercicio: ya no hay vista saneada del banco.
    """
    svc = EjercicioService(db)
    obj = await svc.get(ejercicio_id)
    await assert_puede_leer_ejercicio(db, user, obj.materia_id)
    return EjercicioRead.model_validate(obj)


@router.patch("/{ejercicio_id}", response_model=EjercicioRead)
async def update_ejercicio(
    ejercicio_id: UUID,
    data: EjercicioUpdate,
    user: User = Depends(require_permission("ejercicio", "update")),
    db: AsyncSession = Depends(get_db),
) -> EjercicioRead:
    svc = EjercicioService(db)
    obj = await svc.update(ejercicio_id, data, user)
    return EjercicioRead.model_validate(obj)


@router.delete("/{ejercicio_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ejercicio(
    ejercicio_id: UUID,
    user: User = Depends(require_permission("ejercicio", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = EjercicioService(db)
    await svc.soft_delete(ejercicio_id, user)


# ── Wizard IA standalone (ADR-047 + ADR-048) ──────────────────────────────


class EjercicioGenerateRequest(BaseModel):
    """Request del wizard IA standalone para generar un Ejercicio.

    El docente describe en NL qué quiere; el endpoint llama al ai-gateway
    via governance-service (prompt `ejercicio_generator/v1.0.0`) y devuelve
    un borrador completo con todos los campos pedagógicos PID-UTN. NO
    persiste — el docente revisa y dispara `POST /ejercicios` para guardar.

    `materia_id` es opcional: si no viene, el endpoint resuelve la primera
    materia del tenant (modo demo / piloto sin selector encadenado). En el
    futuro habrá un selector en el frontend; por ahora aceptamos None para
    que el wizard sea usable sin saber UUIDs de memoria.
    """

    materia_id: UUID | None = None
    descripcion_nl: str = Field(min_length=10, max_length=2000)
    # Va al prompt. El tope es el de la columna `ejercicios.unidad_tematica`.
    unidad_tematica: str = Field(max_length=30)
    dificultad: Literal["basica", "intermedia", "avanzada"] | None = None
    contexto: str | None = Field(default=None, max_length=2000)
    comision_id: UUID | None = None
    # Lenguaje del ejercicio a generar. Decide QUE variante de prompt se usa
    # (ver `services/prompt_variants.py`) y viaja al borrador para que el
    # Ejercicio se cree en el lenguaje correcto. Omitirlo conserva exactamente
    # el comportamiento previo a la change `java-authoring-experience`.
    language: Language = DEFAULT_LANGUAGE


class EjercicioGenerateResponse(BaseModel):
    """Borrador editable del Ejercicio + metadata de la generación."""

    borrador: dict[str, Any]
    prompt_version: str
    model_used: str
    provider_used: str
    tokens_input: int
    tokens_output: int
    rag_chunks_used: int
    rag_chunks_hash: str | None


@router.post("/generate", response_model=EjercicioGenerateResponse)
@con_generacion_ia
async def generate_ejercicio(  # noqa: PLR0912, PLR0915
    req: EjercicioGenerateRequest,
    user: User = Depends(require_permission("ejercicio", "create")),
) -> EjercicioGenerateResponse:
    """Genera un borrador de Ejercicio via IA (ADR-047 + ADR-048).

    Flow:
      1. Valida materia_id existe en este tenant.
      2. governance-service resuelve el prompt `ejercicio_generator/{version}`.
      3. RAG opcional sobre material de cátedra (scope materia_id).
      4. ai-gateway con `feature="ejercicio_generator"` + `materia_id` para BYOK.
      5. Parse del JSON estructurado del LLM con todos los campos pedagógicos.
      6. Audit log structlog `ejercicio_generated_by_ai`.

    Errores:
      - 400 si materia_id no existe o no pertenece al tenant.
      - 502 si el ai-gateway falla o el LLM devuelve JSON invalido.
      - 403 si el caller no es staff de una comisión de la materia (ni
        supervisión), o si manda un `comision_id` del que no es staff. El rol
        `docente` no alcanza: con Clerk lo trae toda cuenta, y generar gasta LLM
        con la clave de la materia y usa su material de cátedra.

    Manejo del pool (P-9 / A2.4): NO tomamos la sesión DB por `Depends(get_db)`
    (que la retendría durante los hasta 3×90s del LLM, agotando el pool bajo
    concurrencia). Leemos lo mínimo (la materia) en una sesión CORTA y la
    soltamos ANTES de pegar al LLM. Este endpoint no persiste, así que no
    reabrimos sesión.
    """
    from sqlalchemy import select

    from academic_service.config import settings
    from academic_service.db import tenant_session
    from academic_service.models.institucional import Materia
    from academic_service.routes.tareas_practicas import _retrieve_rag_context
    from academic_service.services.ai_clients import (
        AIGatewayClient,
        GovernanceClient,
    )
    from academic_service.services.comision_service import (
        OVERSIGHT_ROLES,
        assert_comision_member,
        assert_staff_de_materia,
        materias_del_usuario,
    )

    # 1. Autorizar y resolver la materia en una sesión DB CORTA (se cierra al
    # salir del `async with`, devolviendo la conexión al pool antes de las
    # llamadas al LLM). Primero la membresía: quien no es staff recibe 403 sin
    # enterarse de si la materia existe. Si el frontend no envia materia_id (no
    # hay selector encadenado todavia en el wizard), se usa una materia donde el
    # caller es staff; la supervisión conserva "la primera del tenant".
    async with tenant_session(user.tenant_id) as db:
        await assert_staff_de_materia(db, user, req.materia_id)
        if req.comision_id is not None:
            await assert_comision_member(db, user, req.comision_id)
        if req.materia_id is not None:
            stmt = select(Materia).where(Materia.id == req.materia_id)
            materia = (await db.execute(stmt)).scalar_one_or_none()
            if materia is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Materia {req.materia_id} no encontrada en este tenant",
                )
            materia_id_resolved = req.materia_id
        elif not (user.roles & OVERSIGHT_ROLES):
            # `assert_staff_de_materia` ya garantizó que tiene al menos una.
            propias = await materias_del_usuario(db, user.id)
            materia_id_resolved = min(propias, key=str)
        else:
            stmt = select(Materia).limit(1)
            materia = (await db.execute(stmt)).scalar_one_or_none()
            if materia is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "No hay materias en este tenant. Crea al menos una materia "
                        "antes de usar el wizard IA, o paseme un materia_id explicito."
                    ),
                )
            materia_id_resolved = materia.id

    # Autorizado: recién acá se toma el turno del usuario y se cobra la cuota
    # (un pedido que dio 403 no la gasta). Va antes de governance, RAG y LLM.
    await generacion_actual().admitir()

    # 2. Resolver prompt activo — la familia depende del lenguaje pedido. Para
    #    el lenguaje por omision el nombre no cambia, asi que el camino
    #    preexistente queda idéntico (ver `services/prompt_variants.py`).
    governance = GovernanceClient(settings.governance_service_url)
    prompt_name = resolve_prompt_name("ejercicio_generator", req.language)
    prompt_version_full = f"{prompt_name}/{settings.ejercicio_generator_prompt_version}"
    try:
        prompt_cfg = await governance.get_prompt(
            prompt_name, settings.ejercicio_generator_prompt_version
        )
    except Exception as exc:
        logger.error(
            "ejercicio_generator_prompt_fetch_failed prompt=%s language=%s: %s",
            prompt_name,
            req.language,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"No se pudo resolver el prompt activo del generador de ejercicios "
                f"para el lenguaje '{req.language}'"
            ),
        ) from exc

    # 3. RAG opcional sobre material de cátedra
    rag_context, rag_chunks_used, rag_chunks_hash = await _retrieve_rag_context(
        req.descripcion_nl,
        materia_id_resolved,
        user.tenant_id,
        req.comision_id,
    )

    # 4. Construir user message
    user_message_parts: list[str] = [
        f"Descripción: {req.descripcion_nl}",
        f"Unidad temática: {req.unidad_tematica}",
    ]
    if req.dificultad:
        user_message_parts.append(f"Dificultad: {req.dificultad}")
    if req.contexto:
        user_message_parts.append(f"Contexto adicional: {req.contexto}")
    if rag_context:
        user_message_parts.append(rag_context)
    user_message = "\n\n".join(user_message_parts)

    messages = [
        {"role": "system", "content": prompt_cfg.content},
        {"role": "user", "content": user_message},
    ]

    # 5. Pegar al ai-gateway con retry + backoff exponencial.
    # QA 2026-05-18: el primer intento user ocasionalmente devolvía 502 mientras
    # el ai-gateway sí había procesado la request con tokens. Causa probable:
    # primera resolución BYOK + cold path del LLM provider con respuesta cortada
    # / JSON malformado. Subimos max_attempts 2→3 y agregamos backoff para no
    # machacar al gateway si está saturado. Logueamos tipo de exception para
    # diagnosticar si el patrón vuelve.
    max_attempts = 3
    parsed: dict[str, Any] = {}
    result = None
    t0 = time.perf_counter()

    # Presupuesto TOTAL, repartido entre los intentos (ver
    # `ejercicio_generator_budget_seconds`). Antes cada intento tenía 90s
    # propios: el peor caso (3 intentos + backoff) daba 271.5s contra un
    # gateway que corta antes — el caller ya se había ido y el backend seguía
    # generando. Cuenta desde acá, espera del semáforo incluida, porque el
    # gateway y el cliente ya están contando: el tiempo encolado también corre.
    budget_seconds = settings.ejercicio_generator_budget_seconds
    max_output_tokens = settings.ejercicio_generator_max_tokens

    def remaining_seconds() -> float:
        return budget_seconds - (time.perf_counter() - t0)

    # Sin sesión DB abierta acá (P-9): la conexión ya volvió al pool. El semáforo
    # limita cuántas generaciones IA corren a la vez (no cuántas conexiones DB).
    async with generacion_actual().lugar():
        for attempt in range(max_attempts):
            # Lo que quede del presupuesto es el timeout de ESTE intento. El
            # client se instancia por intento a proposito: `AIGatewayClient`
            # abre su `httpx.AsyncClient` dentro de cada `complete()`, asi que
            # reconstruirlo no agrega costo de conexion.
            attempt_timeout = remaining_seconds()
            if attempt_timeout <= 0:
                logger.error(
                    "ejercicio_generator_budget_exhausted attempt=%d budget_s=%.1f",
                    attempt,
                    budget_seconds,
                )
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail=(
                        "La generacion supero el tiempo maximo. Reintenta con una "
                        "descripcion mas corta o un modelo mas rapido."
                    ),
                )
            ai = AIGatewayClient(settings.ai_gateway_url, timeout=attempt_timeout)
            try:
                result = await ai.complete(
                    messages=messages,
                    model=settings.ejercicio_generator_default_model,
                    feature="ejercicio_generator",
                    tenant_id=user.tenant_id,
                    materia_id=materia_id_resolved,
                    temperature=0.7,
                    max_tokens=max_output_tokens,
                    response_format={"type": "json_object"},
                )
            except httpx.HTTPError as exc:
                logger.error(
                    "ai_gateway_call_failed attempt=%d exc_type=%s detail=%s",
                    attempt,
                    type(exc).__name__,
                    str(exc)[:200],
                )
                # El backoff sale del mismo presupuesto: si no queda tiempo
                # para dormir Y reintentar, no se reintenta.
                backoff_s = 0.5 * (2**attempt)  # 0.5s, 1.0s
                if attempt < max_attempts - 1 and remaining_seconds() > backoff_s:
                    await asyncio.sleep(backoff_s)
                    continue
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="ai-gateway no respondió correctamente tras 3 intentos",
                ) from exc

            # Parsear JSON
            raw_content = result.content.strip()
            if not raw_content.startswith("{"):
                brace_start = raw_content.find("{")
                brace_end = raw_content.rfind("}")
                if brace_start != -1 and brace_end > brace_start:
                    raw_content = raw_content[brace_start : brace_end + 1]
            try:
                parsed = json.loads(raw_content)
            except json.JSONDecodeError as exc:
                # Distinguir JSON *malformado* de JSON *truncado*. Si el modelo
                # agotó el techo de salida, la respuesta viene cortada a mitad
                # de string y el JSON nunca va a parsear — reintentar es
                # determinista: falla igual las 3 veces, quemando llamadas al
                # LLM y minutos del presupuesto para terminar en el mismo 502.
                # Se corta en el primer intento con un mensaje que apunta al
                # techo real y no al prompt.
                truncated = result.output_tokens >= max_output_tokens
                logger.error(
                    "ejercicio_generator_invalid_json provider=%s model=%s "
                    "truncated=%s output_tokens=%d/%d error=%s raw_start=%r",
                    result.provider,
                    result.model,
                    truncated,
                    result.output_tokens,
                    max_output_tokens,
                    str(exc),
                    raw_content[:300],
                )
                if truncated:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=(
                            f"La respuesta del modelo se corto por limite de tokens "
                            f"({result.output_tokens}/{max_output_tokens}). Subi "
                            f"EJERCICIO_GENERATOR_MAX_TOKENS o pedi un ejercicio mas acotado."
                        ),
                    ) from exc
                if attempt < max_attempts - 1 and remaining_seconds() > 0:
                    continue
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="LLM devolvió JSON inválido (revisar prompt o modelo)",
                ) from exc

            if "error" in parsed and attempt < max_attempts - 1 and remaining_seconds() > 0:
                logger.warning(
                    "ejercicio_generator_llm_returned_error attempt=%d: %s",
                    attempt,
                    parsed["error"],
                )
                continue

            break

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="LLM no respondio tras agotar reintentos",
        )
    latency_ms = int((time.perf_counter() - t0) * 1000)

    if "error" in parsed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"LLM no pudo generar borrador: {parsed['error']}",
        )

    # 6. Sobreescribir unidad_tematica con la del request (no confiar al LLM)
    parsed["unidad_tematica"] = req.unidad_tematica
    if req.dificultad:
        parsed["dificultad"] = req.dificultad
    # El lenguaje lo fija el docente, NO el modelo: si el LLM devolviera otro
    # valor (o ninguno), el Ejercicio se crearia en un lenguaje distinto al que
    # se pidio y el borrador quedaria rotulado mal. Mismo criterio que
    # `unidad_tematica`.
    parsed["language"] = req.language

    # 7. Marcar created_via_ai para trazabilidad académica
    parsed["created_via_ai"] = True

    # 8. Audit log structlog
    try:
        import structlog

        structlog.get_logger().info(
            "ejercicio_generated_by_ai",
            tenant_id=str(user.tenant_id),
            user_id=str(user.id),
            materia_id=str(materia_id_resolved),
            unidad_tematica=req.unidad_tematica,
            dificultad=req.dificultad,
            language=req.language,
            prompt_version=prompt_version_full,
            tokens_input=result.input_tokens,
            tokens_output=result.output_tokens,
            latency_ms=latency_ms,
            provider_used=result.provider,
            model_used=result.model,
            cache_hit=result.cache_hit,
            rag_chunks_used=rag_chunks_used,
            rag_chunks_hash=rag_chunks_hash,
        )
    except ImportError:
        logger.info(
            "ejercicio_generated_by_ai tenant=%s user=%s materia=%s "
            "prompt=%s tokens_in=%d tokens_out=%d latency_ms=%d "
            "provider=%s model=%s",
            user.tenant_id,
            user.id,
            materia_id_resolved,
            prompt_version_full,
            result.input_tokens,
            result.output_tokens,
            latency_ms,
            result.provider,
            result.model,
        )

    return EjercicioGenerateResponse(
        borrador=parsed,
        prompt_version=prompt_version_full,
        model_used=result.model,
        provider_used=result.provider,
        tokens_input=result.input_tokens,
        tokens_output=result.output_tokens,
        rag_chunks_used=rag_chunks_used,
        rag_chunks_hash=rag_chunks_hash,
    )
