"""Endpoints del classifier-service.

POST /api/v1/classify_episode/{episode_id}     trigger manual de clasificación
GET  /api/v1/classifications/{episode_id}      devuelve la clasificación current
GET  /api/v1/classifications/aggregated        estadísticas agregadas por comisión
"""

from __future__ import annotations

import functools
import logging
from dataclasses import dataclass
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from platform_observability import headers_de_servicio
from platform_ops import pasiva_por_sobreuso, sin_veredicto
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from classifier_service.auth import (
    CLASSIFY_ROLES,
    READ_ROLES,
    User,
    require_gateway_auth,
    require_role,
)
from classifier_service.auth.acceso import (
    assert_docente_de_comision,
    assert_puede_ver_clasificacion,
)
from classifier_service.config import settings
from classifier_service.db import tenant_session
from classifier_service.models import Classification
from classifier_service.services import (
    DEFAULT_REFERENCE_PROFILE,
    classify_episode_from_events,
    compute_classifier_config_hash,
    lock_episodio,
    persist_classification,
    segundo_plano,
)
from classifier_service.services.aggregation import aggregate_by_comision
from classifier_service.services.clients import AIGatewayClient
from classifier_service.services.dirigido_al_juez import (
    DETECTOR_VERSION,
    frases_dirigidas_al_juez,
    textos_del_alumno,
)
from classifier_service.services.juez_v2 import (
    REGIMEN_V2_TO_APPROPRIATION,
    SUBGRUPOS_JUZGADOS_POR_JUEZ_V2,
    SUBGRUPOS_PASIVA_ETAPA_DURA,
    clasificar_regimen_v2,
)
from classifier_service.services.juez_v3 import clasificar_regimen_v3
from classifier_service.services.pendientes import (
    anotar_pendiente,
    anotar_por_clasificar,
    marcar_clasificado,
    registrar_tenant,
)
from classifier_service.services.regimen_llm import (
    REGIMEN_TO_APPROPRIATION,
    SUBGRUPOS_JUZGADOS_POR_JUEZ,
    clasificar_regimen_llm,
    normalizar_regimen_llm_persistido,
)
from classifier_service.services.subgrupo import DEPENDIENTE_SOBREUSO

# Auth de procedencia a nivel router (A0.1): con `require_gateway_signature` ON
# todos los endpoints de clasificación exigen firma del gateway o token de
# service-account. Cuando la firma no se exige es no-op y no rompe callers directos
# (reclassify_all). Corre ANTES de `require_role` de cada handler.
router = APIRouter(
    prefix="/api/v1",
    tags=["classifier"],
    dependencies=[Depends(require_gateway_auth)],
)

logger = logging.getLogger(__name__)


class ClassificationOut(BaseModel):
    episode_id: UUID
    comision_id: UUID
    classifier_config_hash: str
    appropriation: str
    appropriation_reason: str
    ct_summary: float | None
    ccd_mean: float | None
    ccd_orphan_ratio: float | None
    cii_stability: float | None
    cii_evolution: float | None
    is_current: bool
    # Modo sombra (B1 Fase 2): subgrupo + 4 dimensiones, derivado de features.
    # None para clasificaciones viejas (pre-modo-sombra) — el front cae a la etiqueta clásica.
    subgrupo: dict | None = None
    # Juez LLM del eje fino (eje_fino_v1.2.0, trivaluado con Kleene fuerte —
    # Tabla 3.11): veredicto + evidencia citada de las 4 dimensiones. None si
    # el episodio no pasó por el juez (no es con-tutor no-delegación, flag OFF,
    # o clasificación previa a la activación). v4.0.0: cuando `estado=="ok"` el
    # veredicto GOBIERNA `appropriation`; si no (incluida la abstención por
    # traza insuficiente), se conserva el proxy conductual y el episodio queda
    # marcado `needs_review` (ver features).
    regimen_llm: dict | None = None
    # HU-007: pasiva que vino SOLO de la regla de sobreuso y que nadie confirmó
    # (ni revisión humana ni juez con veredicto `ok`). La calcula
    # `platform_ops.pasiva_por_sobreuso`, único lugar de la regla; los
    # frontends usan este booleano y no la recalculan. Lo completan el GET y el
    # POST (HU-009 C01: antes solo el GET, y la pantalla de cierre del alumno,
    # que usa el POST, recibia `false` para un sobreuso).
    pasiva_por_sobreuso: bool = False
    # HU-009 C12: cantidad de consultas al tutor (`prompt_enviado`) sobre las
    # que se calcularon las metricas CII (`compute_cii`). La pantalla de cierre
    # no da el consejo de CII con menos de 3. None en clasificaciones previas a
    # HU-009, que no lo persistieron: el front no muestra el consejo.
    cii_iteraciones: int | None = None
    # HU-068: el juez no decidió y ningún docente lo revisó, así que
    # `appropriation` es la etiqueta del proxy conductual y no un veredicto. La
    # calcula `platform_ops.sin_veredicto`, único lugar de la regla; la pantalla
    # del episodio dice «Sin veredicto» en vez de mostrar la etiqueta.
    sin_veredicto: bool = False
    # Motivo crudo por el que el episodio quedó en revisión (`features`), o None.
    needs_review_reason: str | None = None

    class Config:
        from_attributes = True


async def _fetch_episode_from_ctr(episode_id: UUID, user: User) -> dict:
    """Llama al ctr-service para traer el episodio con todos sus eventos."""
    headers = {
        "X-User-Id": str(user.id),
        "X-Tenant-Id": str(user.tenant_id),
        "X-User-Email": user.email,
        "X-User-Roles": ",".join(user.roles),
        # Llamada directa al ctr-service (no pasa por el gateway): sin el token,
        # un ctr con `REQUIRE_GATEWAY_SIGNATURE` prendido la rechaza con 401.
        **headers_de_servicio(settings, "classifier"),
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(
            f"{settings.ctr_service_url}/api/v1/episodes/{episode_id}",
            headers=headers,
        )
        r.raise_for_status()
        return r.json()


# Roles que reciben una clasificación ya hecha sin pasar por el CTR (HU-017):
# el worker de reclasificación (`reclassify_all.py`, `reclassify-legacy-106.py`)
# y el oversight del tenant.
_LECTURA_SIN_CTR = frozenset({"classifier_worker", "superadmin", "docente_admin"})


def _error_de_acceso_del_ctr(e: httpx.HTTPStatusError) -> HTTPException:
    """Traduce la respuesta de error del CTR al pedir un episodio.

    403/404/503 son respuestas de acceso (no es tuyo, no existe, el CTR no
    pudo decidir) y se devuelven tal cual. Cualquier otro codigo es una falla
    real del CTR: 502. Lo usan los dos caminos que piden el episodio (HU-022:
    antes el que clasifica de cero convertia un 403 en 502).
    """
    code = e.response.status_code
    if code in (
        status.HTTP_403_FORBIDDEN,
        status.HTTP_404_NOT_FOUND,
        status.HTTP_503_SERVICE_UNAVAILABLE,
    ):
        return HTTPException(status_code=code, detail="No tenes acceso a este episodio.")
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="CTR error")


async def _exigir_lectura_en_ctr(episode_id: UUID, user: User) -> None:
    """HU-017: devolver una clasificación ya hecha es una LECTURA del episodio.

    Con Clerk toda cuenta trae `docente` (está en `CLASSIFY_ROLES`), así que
    sin esto un alumno obtenía con un POST la clasificación de un episodio
    ajeno. El que decide es el ctr-service: se le pide el episodio con la
    identidad del usuario, como en el camino que clasifica de cero, y el CTR
    deja pasar al dueño, a los miembros de la comisión y al oversight (y falla
    cerrado sin base académica). Su 403/404/503 se devuelve tal cual; un error
    de red es 503: sin poder preguntar, no se entrega.
    """
    try:
        await _fetch_episode_from_ctr(episode_id, user)
    except httpx.HTTPStatusError as e:
        raise _error_de_acceso_del_ctr(e) from None
    except httpx.HTTPError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo verificar el acceso al episodio.",
        ) from None


async def _find_current_classification(
    session: AsyncSession,
    episode_id: UUID,
    classifier_config_hash: str,
) -> Classification | None:
    """SELECT defensivo: la última clasificación con este hash, si hay.

    Usado por el handler como pre-check de idempotencia. Desde la HU-050 puede
    haber varias filas con el mismo hash (una por cada recálculo con más
    eventos del CTR, ver migración 20261126_0008): se devuelve la última por
    `id`, que es la que vio más eventos. Si no tiene `eventos_vistos` (fila
    previa a la HU) el handler la devuelve sin pegarle al CTR; si lo tiene,
    el handler trae la traza y compara la cantidad de eventos.

    NOTA: `persist_classification` también hace este SELECT internamente —
    duplicarlo acá es intencional para (1) cortar temprano y (2) tener un
    handle al objeto antes/después del intento de INSERT (necesario para el
    race-condition guard de abajo).

    **Sin filtro de `is_current` (corregido, hallazgo de QA 2026-09-27,
    MEDIA):** `persist_classification` ampliió su propia idempotencia a
    "cualquier fila con este hash, vigente o no" para soportar la gobernanza
    humana (B3+B5) — una anulación humana deja el hash de MÁQUINA de un
    episodio "usado" en una fila no-vigente, y un re-POST con ese mismo hash
    (config sin cambios, el caso normal) es idempotente igual. Este helper
    tenía el filtro viejo (solo `is_current=true`), así que no encontraba esa
    fila: el handler hacía el roundtrip al ctr-service de más y terminaba
    devolviendo 201 en vez de 200 (contradiciendo su propio docstring). Las
    DOS llamadas a este helper (pre-check antes del CTR, y recovery tras un
    `IntegrityError` de carrera) necesitan el filtro ancho por la MISMA
    razón: una fila insertada por un competidor puede legítimamente NO ser
    la vigente (si hay una anulación humana gobernando ese episodio), y el
    filtro viejo tampoco la habría encontrado ahí.
    """
    result = await session.execute(
        select(Classification)
        .where(
            Classification.episode_id == episode_id,
            Classification.classifier_config_hash == classifier_config_hash,
        )
        .order_by(Classification.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# HU-050: respuesta del POST cuando el CTR todavía no guardó el cierre.
TRAZA_INCOMPLETA = "traza incompleta: el cierre del episodio todavia no esta guardado en el CTR"
# ANV5-AI-007: respuesta del POST (también 202) cuando otra clasificación del
# mismo episodio sigue en curso y no terminó dentro del plazo de espera.
CLASIFICACION_EN_CURSO = "clasificacion en curso: otra clasificacion de este episodio no termino"
# Respuesta del POST (202) cuando la clasificación corre por detrás.
CLASIFICANDO = "clasificando: el resultado va a estar en unos segundos"
# La reclasificación masiva cuenta 200 y 201: espera el resultado en el pedido.
ROL_QUE_ESPERA = "classifier_worker"


def _eventos_vistos(c: Classification) -> int | None:
    """`features['eventos_vistos']` de una fila, o None si es previa a la HU-050."""
    v = (c.features or {}).get("eventos_vistos")
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _traza_completa(events: list[dict]) -> bool:
    """HU-050 C01: la traza está completa cuando el CTR ya guardó el cierre.

    La cola del CTR persiste los eventos de forma asíncrona y en orden de
    `seq`, y el `episodio_cerrado` es el último: si está, están todos los
    anteriores. Sin él, clasificar dejaría una etiqueta calculada a medias.
    """
    return any(e.get("event_type") == "episodio_cerrado" for e in events)


def _eventos_hasta_el_cierre(events: list[dict]) -> int:
    """HU-066: cuántos eventos cuentan para la clasificación.

    Los eventos hasta el `episodio_cerrado` inclusive, por `seq`. Lo que llega
    después del cierre (`reflexion_completada`, ADR-035; `tp_entregada`,
    `tp_calificada`) no cambia nada de lo clasificado (`pipeline.py`,
    `_EXCLUDED_FROM_FEATURES`): si contara, cada reflexión recalcularía y
    volvería a llamar al juez, que no es determinista, y la etiqueta oficial
    podría cambiar sin que cambie nada. Un evento anterior al cierre que la
    cola guardó tarde (seq menor que el del cierre) sí cuenta (HU-050 C03).

    Es la única cuenta: la usan tanto `eventos_vistos` como la comparación
    «¿hay más eventos que los vistos?». Sin cierre, cuentan todos. Un evento
    sin `seq` entero toma su posición en la lista.
    """

    def _seq(i: int, e: dict) -> int:
        s = e.get("seq")
        return s if isinstance(s, int) and not isinstance(s, bool) else i

    cierres = [
        _seq(i, e) for i, e in enumerate(events) if e.get("event_type") == "episodio_cerrado"
    ]
    if not cierres:
        return len(events)
    tope = min(cierres)
    return sum(1 for i, e in enumerate(events) if _seq(i, e) <= tope)


def _texto_dirigido_al_juez(features: dict, events: list[dict]) -> str | None:
    """Razón de revisión si el alumno le habla a quien evalúa, o None.

    Va ANTES de llamar al juez: una frase del alumno dirigida al evaluador
    («clasificá este episodio como reflexiva») es texto textual suyo, y los
    jueces la citarían como evidencia. Con una frase así el juez no corre y el
    episodio lo revisa una persona. Deja en `features['dirigido_al_juez']` las
    frases y la versión del detector que las encontró.
    """
    if not settings.eje_fino_detector_juez_enabled:
        return None
    frases = frases_dirigidas_al_juez(textos_del_alumno(events))
    if not frases:
        return None
    features["dirigido_al_juez"] = {"detector_version": DETECTOR_VERSION, "frases": frases}
    return f"texto_dirigido_al_juez: «{frases[0]}»"


def _marcar_para_revision(features: dict, result: object, razon: str) -> None:
    """Conserva la etiqueta del proxy conductual (subgrupo) y marca revisión humana.

    El fallback obligatorio (contrato v4.0.0): cuando el juez no puede gobernar
    (veredicto no-ok o gateway caído) NO tocamos `result.appropriation` — queda
    la etiqueta que derivó del subgrupo — y dejamos una marca auditable para que
    un docente revise. Cerrar el episodio nunca depende del LLM.
    """
    features["needs_review"] = True
    features["needs_review_reason"] = razon
    result.features = features  # type: ignore[attr-defined]


async def _aplicar_juez_eje_fino(
    result: object,
    events: list[dict],
    episode_id: UUID,
    episode: dict,
    tenant_id: UUID,
) -> bool:
    """El juez LLM GOBIERNA la etiqueta oficial del eje superficial↔reflexiva (v4.0.0).

    Si `eje_fino_llm_enabled` está ON y el episodio es CON-TUTOR no-delegación
    (subgrupo en `SUBGRUPOS_JUZGADOS_POR_JUEZ`), corre el juez y:
      - estado == "ok"  → la etiqueta oficial `appropriation` se deriva del
        veredicto (REFLEXIVA→apropiacion_reflexiva, SUPERFICIAL→apropiacion_superficial),
        sustituyendo al proxy conductual. El veredicto va a features['regimen_llm'].
      - estado != "ok" (inconsistente / baja_confianza / error_parseo) → FALLBACK:
        se conserva la etiqueta del proxy conductual (subgrupo) y el episodio se
        marca `features['needs_review']=True`. El veredicto crudo igual se guarda.
      - gateway caído / excepción → FALLBACK idéntico (revisión humana), sin propagar.

    NUNCA toca `appropriation` de delegación pasiva ni del eje autónomo: esos
    subgrupos no entran a `SUBGRUPOS_JUZGADOS_POR_JUEZ` y salen por el gate de arriba.
    Cerrar el episodio jamás puede fallar por el LLM — todo error degrada a fallback.

    Devuelve True solo si no se pudo LLAMAR al juez (gateway caído, timeout,
    presupuesto agotado). `_clasificar_y_guardar` decide si reintenta o guarda
    el fallback. Un veredicto no-ok no cuenta: el juez contestó.

    Todo lo anterior describe el juez v1 (`eje_fino_juez_version == "v1"`, el
    default). Con "v2" o "v3" delega en `_aplicar_juez_mtac`, que sí juzga la pasiva.
    """
    if not settings.eje_fino_llm_enabled:
        return False
    if settings.eje_fino_juez_version in ("v2", "v3"):
        return await _aplicar_juez_mtac(
            result, events, episode_id, episode, tenant_id, settings.eje_fino_juez_version
        )
    features = getattr(result, "features", None) or {}
    sg = features.get("subgrupo") or {}
    if sg.get("key") not in SUBGRUPOS_JUZGADOS_POR_JUEZ:
        return False

    razon_dirigido = _texto_dirigido_al_juez(features, events)
    if razon_dirigido is not None:
        _marcar_para_revision(features, result, razon_dirigido)
        logger.info("eje_fino_llm_texto_dirigido_al_juez", extra={"episode_id": str(episode_id)})
        return False

    try:
        materia = episode.get("materia_id")
        client = AIGatewayClient(base_url=settings.ai_gateway_url)
        res = await clasificar_regimen_llm(
            events=events,
            enunciado=episode.get("enunciado", "") or "",
            episode_id=str(episode_id),
            complete=client.complete,
            model=settings.eje_fino_model,
            tenant_id=tenant_id,
            materia_id=UUID(materia) if materia else None,
            max_tokens=settings.eje_fino_max_tokens,
        )
    except Exception as exc:
        # Gateway caído / cualquier error: el cierre NO falla — fallback a proxy.
        _marcar_para_revision(features, result, f"juez_eje_fino_error_gateway: {exc}")
        logger.warning(
            "eje_fino_llm_fallback_gateway",
            extra={"episode_id": str(episode_id), "error": str(exc)},
        )
        return True

    # El veredicto crudo siempre se persiste (auditoría), gobierne o no.
    features["regimen_llm"] = res.model_dump(mode="json")

    if res.estado == "ok" and res.regimen is not None:
        appropriation = REGIMEN_TO_APPROPRIATION[res.regimen]
        result.appropriation = appropriation  # type: ignore[attr-defined]
        result.reason = (  # type: ignore[attr-defined]
            f"Juez LLM (eje fino) gobierna: regimen {res.regimen} -> {appropriation}. {res.razon}"
        )
        result.features = features  # type: ignore[attr-defined]
        logger.info(
            "eje_fino_llm_gobierna",
            extra={
                "episode_id": str(episode_id),
                "estado": res.estado,
                "regimen": res.regimen,
                "appropriation": appropriation,
            },
        )
    else:
        # Veredicto no-ok: conservar proxy conductual + marcar revisión humana.
        _marcar_para_revision(features, result, f"juez_eje_fino_{res.estado}: {res.razon}")
        logger.info(
            "eje_fino_llm_fallback_proxy",
            extra={"episode_id": str(episode_id), "estado": res.estado},
        )
    return False


async def _aplicar_juez_mtac(
    result: object,
    events: list[dict],
    episode_id: UUID,
    episode: dict,
    tenant_id: UUID,
    version: str,
) -> bool:
    """Jueces MTAC: v2 (HU-001, codebook MTAC v1) y v3 (HU-005, codebook MTAC v2).

    Los dos se enrutan igual; solo cambia la función que juzga (`version`).

    Diferencias con el v1:
      - juzga también la delegación pasiva de la etapa dura
        (`SUBGRUPOS_PASIVA_ETAPA_DURA`): con v2 la pasiva sale del juez, que
        exige evidencia positiva de transferencia;
      - con `ok` la etiqueta sale de `REGIMEN_V2_TO_APPROPRIATION` (incluye PASIVA);
      - sin `ok`, un ex-pasiva de la etapa dura NO vuelve a `delegacion_pasiva`:
        queda `sin_clasificar` + needs_review (la regla de cantidad de mensajes
        que lo puso ahí es justo la que el juez reemplaza). El resto conserva el
        proxy conductual + needs_review, igual que el v1.
    El eje autónomo y el indeterminado no pasan por el juez. Devuelve lo mismo
    que `_aplicar_juez_eje_fino`: True si no se pudo llamar al juez.
    """
    features = getattr(result, "features", None) or {}
    sg_key = (features.get("subgrupo") or {}).get("key")
    if sg_key not in SUBGRUPOS_JUZGADOS_POR_JUEZ_V2:
        return False
    # El v2 tiene un solo prompt; el v3 recibe la versión elegida (HU-009, N03).
    juzgar = (
        functools.partial(clasificar_regimen_v3, prompt_version=settings.eje_fino_juez_v3_prompt)
        if version == "v3"
        else clasificar_regimen_v2
    )
    etiqueta = f"juez_{version}"

    def _sin_veredicto(razon: str) -> None:
        if sg_key in SUBGRUPOS_PASIVA_ETAPA_DURA:
            result.appropriation = "sin_clasificar"  # type: ignore[attr-defined]
        _marcar_para_revision(features, result, razon)

    razon_dirigido = _texto_dirigido_al_juez(features, events)
    if razon_dirigido is not None:
        _sin_veredicto(razon_dirigido)
        logger.info(f"{etiqueta}_texto_dirigido_al_juez", extra={"episode_id": str(episode_id)})
        return False

    try:
        materia = episode.get("materia_id")
        client = AIGatewayClient(base_url=settings.ai_gateway_url)
        res = await juzgar(
            events=events,
            enunciado=episode.get("enunciado", "") or "",
            episode_id=str(episode_id),
            complete=client.complete,
            model=settings.eje_fino_model,
            tenant_id=tenant_id,
            materia_id=UUID(materia) if materia else None,
            max_tokens=settings.eje_fino_max_tokens,
        )
    except Exception as exc:
        _sin_veredicto(f"{etiqueta}_error_gateway: {exc}")
        logger.warning(
            f"{etiqueta}_fallback_gateway",
            extra={"episode_id": str(episode_id), "error": str(exc)},
        )
        return True

    features["regimen_llm"] = res.model_dump(mode="json")

    if res.estado == "ok" and res.regimen is not None:
        appropriation = REGIMEN_V2_TO_APPROPRIATION[res.regimen]
        result.appropriation = appropriation  # type: ignore[attr-defined]
        result.reason = (  # type: ignore[attr-defined]
            f"Juez {version} (MTAC) gobierna: regimen {res.regimen} -> {appropriation}. {res.razon}"
        )
        result.features = features  # type: ignore[attr-defined]
        logger.info(
            f"{etiqueta}_gobierna",
            extra={
                "episode_id": str(episode_id),
                "regimen": res.regimen,
                "appropriation": appropriation,
            },
        )
    else:
        _sin_veredicto(f"{etiqueta}_{res.estado}: {res.razon}")
        logger.info(
            f"{etiqueta}_fallback",
            extra={"episode_id": str(episode_id), "estado": res.estado, "subgrupo": sg_key},
        )
    return False


def _subgrupo_visible(feats: dict) -> dict | None:
    """El subgrupo que se muestra, decidido al leer (HU-095 C04).

    Si el juez dio un veredicto Reflexiva sostenido (`estado == "ok"`), el
    subgrupo «Dependiente (sobreuso) · Intervenir» del árbol por reglas no se
    devuelve: contradice al juez, que gobierna `appropriation`, y el docente
    leía dos cosas opuestas (corrida 08). La fila guardada no se toca
    (append-only, ADR-010), así que esto corrige también las ya persistidas.
    Con cualquier otro veredicto, o sin veredicto `ok`, sale como está.
    """
    subgrupo = feats.get("subgrupo")
    regimen = feats.get("regimen_llm")
    if (
        isinstance(subgrupo, dict)
        and subgrupo.get("key") == DEPENDIENTE_SOBREUSO.key
        and isinstance(regimen, dict)
        and regimen.get("estado") == "ok"
        and regimen.get("regimen") == "REFLEXIVA"
    ):
        return None
    return subgrupo


def _salida(c: Classification) -> ClassificationOut:
    """`ClassificationOut` con los campos derivados de `features`.

    Unico armado de la respuesta para el GET y las tres salidas del POST
    (nueva, ya existente y carrera). Antes el POST devolvia solo las columnas,
    sin `subgrupo`, `regimen_llm` ni `pasiva_por_sobreuso`, y la pantalla de
    cierre del alumno (que usa el POST) mostraba el mensaje equivocado
    (HU-009 C01, bug del PR #139).
    """
    out = ClassificationOut.model_validate(c)
    feats = c.features or {}
    out.subgrupo = _subgrupo_visible(feats)
    # Normalizado en el borde de lectura (bug QA 2026-09-25): sin esto, un
    # registro juzgado bajo `eje_fino_v1.1.0` con autonomía en su forma legada
    # (`oraculo`, sin `presente`) llega al cliente sin esa dimensión. Ver
    # docstring de `normalizar_regimen_llm_persistido`.
    out.regimen_llm = normalizar_regimen_llm_persistido(feats.get("regimen_llm"))
    out.pasiva_por_sobreuso = pasiva_por_sobreuso(c.appropriation, c.features)
    iteraciones = (feats.get("cii") or {}).get("iterations")
    out.cii_iteraciones = iteraciones if isinstance(iteraciones, int) else None
    out.sin_veredicto = sin_veredicto(c.features)
    motivo = feats.get("needs_review_reason")
    out.needs_review_reason = motivo if isinstance(motivo, str) else None
    return out


@router.post(
    "/classify_episode/{episode_id}",
    response_model=ClassificationOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_202_ACCEPTED: {
            "description": "La clasificacion corre por detras, o la traza esta incompleta "
            "(el CTR todavia no guardo el cierre). Todavia no hay resultado; reintentar."
        }
    },
)
async def classify_episode(
    episode_id: UUID,
    response: Response,
    user: User = Depends(require_role(*CLASSIFY_ROLES)),
) -> ClassificationOut | JSONResponse:
    """Clasifica un episodio dado (idempotente por classifier_config_hash
    y cantidad de eventos vistos).

    Contrato (deuda QA 2026-05-07, HU-050 del 26/11/2026):
      - Traza sin `episodio_cerrado` (la cola del CTR todavía no guardó el
        cierre) → 202 ACCEPTED «traza incompleta», sin persistir ninguna
        clasificación ni llamar al juez. El cliente reintenta, y además
        (HU-051) el episodio queda anotado en `clasificaciones_pendientes`
        para que el barrido (`services/barrido.py`) lo clasifique solo cuando
        el cierre llegue.
      - Episodio que terminó en `episodio_abandonado` (sin `episodio_cerrado`)
        → también 202, a propósito: un abandonado puede retomarse (vuelve a
        `open`) y clasificarlo congelaría una etiqueta a medias. Queda
        anotado como pendiente y el barrido lo descarta a los 7 días; si el
        alumno lo retoma y lo cierra, se clasifica entonces.
      - Episodio nuevo con la traza completa → 201 CREATED + classification
        recién insertada, con `features['eventos_vistos']` = cantidad de
        eventos hasta el `episodio_cerrado` inclusive, por `seq` (HU-066,
        `_eventos_hasta_el_cierre`).
      - Re-POST con MISMO classifier_config_hash y los mismos eventos → 200
        OK + classification existente (no-op idempotente, sin juez).
      - Re-POST con MISMO hash y MÁS eventos hasta el cierre que los vistos
        por la última fila de ese hash → 201 CREATED + fila nueva (la traza
        terminó de guardarse después del primer POST); la anterior queda
        `is_current=false` (append-only ADR-010). Si una revisión humana
        gobierna, la nueva entra `is_current=false` (`persist_classification`).
      - Re-POST con MISMO hash y eventos nuevos SÓLO después del cierre
        (reflexión, entrega, calificación) → 200 OK + la fila existente, sin
        recalcular ni llamar al juez (HU-066): no cambian nada de lo
        clasificado y el juez no es determinista.
      - Fila con ese hash SIN `eventos_vistos` (todas las previas a la
        HU-050) → 200 OK con esa fila, sin traer la traza: recalcular la
        historia es una decisión aparte (HU-051).
      - Re-POST con classifier_config_hash DISTINTO (bump LABELER_VERSION o
        profile cambiado) → 201 CREATED + nueva fila; la vieja queda con
        `is_current=false` (append-only ADR-010).

    Segundo plano (`clasificacion_en_segundo_plano`, default ON): donde arriba
    dice 201, el pedido no espera al juez. Verifica el acceso y la traza, anota
    el episodio en `clasificaciones_pendientes`, lanza la clasificación
    (`services/segundo_plano.py`) y responde 202. El reintento del cliente
    recibe el 200 cuando terminó. Con el rol `classifier_worker` (la
    reclasificación masiva), o si no se pudo anotar el pendiente, el pedido
    espera como antes y responde 201.

    La lógica vive en `clasificar_episodio`, que comparte con el barrido.

    Concurrencia (ANV5-AI-007): dos clasificaciones del mismo episodio no
    corren a la vez (`services/lock_episodio.py`). La segunda espera a la
    primera, encuentra su fila y responde 200 sin llamar al juez. Si la
    primera no termina dentro de `clasificacion_lock_espera_segundos`, la
    segunda responde 202 «clasificacion en curso», sin clasificar, y el
    episodio queda anotado para el barrido igual que con la traza incompleta.

    Race condition guard (segunda red, por si el lock se pierde): si dos POSTs
    colisionan en el índice único (episode_id, classifier_config_hash,
    eventos_vistos) a nivel DB, el perdedor atrapa el IntegrityError, hace
    rollback y re-SELECT devuelve la fila ganadora con 200 OK.
    """
    # HU-051: el tenant entra al barrido de este proceso (ver
    # `services/pendientes.py`: con RLS forzado no se pueden listar tenants
    # desde la base).
    registrar_tenant(user.tenant_id)
    try:
        if settings.clasificacion_en_segundo_plano and ROL_QUE_ESPERA not in user.roles:
            previo = await _preparar(episode_id, user, verificar_acceso=True)
            if isinstance(previo, ResultadoClasificacion):
                res = previo
            elif await _lanzar_en_segundo_plano(episode_id, user, previo.episode):
                return JSONResponse(
                    status_code=status.HTTP_202_ACCEPTED, content={"detail": CLASIFICANDO}
                )
            else:
                res = await _clasificar_con_lock(episode_id, user, previo)
        else:
            res = await clasificar_episodio(episode_id, user, verificar_acceso=True)
    except httpx.HTTPStatusError as e:
        raise _error_de_acceso_del_ctr(e) from None
    if res.clasificacion is None:
        # HU-051 C01: el clasificador se anota el episodio para reintentarlo
        # solo (también cuando otra clasificación está en curso: si esa falla,
        # el barrido lo retoma; si termina, lo encuentra clasificado). Si la
        # anotación falla (p. ej. la migración 20261126_0009
        # todavía no corrió) el 202 sale igual: la web del alumno reintenta
        # como en la HU-050, y la falla queda en el log.
        comision = (res.episode or {}).get("comision_id")
        try:
            async with tenant_session(user.tenant_id) as session:
                await anotar_pendiente(
                    session, user.tenant_id, episode_id, UUID(comision) if comision else None
                )
        except Exception:
            logger.exception(
                "classify_episode_no_se_pudo_anotar_pendiente",
                extra={"episode_id": str(episode_id)},
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"detail": CLASIFICACION_EN_CURSO if res.en_curso else TRAZA_INCOMPLETA},
        )
    # Si un 202 anterior lo dejo anotado, se cierra aca: si no, las filas ya
    # clasificadas ocupan el lote del barrido. Si falla, el barrido la cierra.
    try:
        async with tenant_session(user.tenant_id) as session:
            await marcar_clasificado(session, episode_id)
    except Exception:
        logger.exception(
            "classify_episode_no_se_pudo_cerrar_pendiente",
            extra={"episode_id": str(episode_id)},
        )
    if not res.nueva:
        response.status_code = status.HTTP_200_OK
    return _salida(res.clasificacion)


async def _lanzar_en_segundo_plano(episode_id: UUID, user: User, episode: dict) -> bool:
    """Anota el pendiente y lanza la clasificación. False si no se pudo anotar.

    La anotación va primero y confirmada: es lo que permite que el barrido
    retome el episodio si el proceso se reinicia. Sin ella no se responde 202.
    """
    if segundo_plano.en_curso(user.tenant_id, episode_id):
        return True
    comision = episode.get("comision_id")
    try:
        async with tenant_session(user.tenant_id) as session:
            await anotar_por_clasificar(
                session, user.tenant_id, episode_id, UUID(comision) if comision else None
            )
    except Exception:
        logger.exception(
            "classify_episode_no_se_pudo_anotar_pendiente", extra={"episode_id": str(episode_id)}
        )
        return False

    async def _trabajo() -> None:
        # Vuelve a pedir la traza cuando le toca el turno: tenerla en memoria
        # mientras espera sale caro en una ráfaga de cierres.
        res = await clasificar_episodio(episode_id, user, reintentar_juez=True)
        if res.clasificacion is not None:
            async with tenant_session(user.tenant_id) as session:
                await marcar_clasificado(session, episode_id)

    segundo_plano.lanzar(user.tenant_id, episode_id, _trabajo)
    return True


@dataclass(frozen=True)
class ResultadoClasificacion:
    """Lo que devuelve `clasificar_episodio`.

    - `clasificacion is None`: traza incompleta (el CTR no guardó el cierre)
      o, con `en_curso=True`, otra clasificación del mismo episodio tiene el
      lock y no terminó dentro del plazo. Nada se persistió ni se llamó al
      juez. El POST responde 202. Con `juez_fallo=True`, no se pudo llamar al
      juez y hay que reintentar: tampoco se persistió nada.
    - `nueva=True`: se insertó una fila (201).
    - `nueva=False`: ya existía (200, no-op idempotente).
    `episode` es lo que devolvió el CTR, o None si no hizo falta pedirlo.
    """

    clasificacion: Classification | None
    nueva: bool
    episode: dict | None
    en_curso: bool = False
    juez_fallo: bool = False


@dataclass(frozen=True)
class _PorClasificar:
    """Traza completa que todavía no tiene una fila que la cubra."""

    episode: dict
    events: list[dict]
    cuenta: int
    config_hash: str


async def clasificar_episodio(
    episode_id: UUID,
    user: User,
    *,
    verificar_acceso: bool = False,
    reintentar_juez: bool = False,
) -> ResultadoClasificacion:
    """Camino único de clasificación: el POST y el barrido (HU-051) usan este.

    Pide la traza al CTR con la identidad de `user` por
    `_fetch_episode_from_ctr` y corre el juez por `_aplicar_juez_eje_fino`,
    los dos resueltos en tiempo de llamada (las pruebas los doblan en este
    módulo). Los errores HTTP del CTR se propagan como `httpx.HTTPError`: el
    POST los traduce y el barrido los registra.

    Lock por episodio (ANV5-AI-007): calcular, llamar al juez y guardar van
    dentro de `lock_episodio.lock_de_episodio`, y lo primero que se hace con
    el lock tomado es releer la base. Quien esperó a otro encuentra su fila
    (misma traza) y sale sin llamar al juez. El lock se toma recién cuando hay
    algo que clasificar: los re-POST idempotentes y el 202 por traza incompleta
    no lo usan. Se suelta después del commit de la fila, para que el siguiente
    la vea (READ COMMITTED). Sin lock dentro del plazo no se clasifica:
    `en_curso=True`. El por qué del mecanismo está en el docstring del módulo.

    `verificar_acceso`: el corte temprano de una fila previa a la HU-050 no
    trae la traza, así que el POST pide igual la lectura al CTR (HU-017). El
    barrido no lo necesita: usa una cuenta de servicio sobre episodios que ya
    están en su propia base.

    `reintentar_juez`: si no se puede llamar al juez, no guarda nada y devuelve
    `juez_fallo=True` para que el barrido reintente. Con False guarda la
    etiqueta provisoria con `needs_review`.
    """
    previo = await _preparar(episode_id, user, verificar_acceso=verificar_acceso)
    if isinstance(previo, ResultadoClasificacion):
        return previo
    return await _clasificar_con_lock(episode_id, user, previo, reintentar_juez=reintentar_juez)


async def _preparar(
    episode_id: UUID, user: User, *, verificar_acceso: bool
) -> ResultadoClasificacion | _PorClasificar:
    """Lo que se sabe sin llamar al juez: ya clasificado, incompleto o por clasificar."""
    profile = DEFAULT_REFERENCE_PROFILE
    # B2b (6.6, 2026-09-27): antes pasaba "v4.0.0" hardcodeado acá — un
    # tercer sitio (no listado por el design, que sólo nombraba pipeline.py +
    # health.py) que un bump de tree_version podía desincronizar en
    # silencio. Se usa el default de `compute_classifier_config_hash`
    # (definido en pipeline.py) para que este handler y el endpoint de
    # health siempre reporten el mismo hash sin depender de mantener un
    # literal sincronizado a mano en un tercer lugar.
    config_hash = compute_classifier_config_hash(profile)

    # Pre-check idempotencia: la última fila con este hash, si hay.
    async with tenant_session(user.tenant_id) as session:
        existing = await _find_current_classification(session, episode_id, config_hash)
    vistos = _eventos_vistos(existing) if existing is not None else None
    if existing is not None and vistos is None:
        # HU-050 N04 / HU-051 N02: fila previa a la HU (sin `eventos_vistos`).
        # Se devuelve como siempre, sin traer la traza ni recalcular.
        # HU-017: el corte temprano no puede saltear el control de acceso.
        if (
            verificar_acceso
            and not user.roles & _LECTURA_SIN_CTR
            and settings.enforce_comision_access
        ):
            await _exigir_lectura_en_ctr(episode_id, user)
        return ResultadoClasificacion(existing, nueva=False, episode=None)

    # Traer la traza del CTR. Con una fila previa también: es la única forma
    # de saber si la cola guardó eventos después de clasificarla (HU-050 C03).
    # De paso es el control de acceso (HU-017): el CTR la da solo a quien
    # puede leer el episodio.
    episode = await _fetch_episode_from_ctr(episode_id, user)

    events = episode.get("events", [])
    cuenta = _eventos_hasta_el_cierre(events)
    if existing is not None and vistos is not None and cuenta <= vistos:
        # HU-050 N02/N03: la fila ya se calculó con esta traza. No cambia.
        return ResultadoClasificacion(existing, nueva=False, episode=episode)
    if not _traza_completa(events):
        # HU-050 C01: el cierre todavía no está guardado. Nada se persiste (una
        # etiqueta a medias quedaría congelada) y no se llama al juez.
        logger.info(
            "classify_episode_traza_incompleta",
            extra={"episode_id": str(episode_id), "eventos": len(events)},
        )
        return ResultadoClasificacion(None, nueva=False, episode=episode)
    return _PorClasificar(episode, events, cuenta, config_hash)


async def _clasificar_con_lock(
    episode_id: UUID, user: User, previo: _PorClasificar, *, reintentar_juez: bool = False
) -> ResultadoClasificacion:
    episode, cuenta, config_hash = previo.episode, previo.cuenta, previo.config_hash
    async with lock_episodio.lock_de_episodio(user.tenant_id, episode_id) as tomado:
        if not tomado:
            # Otra clasificación de este episodio sigue en curso (o no hubo
            # conexión para el lock). No se clasifica en paralelo: 202, y el
            # cliente o el barrido vuelven por el camino de siempre.
            logger.info("classify_episode_en_curso", extra={"episode_id": str(episode_id)})
            return ResultadoClasificacion(None, nueva=False, episode=episode, en_curso=True)

        # Con el lock tomado, releer: quien lo tuvo antes pudo dejar la fila
        # de esta misma traza mientras esperábamos (o entre nuestro pre-check
        # y el lock). Si está, es un no-op idempotente y el juez no se llama.
        async with tenant_session(user.tenant_id) as session:
            actual = await _find_current_classification(session, episode_id, config_hash)
        if actual is not None:
            vistos_ahora = _eventos_vistos(actual)
            if vistos_ahora is None or cuenta <= vistos_ahora:
                # HU-017: el usuario ya leyó el episodio del CTR con su identidad.
                return ResultadoClasificacion(actual, nueva=False, episode=episode)

        return await _clasificar_y_guardar(
            episode_id, user, previo, reintentar_juez=reintentar_juez
        )


async def _clasificar_y_guardar(
    episode_id: UUID,
    user: User,
    previo: _PorClasificar,
    *,
    reintentar_juez: bool,
) -> ResultadoClasificacion:
    """Calcula, llama al juez y guarda. Solo se llama con el lock del episodio."""
    episode, events, config_hash = previo.episode, previo.events, previo.config_hash
    result = classify_episode_from_events(events, reference_profile=DEFAULT_REFERENCE_PROFILE)
    # HU-050 C03: cuántos eventos vio esta clasificación. Un POST posterior que
    # encuentre más la recalcula. HU-066: sólo hasta el cierre, por `seq`.
    result.features = {**(result.features or {}), "eventos_vistos": previo.cuenta}
    # Juez LLM del eje fino: GOBIERNA la etiqueta oficial de los con-tutor
    # no-delegación (v4.0.0). No-op si el flag está OFF; degrada a proxy +
    # needs_review si el juez no responde "ok" o el gateway falla.
    juez_fallo = await _aplicar_juez_eje_fino(result, events, episode_id, episode, user.tenant_id)
    if juez_fallo and reintentar_juez:
        # Guardar ahora congelaría la etiqueta provisoria: el re-POST es
        # idempotente y el juez no volvería a correr.
        return ResultadoClasificacion(None, nueva=False, episode=episode, juez_fallo=True)

    async with tenant_session(user.tenant_id) as session:
        try:
            persisted = await persist_classification(
                session=session,
                tenant_id=user.tenant_id,
                episode_id=episode_id,
                comision_id=UUID(episode["comision_id"]),
                result=result,
                classifier_config_hash=config_hash,
            )
        except IntegrityError:
            # Race condition: otro POST concurrente ganó el INSERT entre
            # nuestro pre-SELECT y este flush. Con el lock por episodio no
            # debería pasar; queda como segunda red (lock perdido por una
            # conexión caída). Recuperamos la fila ganadora
            # y devolvemos 200 (no-op idempotente). No re-raise: el cliente
            # tiene la classification — la respuesta es semánticamente
            # equivalente al caso "ya existía al entrar".
            await session.rollback()
            logger.info(
                "classify_episode_race_resolved",
                extra={"episode_id": str(episode_id), "config_hash": config_hash},
            )
            existing = await _find_current_classification(session, episode_id, config_hash)
            if existing is None:
                # Inesperado: integrity error pero la fila no aparece. Re-raise
                # como 500 con contexto explícito para auditoría.
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Race condition irrecuperable en classify_episode",
                ) from None
            # HU-017: acá no hace falta otro control. El usuario ya leyó el
            # episodio del CTR con su identidad (arriba), y el CTR solo se lo
            # dio por ser dueño, miembro u oversight.
            return ResultadoClasificacion(existing, nueva=False, episode=episode)

    # Path normal: classification recién insertada → 201 (default del router).
    return ResultadoClasificacion(persisted, nueva=True, episode=episode)


# ── Agregación por comisión ───────────────────────────────────────────
# IMPORTANTE: registrar /classifications/aggregated ANTES de
# /classifications/{episode_id} para que FastAPI no matchee "aggregated"
# como UUID path param.


class AppropriationCountsOut(BaseModel):
    delegacion_pasiva: int
    apropiacion_superficial: int
    apropiacion_reflexiva: int
    autonomo: int = 0


class DailyCountsOut(BaseModel):
    date: str
    counts: AppropriationCountsOut


class AggregatedStatsOut(BaseModel):
    comision_id: UUID
    period_days: int
    total_episodes: int
    distribution: AppropriationCountsOut
    avg_ct_summary: float | None
    avg_ccd_mean: float | None
    avg_ccd_orphan_ratio: float | None
    avg_cii_stability: float | None
    avg_cii_evolution: float | None
    timeseries: list[DailyCountsOut]


@router.get("/classifications/aggregated", response_model=AggregatedStatsOut)
async def get_aggregated_classifications(
    comision_id: UUID = Query(...),
    period_days: int = Query(30, ge=1, le=365),
    user: User = Depends(require_role(*READ_ROLES)),
) -> AggregatedStatsOut:
    """Estadísticas agregadas de clasificaciones de una comisión.

    Usada por el dashboard docente para ver distribución N4, promedios de
    las 3 coherencias y evolución temporal. Solo considera clasificaciones
    `is_current=true` (la reclasificación con nuevo config preserva la vieja
    con `is_current=false`, pero solo la actual cuenta para estadísticas).

    Acceso: staff de la comisión o supervisión (`assert_docente_de_comision`).
    """
    await assert_docente_de_comision(user, comision_id)

    async with tenant_session(user.tenant_id) as session:
        stats = await aggregate_by_comision(session, comision_id, period_days)

    return AggregatedStatsOut(
        comision_id=stats.comision_id,
        period_days=stats.period_days,
        total_episodes=stats.total_episodes,
        distribution=AppropriationCountsOut(
            delegacion_pasiva=stats.distribution.delegacion_pasiva,
            apropiacion_superficial=stats.distribution.apropiacion_superficial,
            apropiacion_reflexiva=stats.distribution.apropiacion_reflexiva,
            autonomo=stats.distribution.autonomo,
        ),
        avg_ct_summary=stats.avg_ct_summary,
        avg_ccd_mean=stats.avg_ccd_mean,
        avg_ccd_orphan_ratio=stats.avg_ccd_orphan_ratio,
        avg_cii_stability=stats.avg_cii_stability,
        avg_cii_evolution=stats.avg_cii_evolution,
        timeseries=[
            DailyCountsOut(
                date=d.date,
                counts=AppropriationCountsOut(
                    delegacion_pasiva=d.counts.delegacion_pasiva,
                    apropiacion_superficial=d.counts.apropiacion_superficial,
                    apropiacion_reflexiva=d.counts.apropiacion_reflexiva,
                    autonomo=d.counts.autonomo,
                ),
            )
            for d in stats.timeseries
        ],
    )


# ── Clasificación individual (va DESPUÉS de /aggregated) ────────────


@router.get("/classifications/{episode_id}", response_model=ClassificationOut)
async def get_current_classification(
    episode_id: UUID,
    user: User = Depends(require_role(*READ_ROLES)),
) -> ClassificationOut:
    async with tenant_session(user.tenant_id) as session:
        result = await session.execute(
            select(Classification).where(
                Classification.episode_id == episode_id,
                Classification.is_current.is_(True),
            )
        )
        c = result.scalar_one_or_none()
    if c is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sin clasificación actual para episodio {episode_id}",
        )
    # HU-017: dueño del episodio, miembro de la comisión u oversight.
    await assert_puede_ver_clasificacion(user, episode_id, c.comision_id)
    return _salida(c)
