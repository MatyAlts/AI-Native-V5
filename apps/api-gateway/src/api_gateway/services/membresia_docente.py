"""Quién es docente: lo decide la membresía, no un rol base (ANV5-AUTH-001).

Con `DOCENTE_POR_MEMBRESIA` prendido el gateway deja de dar el rol `docente` a
toda cuenta de Clerk y lo agrega solo a quien tiene al menos una asignación
vigente en `usuarios_comision`. Ese dato es del academic-service (ADR-003), así
que el gateway se lo pregunta por HTTP, con el token interno, a una ruta que
solo atiende a servicios (`GET /api/v1/interno/staff-vigente`, fuera del
`ROUTE_MAP`).

Para no sumar un pedido por request:

- La respuesta se guarda por usuario `ttl_seconds`. La caché tiene tamaño
  acotado y descarta la entrada más vieja.
- Varios pedidos a la vez del mismo usuario comparten una sola consulta.
- Si el academic-service no responde, se deja de preguntarle
  `pausa_tras_fallo_seconds`: un servicio caído no agrega su timeout a cada
  pedido.

Falla CERRADO: sin respuesta no hay rol `docente`, y el pedido sigue con los
demás roles. La única excepción es un valor guardado que venció hace menos de
`stale_seconds`: se usa mientras el academic-service no contesta, para que un
corte corto no deje a los docentes sin panel. Todo eso queda en el log.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass

import httpx
from platform_observability import service_token_headers

logger = logging.getLogger(__name__)

RUTA_STAFF_VIGENTE = "/api/v1/interno/staff-vigente"


class MembresiaNoDisponibleError(RuntimeError):
    """El academic-service no dijo si el usuario es staff."""


@dataclass
class MembresiaDocenteConfig:
    academic_service_url: str
    internal_service_token: str
    # Cuánto vale una respuesta guardada.
    ttl_seconds: float = 60.0
    # Cuánto más, pasado el vencimiento, se puede usar una respuesta guardada
    # si el academic-service no contesta. 0 = nunca.
    stale_seconds: float = 120.0
    max_entries: int = 20000
    timeout_seconds: float = 2.0
    # Tras un fallo, cuánto se espera antes de volver a preguntar.
    pausa_tras_fallo_seconds: float = 5.0


@dataclass(frozen=True)
class _Entrada:
    es_staff: bool
    consultado: float  # reloj monotónico


class MembresiaDocente:
    """Responde si un usuario tiene una asignación vigente de staff, con caché."""

    def __init__(
        self,
        config: MembresiaDocenteConfig,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._cache: OrderedDict[tuple[str, str], _Entrada] = OrderedDict()
        self._en_curso: dict[tuple[str, str], asyncio.Future[bool]] = {}
        self._pausa_hasta: float = float("-inf")

    async def es_staff(self, user_id: str, tenant_id: str) -> bool:
        """True si `user_id` tiene una asignación vigente en `usuarios_comision`.

        Nunca lanza: sin respuesta del academic-service devuelve False, o el
        último valor guardado si venció hace poco.
        """
        clave = (tenant_id, user_id)
        ahora = time.monotonic()
        entrada = self._cache.get(clave)
        if entrada is not None and ahora - entrada.consultado < self.config.ttl_seconds:
            return entrada.es_staff

        if ahora < self._pausa_hasta:
            return self._sin_respuesta(clave, entrada, "en pausa tras un fallo")

        consulta = self._en_curso.get(clave)
        if consulta is None:
            consulta = asyncio.ensure_future(self._preguntar(user_id, tenant_id))
            self._en_curso[clave] = consulta
            consulta.add_done_callback(functools.partial(self._termino, clave))
        try:
            # `shield`: si este pedido se cancela (el cliente cortó), la
            # consulta sigue para los demás pedidos que la esperan.
            valor = await asyncio.shield(consulta)
        except MembresiaNoDisponibleError as exc:
            self._pausa_hasta = time.monotonic() + self.config.pausa_tras_fallo_seconds
            return self._sin_respuesta(clave, entrada, str(exc))

        self._guardar(clave, valor)
        return valor

    def olvidar(self, user_id: str, tenant_id: str) -> None:
        """Descarta lo guardado para el usuario: el próximo pedido vuelve a preguntar.

        Lo usa el middleware después de `POST /api/v1/users/me/profile`, que es
        donde el academic-service ata por email las asignaciones de un docente
        recién invitado. Sin esto ese docente seguiría sin rol hasta que venza
        el «no» que se guardó en su primer pedido.
        """
        self._cache.pop((tenant_id, user_id), None)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ── Interno ────────────────────────────────────────────────────────

    def _termino(self, clave: tuple[str, str], consulta: asyncio.Future[bool]) -> None:
        if self._en_curso.get(clave) is consulta:
            del self._en_curso[clave]
        # Leer la excepción evita el aviso de asyncio «exception was never
        # retrieved» si todos los pedidos que esperaban se cancelaron.
        if not consulta.cancelled():
            consulta.exception()

    def _guardar(self, clave: tuple[str, str], es_staff: bool) -> None:
        if self.config.max_entries <= 0:
            return
        self._cache.pop(clave, None)
        self._cache[clave] = _Entrada(es_staff=es_staff, consultado=time.monotonic())
        while len(self._cache) > self.config.max_entries:
            self._cache.popitem(last=False)

    def _sin_respuesta(self, clave: tuple[str, str], entrada: _Entrada | None, motivo: str) -> bool:
        """Qué contestar cuando no se pudo preguntar. Falla cerrado."""
        if entrada is not None:
            vencido_hace = time.monotonic() - entrada.consultado - self.config.ttl_seconds
            if vencido_hace < self.config.stale_seconds:
                logger.warning(
                    "Membresia docente sin respuesta (%s): se usa el valor guardado, "
                    "vencido hace %.0f s (user_id=%s, es_staff=%s)",
                    motivo,
                    max(vencido_hace, 0.0),
                    clave[1],
                    entrada.es_staff,
                )
                return entrada.es_staff
        logger.warning(
            "Membresia docente sin respuesta (%s): el pedido sigue sin rol docente (user_id=%s)",
            motivo,
            clave[1],
        )
        return False

    def _cliente(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.config.timeout_seconds, transport=self._transport
            )
        return self._client

    async def _preguntar(self, user_id: str, tenant_id: str) -> bool:
        """Un pedido al academic-service. Lanza si no hay una respuesta clara."""
        base = self.config.academic_service_url.rstrip("/")
        if not base or not self.config.internal_service_token:
            raise MembresiaNoDisponibleError("falta ACADEMIC_SERVICE_URL o INTERNAL_SERVICE_TOKEN")
        try:
            resp = await self._cliente().get(
                f"{base}{RUTA_STAFF_VIGENTE}",
                params={"user_id": user_id},
                headers={
                    "X-Tenant-Id": tenant_id,
                    **service_token_headers(self.config.internal_service_token),
                },
            )
        except httpx.HTTPError as exc:
            raise MembresiaNoDisponibleError(
                f"fallo el pedido al academic-service: {type(exc).__name__}"
            ) from exc
        if resp.status_code != 200:
            raise MembresiaNoDisponibleError(f"el academic-service respondio {resp.status_code}")
        try:
            valor = resp.json()["es_staff"]
        except (ValueError, KeyError, TypeError) as exc:
            raise MembresiaNoDisponibleError("respuesta del academic-service ilegible") from exc
        if not isinstance(valor, bool):
            raise MembresiaNoDisponibleError("respuesta del academic-service ilegible")
        return valor
