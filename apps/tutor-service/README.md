# tutor-service

Tutor socrático del plano pedagógico: abre y cierra episodios, arma el contexto
pedagógico, llama al LLM vía `ai-gateway` con streaming SSE y emite los eventos
del CTR. No tiene base propia: estado de sesión en Redis, histórico en el CTR.

- **Puerto**: 8006
- **Prefijo público** (vía api-gateway): `/api/v1/episodes`
- **Depende de**: Redis, governance-service, academic-service, evaluation-service,
  content-service, ai-gateway, ctr-service

## Correrlo

Desde la raíz del monorepo (el `.env` se busca relativo al directorio actual):

```bash
ENVIRONMENT=development uv run uvicorn tutor_service.main:app --port 8006 --reload
curl http://127.0.0.1:8006/health/live
```

## Tests

```bash
uv run pytest apps/tutor-service -q
```

## Estructura

```
src/tutor_service/
├── main.py         # app + lifespan (workers de abandono y distracción)
├── config.py       # settings y variables de entorno
├── auth/           # headers X-* del api-gateway
├── routes/         # episodes.py, health.py
└── services/       # tutor_core, session, clients, guardrails, contexto_*, workers
```

Documentación completa: [docs/servicios/tutor-service.md](../../docs/servicios/tutor-service.md).
