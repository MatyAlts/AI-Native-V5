"""`POST /api/v1/avisos-csp`: recibe los avisos de la política de contenido.

Es la única ruta de `/api/` que entra sin sesión (`es_aviso_csp`). No usa
identidad, no llama a servicios internos y no devuelve datos.
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request, Response, status
from starlette.requests import ClientDisconnect

from api_gateway.routes.proxy import leer_cuerpo_con_tope
from api_gateway.services.avisos_csp import RUTA_AVISOS_CSP, ReenvioAvisosCsp, limpiar_aviso

router = APIRouter(tags=["avisos-csp"])

MAX_CUERPO_BYTES = 16 * 1024


@router.post(RUTA_AVISOS_CSP, status_code=status.HTTP_204_NO_CONTENT)
async def recibir_aviso(request: Request) -> Response:
    """204 siempre, salvo 413 si el cuerpo pasa del tope."""
    try:
        cuerpo = json.loads(await leer_cuerpo_con_tope(request, MAX_CUERPO_BYTES))
    except HTTPException:
        raise
    except (ValueError, RecursionError, ClientDisconnect):
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    aviso = limpiar_aviso(cuerpo, request.url.hostname or "")
    if aviso is not None:
        reenvio: ReenvioAvisosCsp = request.app.state.avisos_csp
        await reenvio.reenviar(
            aviso, request.app.state.http_client, request.headers.get("user-agent", "")
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
