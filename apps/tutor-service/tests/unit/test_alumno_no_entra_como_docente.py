"""El tutor-service no tiene rutas de docente: sobre un episodio decide el DUEÑO.

Con Clerk toda cuenta trae `estudiante,docente`, también la del docente de la
comisión. Ese par de roles no puede abrir ni escribir el episodio de otro: la
cuenta `ajena`, un compañero (`alumno`) y el propio `docente` reciben 403, y el
dueño pasa (control positivo). Corre el `TutorCore` real; los servicios vecinos
(CTR, governance, content, ai-gateway) y Redis son dobles.

AL AGREGAR UNA RUTA: sumala a `DE_UN_EPISODIO` o a `EXENTAS`, o este test falla.
Con `pytest -s` imprime ruta por ruta.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import httpx
import pytest
from platform_test_utils.acceso_docente import rutas_http
from tutor_service.main import app
from tutor_service.routes import episodes as episodes_module
from tutor_service.services.clients import PromptConfig, RetrievalResult
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore

_HASH = "a" * 64
_EPISODIO = "/api/v1/episodes/{episode_id}"

# (ruta, cuerpo) de todo lo que lee o escribe el episodio que dice la URL.
DE_UN_EPISODIO: dict[str, Any] = {
    f"GET {_EPISODIO}": None,
    f"POST {_EPISODIO}/message": {"content": "hola"},
    f"POST {_EPISODIO}/close": {},
    f"POST {_EPISODIO}/abandoned": {"reason": "explicit", "last_activity_seconds_ago": 1},
    f"POST {_EPISODIO}/resume": None,
    f"POST {_EPISODIO}/reflection": {
        "que_aprendiste": "a",
        "dificultad_encontrada": "b",
        "que_haria_distinto": "c",
        "tiempo_completado_ms": 1,
    },
    f"POST {_EPISODIO}/run-tests": {
        "test_count_total": 1,
        "test_count_passed": 1,
        "test_count_failed": 0,
        "tests_publicos": 1,
        "tests_hidden": 0,
        "ejecucion_ms": 1,
    },
    f"POST {_EPISODIO}/events/codigo_ejecutado": {"code": "print(1)", "duration_ms": 1.0},
    f"POST {_EPISODIO}/events/edicion_codigo": {"snapshot": "x = 1", "diff_chars": 5},
    f"POST {_EPISODIO}/events/lectura_enunciado": {"duration_seconds": 30.0},
    f"POST {_EPISODIO}/events/anotacion_creada": {"contenido": "nota"},
    f"POST {_EPISODIO}/events/pestana_perdida": {"trigger": "blur"},
    f"POST {_EPISODIO}/events/pestana_recuperada": {"tiempo_fuera_segundos": 4.0},
    f"POST {_EPISODIO}/events/copia_intentada": {"seleccion_chars": 10},
    f"POST {_EPISODIO}/events/pega_intentada": {
        "contenido_longitud": 1,
        "contenido_preview": "x",
    },
}

EXENTAS: dict[str, str] = {
    "GET /": "publica",
    "GET /health": "publica",
    "GET /health/live": "publica",
    "GET /health/ready": "publica",
    "POST /api/v1/episodes": "abre un episodio propio; la inscripcion la prueba "
    "test_episodio_exige_inscripcion.py",
    "GET /api/v1/episodes/orden-libre": "responde sobre la cuenta que llama",
}


class _Gobierno:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(name=name, version=version, content="prompt", hash=_HASH)


class _Contenido:
    async def retrieve(self, *_a: Any, **_k: Any) -> RetrievalResult:
        return RetrievalResult(chunks=[], chunks_used_hash=_HASH, latency_ms=1.0)


class _IA:
    async def stream(self, *_a: Any, **_k: Any) -> AsyncIterator[dict]:
        yield {"type": "chunk", "content": "respuesta"}


class _Ctr:
    def __init__(self) -> None:
        self.publicados: list[dict[str, Any]] = []
        self.episodios: dict[str, dict] = {}

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.publicados.append(event)
        return str(len(self.publicados))

    async def get_episode(self, episode_id: UUID, tenant_id: UUID, caller_id: UUID) -> dict | None:
        return self.episodios.get(str(episode_id))

    async def find_closed_episode(self, *_a: Any, **_k: Any) -> None:
        return None

    async def find_open_episode(self, *_a: Any, **_k: Any) -> None:
        return None


def test_cada_ruta_del_tutor_esta_clasificada() -> None:
    reales = set(rutas_http(app))
    declaradas = set(DE_UN_EPISODIO) | set(EXENTAS)

    assert reales - declaradas == set(), "rutas sin clasificar"
    assert declaradas - reales == set(), "rutas declaradas que ya no existen"


@pytest.mark.parametrize("ruta", sorted(DE_UN_EPISODIO))
async def test_solo_el_dueno_entra_al_episodio(ruta: str, monkeypatch: pytest.MonkeyPatch) -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    ctr = _Ctr()
    tutor = TutorCore(
        governance=_Gobierno(),
        content=_Contenido(),
        ai_gateway=_IA(),
        ctr=ctr,
        sessions=SessionManager(redis),
    )
    monkeypatch.setattr(episodes_module, "_get_tutor", lambda: tutor)
    monkeypatch.setattr(episodes_module, "_get_redis", lambda: redis)
    monkeypatch.setattr(episodes_module, "_get_ctr_client", lambda: ctr)

    tenant, dueno = uuid4(), uuid4()
    episode_id = await tutor.open_episode(
        tenant_id=tenant,
        comision_id=uuid4(),
        student_pseudonym=dueno,
        problema_id=uuid4(),
        curso_config_hash=_HASH,
        classifier_config_hash=_HASH,
    )
    ahora = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    ctr.episodios[str(episode_id)] = {
        "id": str(episode_id),
        "tenant_id": str(tenant),
        "comision_id": str(uuid4()),
        "student_pseudonym": str(dueno),
        "problema_id": str(uuid4()),
        "estado": "open",
        "opened_at": ahora,
        "closed_at": None,
        "events_count": 1,
        "last_chain_hash": _HASH,
        "integrity_compromised": False,
        "prompt_system_hash": _HASH,
        "classifier_config_hash": _HASH,
        "curso_config_hash": _HASH,
        "events": [
            {
                "event_uuid": str(uuid4()),
                "episode_id": str(episode_id),
                "seq": 0,
                "event_type": "episodio_abierto",
                "ts": ahora,
                "payload": {},
                "prompt_system_hash": _HASH,
                "prompt_system_version": "v1.0.0",
                "classifier_config_hash": _HASH,
            }
        ],
    }
    ctr.publicados.clear()

    metodo, path = ruta.split(" ", 1)
    codigos: dict[str, int] = {}
    escritos_por_ajenos = 0
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as cliente:
        # El dueño va último: cerrar o abandonar cambia el episodio.
        for cuenta, user_id in (
            ("ajena", uuid4()),
            ("alumno", uuid4()),
            ("docente", uuid4()),
            ("dueno", dueno),
        ):
            respuesta = await cliente.request(
                metodo,
                path.replace("{episode_id}", str(episode_id)),
                json=DE_UN_EPISODIO[ruta],
                headers={
                    "X-User-Id": str(user_id),
                    "X-Tenant-Id": str(tenant),
                    "X-User-Email": f"{cuenta}@example.test",
                    "X-User-Roles": "estudiante,docente",
                },
            )
            codigos[cuenta] = respuesta.status_code
            if cuenta != "dueno":
                escritos_por_ajenos += len(ctr.publicados)
    await redis.aclose()

    print(f"DUENO      {ruta}  " + " ".join(f"{c}={v}" for c, v in codigos.items()))
    dueno_recibe = codigos.pop("dueno")
    assert set(codigos.values()) == {403}, codigos
    assert escritos_por_ajenos == 0
    assert dueno_recibe < 500 and dueno_recibe not in (401, 403, 404, 422), dueno_recibe
