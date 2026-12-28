"""Clientes HTTP hacia los otros servicios.

El tutor depende de 4 servicios:
  - governance-service: prompt activo + hash
  - content-service: retrieval RAG con comision_id
  - ai-gateway: invocación al LLM con budget
  - ctr-service: emisión de eventos de la cadena criptográfica
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

import httpx
from platform_observability import headers_de_servicio

from tutor_service.services.texto_seguro import limpiar_para_ctr

logger = logging.getLogger(__name__)


def _token_de_servicio() -> dict[str, str]:
    """`X-Internal-Service-Token` para las llamadas directas a otros servicios.

    Sin él, un servicio con `REQUIRE_GATEWAY_SIGNATURE` prendido rechaza la
    llamada con 401 (no lleva la firma del gateway). Con el token propio del
    servicio manda también su nombre (ANV5-AUTH-003). Sin token => `{}`.
    """
    from tutor_service.config import settings

    return headers_de_servicio(settings, "tutor")


@dataclass
class PromptConfig:
    name: str
    version: str
    content: str
    hash: str


@dataclass
class RetrievedChunk:
    id: UUID
    contenido: str
    material_nombre: str
    score_rerank: float | None


@dataclass
class RetrievalResult:
    chunks: list[RetrievedChunk]
    chunks_used_hash: str
    latency_ms: float


class GovernanceClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 10.0,
        internal_service_token: str = "",
        service_headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.internal_service_token = internal_service_token
        # ANV5-AUTH-003: headers de procedencia ya armados (token propio más
        # nombre del emisor). Si vienen, mandan sobre `internal_service_token`.
        self.service_headers = service_headers
        self._client = httpx.AsyncClient(timeout=timeout)

    def _service_headers(self) -> dict[str, str]:
        """Header de procedencia service-to-service (A0.1/A0.4).

        Solo se manda si hay token configurado. Token vacio => dict vacio =>
        request identico al comportamiento previo (backward-compat flag-OFF).
        """
        if self.service_headers is not None:
            return dict(self.service_headers)
        if self.internal_service_token:
            return {"X-Internal-Service-Token": self.internal_service_token}
        return {}

    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        client = self._client
        r = await client.get(
            f"{self.base_url}/api/v1/prompts/{name}/{version}",
            headers=self._service_headers(),
        )
        r.raise_for_status()
        data = r.json()
        return PromptConfig(
            name=data["name"],
            version=data["version"],
            content=data["content"],
            hash=data["hash"],
        )

    async def get_active_configs(self) -> dict:
        client = self._client
        r = await client.get(
            f"{self.base_url}/api/v1/active_configs",
            headers=self._service_headers(),
        )
        r.raise_for_status()
        return r.json()


class ContentClient:
    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=timeout)

    async def retrieve(
        self,
        query: str,
        top_k: int,
        tenant_id: UUID,
        caller_id: UUID,
        materia_id: UUID | None = None,
        comision_id: UUID | None = None,
    ) -> RetrievalResult:
        """Retrieve chunks del RAG. Prefiere materia_id; comision_id como fallback.

        Guards defensivos contra 422 del content-service:
        - query vacio → resultado vacio sin pegar al endpoint
        - sin scope (materia_id y comision_id None) → idem
        """
        if not query or not query.strip():
            logger.debug("retrieve skipped: query vacio")
            return RetrievalResult(
                chunks=[],
                chunks_used_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                latency_ms=0.0,
            )
        if materia_id is None and comision_id is None:
            logger.warning(
                "retrieve skipped: ni materia_id ni comision_id (tenant=%s)",
                tenant_id,
            )
            return RetrievalResult(
                chunks=[],
                chunks_used_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                latency_ms=0.0,
            )

        headers = {
            # Service-account headers (F3). En F5 migramos a mTLS.
            "X-User-Id": str(caller_id),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "tutor-service@platform.internal",
            "X-User-Roles": "tutor_service",
            **_token_de_servicio(),
        }
        payload: dict[str, object] = {
            "query": query,
            "top_k": top_k,
            "score_threshold": 0.3,
        }
        if materia_id is not None:
            payload["materia_id"] = str(materia_id)
        elif comision_id is not None:
            payload["comision_id"] = str(comision_id)
        client = self._client
        r = await client.post(
            f"{self.base_url}/api/v1/retrieve",
            json=payload,
            headers=headers,
        )
        r.raise_for_status()
        data = r.json()
        chunks = [
            RetrievedChunk(
                id=UUID(c["id"]),
                contenido=c["contenido"],
                material_nombre=c["material_nombre"],
                score_rerank=c.get("score_rerank"),
            )
            for c in data["chunks"]
        ]
        return RetrievalResult(
            chunks=chunks,
            chunks_used_hash=data["chunks_used_hash"],
            latency_ms=data["latency_ms"],
        )


class AIGatewayClient:
    # HU-116: el ai-gateway arma la respuesta entera antes del primer byte y la
    # reintenta si sale vacía; con 4096 tokens, 60 s no alcanzaba. Tiene que
    # quedar por debajo de los 120 s del api-gateway (proxy_client_timeout_seconds),
    # que corta la ruta del mensaje: si no, el alumno recibe un corte opaco.
    def __init__(
        self,
        base_url: str,
        timeout: float = 110.0,
        internal_service_token: str = "",
        service_headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.internal_service_token = internal_service_token
        # ANV5-AUTH-003: ver `GovernanceClient`.
        self.service_headers = service_headers
        self._client = httpx.AsyncClient(timeout=timeout)

    async def stream(
        self,
        messages: list[dict],
        model: str,
        tenant_id: UUID,
        temperature: float = 0.7,
        # HU-116: DeepSeek V4.1 Flash razona antes de responder y con 2048 a
        # veces gastaba todo el tope pensando (finish_reason=length) sin texto.
        max_tokens: int = 4096,
        materia_id: UUID | None = None,
    ) -> AsyncIterator[dict]:
        """Yieldea eventos del SSE del ai-gateway en forma de dict.

        Formato de los dicts yieldados:
          - {"type": "chunk", "content": "..."} — cada token/chunk de texto.
          - {"type": "usage", "provider": "...", "tokens_input": int,
             "tokens_output": int} — UN UNICO evento al final del stream,
             con la metadata necesaria para auditoria CTR del `tutor_respondio`
             (backlog QA 2026-05-07: gap auditoria doctoral de costos de LLM).
             Si el ai-gateway no la incluye (compat con versiones viejas
             del endpoint SSE), no se yieldea el dict — el caller debe
             tratar la metadata como opcional.

        Args:
            materia_id: ADR-040 (Sec 6.2). Cuando esta presente, el resolver
                BYOK del ai-gateway busca key con scope=materia primero;
                fallback a scope=tenant si no hay match. None = legacy o
                no resoluble — degrada a tenant_fallback.
        """
        headers = {
            "X-Tenant-Id": str(tenant_id),
            "X-Caller": "tutor-service",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        # Header de procedencia service-to-service (A0.1/A0.4). Solo se agrega
        # si hay token configurado; vacio => no se manda => request identico al
        # comportamiento previo. No altera payload ni el streaming SSE.
        if self.service_headers is not None:
            headers.update(self.service_headers)
        elif self.internal_service_token:
            headers["X-Internal-Service-Token"] = self.internal_service_token
        payload: dict[str, object] = {
            "messages": messages,
            "model": model,
            "feature": "tutor",
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if materia_id is not None:
            payload["materia_id"] = str(materia_id)
        body = json.dumps(payload)

        client = self._client
        async with client.stream(
            "POST",
            f"{self.base_url}/api/v1/stream",
            content=body,
            headers=headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line or not line.startswith("data: "):
                    continue
                try:
                    event = json.loads(line[6:])
                except json.JSONDecodeError:
                    continue
                etype = event.get("type")
                if etype == "token":
                    yield {"type": "chunk", "content": event.get("content", "")}
                elif etype == "done":
                    # Backlog QA 2026-05-07/2026-05-18: el ai-gateway expone
                    # provider + tokens + estimated_cost_usd en el `done`
                    # event. Lo proyectamos como un dict "usage" para el
                    # caller (tutor_core). Si falta algun campo (compat con
                    # versiones viejas del endpoint), yieldeamos lo que haya
                    # — el caller maneja None.
                    if any(
                        k in event
                        for k in ("provider", "tokens_input", "tokens_output", "estimated_cost_usd")
                    ):
                        yield {
                            "type": "usage",
                            "provider": event.get("provider"),
                            "tokens_input": event.get("tokens_input"),
                            "tokens_output": event.get("tokens_output"),
                            "cost_usd": event.get("estimated_cost_usd"),
                        }
                elif etype == "error":
                    raise RuntimeError(event.get("message", "unknown error"))


class CTRClient:
    def __init__(self, base_url: str, timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = httpx.AsyncClient(timeout=timeout)

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        # ANV5-CTR-006: unico punto por el que sale todo evento hacia el CTR.
        # Un NUL o un sustituto suelto hace fallar el INSERT y manda el evento
        # a la DLQ; se limpian aca, antes de que el CTR calcule los hashes.
        limpio = limpiar_para_ctr(event)
        if limpio != event:
            logger.warning(
                "evento_con_caracteres_no_guardables episode_id=%s event_type=%s seq=%s: "
                "se quitaron antes de publicar",
                event.get("episode_id"),
                event.get("event_type"),
                event.get("seq"),
            )
            event = limpio
        headers = {
            "X-User-Id": str(caller_id),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "tutor-service@platform.internal",
            "X-User-Roles": "tutor_service",
            **_token_de_servicio(),
        }
        client = self._client
        r = await client.post(
            f"{self.base_url}/api/v1/events",
            json=event,
            headers=headers,
        )
        r.raise_for_status()
        data = r.json()
        return data["message_id"]

    async def find_open_episode(
        self,
        tenant_id: UUID,
        caller_id: UUID,
        student_pseudonym: UUID,
        problema_id: UUID,
        ejercicio_id: UUID | None = None,
    ) -> dict | None:
        """Busca un episodio sin cerrar (open|paused) del mismo contexto.

        Red de seguridad de idempotencia (fix episodios fantasma, 2026-06-17):
        consulta el ctr-service antes de abrir un episodio nuevo. Si hay match,
        devuelve `{episode_id, estado, problema_id, ejercicio_id}`; si no, None.

        Fail-soft a cargo del caller: si el ctr-service no responde, el caller
        decide degradar a apertura normal (no romper el flujo del estudiante).
        """
        headers = {
            "X-User-Id": str(caller_id),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "tutor-service@platform.internal",
            "X-User-Roles": "tutor_service",
            **_token_de_servicio(),
        }
        params: dict[str, str] = {
            "student_pseudonym": str(student_pseudonym),
            "problema_id": str(problema_id),
        }
        if ejercicio_id is not None:
            params["ejercicio_id"] = str(ejercicio_id)
        client = self._client
        r = await client.get(
            f"{self.base_url}/api/v1/episodes/open-match",
            headers=headers,
            params=params,
        )
        r.raise_for_status()
        data = r.json()
        return data if data else None

    async def find_closed_episode(
        self,
        tenant_id: UUID,
        caller_id: UUID,
        student_pseudonym: UUID,
        problema_id: UUID,
        ejercicio_id: UUID | None = None,
    ) -> dict | None:
        """Busca el episodio CERRADO más reciente del mismo contexto.

        Read-only (Mejora 2 · REAPERTURA, fix-pdf-auditoria-qa): usado por
        `get_episode_state` para encontrar de qué episodio cerrado heredar el
        último código cuando el episodio recién reabierto todavía no tiene
        ediciones propias — el mismo criterio que ya usa `find_open_episode`,
        pero filtrando por `estado == "closed"` server-side y devolviendo el
        más reciente por `closed_at`. Si hay match, devuelve
        `{episode_id, estado, problema_id, ejercicio_id}`; si no, None.
        """
        headers = {
            "X-User-Id": str(caller_id),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "tutor-service@platform.internal",
            "X-User-Roles": "tutor_service",
            **_token_de_servicio(),
        }
        params: dict[str, str] = {
            "student_pseudonym": str(student_pseudonym),
            "problema_id": str(problema_id),
        }
        if ejercicio_id is not None:
            params["ejercicio_id"] = str(ejercicio_id)
        client = self._client
        r = await client.get(
            f"{self.base_url}/api/v1/episodes/closed-match",
            headers=headers,
            params=params,
        )
        r.raise_for_status()
        data = r.json()
        return data if data else None

    async def get_episode(self, episode_id: UUID, tenant_id: UUID, caller_id: UUID) -> dict | None:
        """Lee el episodio + sus eventos desde el ctr-service.

        Returns:
            Dict con la forma de `EpisodeWithEvents` (id, tenant_id,
            comision_id, problema_id, estado, opened_at, closed_at,
            events=[{event_type, seq, payload, ts, ...}, ...]) si existe.
            None si el ctr-service responde 404.

        Raises:
            httpx.HTTPStatusError: en caso de 5xx u otros errores.
        """
        headers = {
            "X-User-Id": str(caller_id),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "tutor-service@platform.internal",
            "X-User-Roles": "tutor_service",
            **_token_de_servicio(),
        }
        client = self._client
        r = await client.get(
            f"{self.base_url}/api/v1/episodes/{episode_id}",
            headers=headers,
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
