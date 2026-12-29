"""classifier-service: clasificación N4 con árbol explicable."""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from classifier_service.auth import avisar_si_el_email_no_se_puede_comprobar
from classifier_service.config import settings
from classifier_service.observability import setup_observability
from classifier_service.routes import (
    classify_ep,
    estudio,
    estudio_trabajo,
    health,
    interrater,
    review,
)
from classifier_service.services import barrido, pendientes, segundo_plano


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_observability(app)
    avisar_si_el_email_no_se_puede_comprobar()
    # HU-051: barrido de pendientes de clasificar. Recibe la lista viva de
    # tenants de `services/pendientes.py` (los del env + los que hacen POST).
    tarea: asyncio.Task[None] | None = None
    if settings.barrido_habilitado:
        for tenant_id in settings.barrido_tenant_ids:
            pendientes.registrar_tenant(tenant_id)
        tarea = asyncio.create_task(
            barrido.bucle(settings.barrido_intervalo_segundos, pendientes.TENANTS_DEL_BARRIDO),
            name="classifier.barrido",
        )
    try:
        yield
    finally:
        if tarea is not None:
            tarea.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tarea
        # Lo que no terminó sigue 'pendiente' en la base y lo toma el barrido.
        await segundo_plano.cancelar_todas()


app = FastAPI(
    title="classifier-service",
    description="Clasificador N4 con árbol de decisión explicable",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(health.config_router)
# IMPORTANTE: `review.router` ANTES que `classify_ep.router`. Starlette matchea
# rutas en orden de registro y `GET /classifications/{episode_id}` (sin tipar
# el path param a nivel de patrón) matchearía "review-queue" como si fuera un
# episode_id y devolvería 422 antes de llegar a `GET /classifications/review-queue`
# — mismo gotcha que el comentario sobre "aggregated" en classify_ep.py, pero
# entre DOS routers en vez de dentro de uno.
app.include_router(review.router)
app.include_router(classify_ep.router)
app.include_router(interrater.router)
# Estudio de codificación ciega (cibse-codificacion-ciega): prefijo propio
# `/api/v1/interrater/estudios`, ya ruteado por el gateway vía `/api/v1/interrater`.
app.include_router(estudio.router)
app.include_router(estudio_trabajo.router)


# Marcador de build: bump para forzar rebuild/recreación del container en EasyPanel
# e invalidar la caché de Docker. Verificación: tras redeployar, `GET /` debe
# devolver este `build_marker` → confirma que el container nuevo tomó el código nuevo.
BUILD_MARKER = "interrater-corpus-con-tutor-2026-06-24"


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "classifier-service",
        "version": "0.1.0",
        "status": "operational",
        "build_marker": BUILD_MARKER,
    }
