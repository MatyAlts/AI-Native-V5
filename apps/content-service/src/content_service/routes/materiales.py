"""Endpoints de gestión de materiales."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from content_service.auth import (
    CONTENT_OVERSIGHT_ROLES,
    MATERIAL_UPLOAD_ROLES,
    User,
    assert_lee_material,
    assert_material_owner,
    assert_staff_de_materia,
    get_db,
    materias_como_staff,
    require_role,
)
from content_service.config import settings
from content_service.embedding import get_embedder, get_reranker
from content_service.embedding.embedder import MockEmbedder
from content_service.extractors import detect_format
from content_service.models import Chunk, Material
from content_service.models.base import utc_now
from content_service.schemas import (
    ChunkOut,
    MaterialChunksOut,
    MaterialListOut,
    MaterialOut,
    RetrievalRequest,
    RetrievalTestRequest,
    RetrievalTestResponse,
)
from content_service.services import IngestionPipeline, RetrievalService
from content_service.services.storage import (
    get_storage,
    make_storage_key,
    storage_key_from_path,
)
from content_service.services.topes import MaterialDemasiadoGrandeError, revisar_zip


def _is_semantic_model(model_name: str | None) -> bool | None:
    """True si el `embedding_model` persistido corresponde a un embedder real.

    None cuando no hay chunks (no se puede afirmar nada). El mock queda
    identificado por su `model_name` de clase (BUG-4 / F3(d))."""
    if model_name is None:
        return None
    return model_name != MockEmbedder.model_name


router = APIRouter(prefix="/api/v1/materiales", tags=["materiales"])

# Tamaño máximo de un archivo subido. Videos grandes llegan en F3 con upload resumable.
MAX_BYTES = 50 * 1024 * 1024


async def _assert_cuota_de_subidas(db: AsyncSession, user: User) -> None:
    """429 si el caller ya subió `max_subidas_por_dia` materiales en 24 horas.

    Se cuenta en la propia tabla `materiales` (también lo borrado: borrar y
    volver a subir no devuelve cupo). Sin contador aparte no hay forma de que
    la cuota "falle abierta". La supervisión no tiene cuota.
    """
    if user.roles & CONTENT_OVERSIGHT_ROLES:
        return
    desde = utc_now() - timedelta(hours=24)
    subidas = (
        await db.execute(
            select(func.count())
            .select_from(Material)
            .where(Material.uploaded_by == user.id, Material.created_at >= desde)
        )
    ).scalar_one()
    if subidas >= settings.max_subidas_por_dia:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Ya subiste {subidas} materiales en las últimas 24 horas; el máximo es "
                f"{settings.max_subidas_por_dia}. Probá de nuevo más tarde."
            ),
        )


@router.post(
    "",
    response_model=MaterialOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_material(
    materia_id: UUID = Form(...),
    file: UploadFile = File(...),
    comision_id: UUID | None = Form(default=None),
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> MaterialOut:
    """Sube un material a una materia y lo ingesta en el RAG.

    La ingesta (extracción + chunking + embedding) es síncrona en F2 y
    puede tardar segundos. En F3 se mueve a job async con progress polling.

    `materia_id` es el scope principal. `comision_id` es opcional (deprecated)
    y se guarda solo para backwards-compat.
    """
    # Antes de leer el archivo: quien no es del equipo docente de la materia no
    # llega a cargar 50 MB en memoria.
    await assert_staff_de_materia(user, materia_id, comision_id)

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="filename faltante",
        )

    # Antes de leer nada: cuántas veces subió hoy.
    await _assert_cuota_de_subidas(db, user)

    # Se lee el tope más un byte y nunca más: con `read()` a secas el archivo
    # entraba entero en memoria antes de saber si pasaba el límite.
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Archivo excede {MAX_BYTES // (1024 * 1024)} MB",
        )

    # Detectar formato antes de persistir
    fmt = detect_format(file.filename, content)
    if fmt == "unknown":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Formato no soportado para '{file.filename}'. Tipos válidos: PDF, Markdown, ZIP de código, texto plano.",
        )
    # Un ZIP chico puede descomprimir a gigas: se mira su índice antes de
    # guardar el archivo o de crear el material.
    if fmt == "code_archive":
        try:
            revisar_zip(content)
        except MaterialDemasiadoGrandeError as exc:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)
            ) from exc

    # Crear registro en DB
    material_id = uuid4()
    # storage_key sigue usando comision_id en el path para no reescribir objetos existentes
    storage_scope_id = comision_id or materia_id
    storage_key = make_storage_key(user.tenant_id, storage_scope_id, material_id, file.filename)

    # Subir a storage
    storage = get_storage()
    storage_path = await storage.put(
        storage_key,
        content,
        content_type=file.content_type or "application/octet-stream",
    )

    # Persistir Material en estado "uploaded"
    material = Material(
        id=material_id,
        tenant_id=user.tenant_id,
        materia_id=materia_id,
        comision_id=comision_id,
        tipo=fmt,
        nombre=file.filename,
        tamano_bytes=len(content),
        storage_path=storage_path,
        estado="uploaded",
        uploaded_by=user.id,
        meta={"content_type": file.content_type},
    )
    db.add(material)
    await db.flush()

    # Ingestar en el mismo request (F2) — flush intermedio en cada cambio de estado
    pipeline = IngestionPipeline(db)
    resultado = await pipeline.ingest(material, content, file.filename)
    if resultado is not None and resultado.demasiado_grande is True:
        # El material ya existe y quedó `failed` con su mensaje. Se confirma
        # antes de responder: el 413 no puede llevarse puesto ese registro, y
        # el archivo ya está en el almacenamiento.
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=resultado.error or "El material es demasiado grande.",
        )

    refreshed = await db.get(Material, material_id)
    return MaterialOut.model_validate(refreshed or material)


@router.get("", response_model=MaterialListOut)
async def list_materiales(
    materia_id: UUID | None = Query(default=None),
    comision_id: UUID | None = Query(default=None),
    limit: int = Query(50, ge=1, le=200),
    cursor: UUID | None = None,
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> MaterialListOut:
    """Lista materiales. Filtra por `materia_id` (preferido) o `comision_id` (deprecated).

    Cada cuenta ve lo que subió y el material de las materias donde es docente;
    la supervisión ve todo. El filtro pedido se SUMA a ese alcance: pedir una
    materia ajena devuelve una lista vacía.
    """
    stmt = select(Material).where(Material.deleted_at.is_(None))
    if not user.roles & CONTENT_OVERSIGHT_ROLES:
        alcance = [Material.uploaded_by == user.id]
        materias = await materias_como_staff(user)
        if materias:
            alcance.append(Material.materia_id.in_(sorted(materias, key=str)))
        stmt = stmt.where(or_(*alcance))
    if materia_id:
        stmt = stmt.where(Material.materia_id == materia_id)
    elif comision_id:
        stmt = stmt.where(Material.comision_id == comision_id)
    if cursor:
        stmt = stmt.where(Material.id > cursor)
    stmt = stmt.order_by(Material.id).limit(limit)

    result = await db.execute(stmt)
    items = list(result.scalars().all())

    return MaterialListOut(
        data=[MaterialOut.model_validate(m) for m in items],
        meta={
            "cursor_next": str(items[-1].id) if len(items) == limit else None,
        },
    )


@router.post("/probar-retrieval", response_model=RetrievalTestResponse)
async def probar_retrieval(
    request: RetrievalTestRequest,
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> RetrievalTestResponse:
    """Corre el retrieval RAG REAL (embed query + búsqueda vectorial + rerank)
    para que el docente verifique su corpus. Read-only: no muta nada.

    Devuelve los top-k chunks con su `score_vector` y `score_rerank`, más el
    modo del pipeline (`embedder_model` / `is_semantic_embedding` /
    `reranker_model`) — si `is_semantic_embedding=False` los scores son sobre
    vectores mock (hash) y NO reflejan relevancia real (BUG-4 / F3(d)).

    Sólo para el equipo docente de esa materia (o la supervisión), fail-closed:
    nadie corre retrieval sobre el corpus de una materia ajena."""
    await assert_staff_de_materia(user, request.materia_id)
    svc = RetrievalService(db)
    result = await svc.retrieve(
        RetrievalRequest(
            query=request.query,
            materia_id=request.materia_id,
            top_k=request.top_k,
            score_threshold=request.score_threshold,
        )
    )
    embedder = get_embedder()
    reranker = get_reranker()
    return RetrievalTestResponse(
        chunks=result.chunks,
        chunks_used_hash=result.chunks_used_hash,
        latency_ms=result.latency_ms,
        rerank_applied=reranker.model_name != "identity",
        embedder_model=embedder.model_name,
        is_semantic_embedding=embedder.is_semantic,
        reranker_model=reranker.model_name,
    )


@router.get("/{material_id}", response_model=MaterialOut)
async def get_material(
    material_id: UUID,
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> MaterialOut:
    result = await db.execute(
        select(Material).where(
            Material.id == material_id,
            Material.deleted_at.is_(None),
        )
    )
    material = result.scalar_one_or_none()
    if not material:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Material {material_id} no encontrado",
        )
    await assert_lee_material(user, material)
    return MaterialOut.model_validate(material)


@router.get("/{material_id}/chunks", response_model=MaterialChunksOut)
async def list_material_chunks(
    material_id: UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> MaterialChunksOut:
    """Lista los chunks generados de un material (texto, orden, metadata).

    Read-only. Paginado por `position` (offset/limit). Expone el modo de
    embedding con el que se indexó para que el docente distinga un índice real
    de uno mock (F3 — observabilidad del RAG)."""
    material = await db.get(Material, material_id)
    if material is None or material.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Material {material_id} no encontrado",
        )
    # Fail-closed: el `contenido` de los chunks lo lee el dueño o el equipo
    # docente de la materia.
    await assert_lee_material(user, material)

    result = await db.execute(
        select(Chunk)
        .where(Chunk.material_id == material_id)
        .order_by(Chunk.position)
        .offset(offset)
        .limit(limit)
    )
    chunks = list(result.scalars().all())

    data = [
        ChunkOut(
            id=c.id,
            material_id=c.material_id,
            comision_id=c.comision_id,
            materia_id=c.materia_id,
            contenido=c.contenido,
            chunk_type=c.chunk_type,
            position=c.position,
            meta=c.meta or {},
            embedding_model=c.embedding_model,
            has_embedding=c.embedding is not None,
        )
        for c in chunks
    ]
    embedding_model = chunks[0].embedding_model if chunks else None
    return MaterialChunksOut(
        material_id=material.id,
        estado=material.estado,
        chunks_count=material.chunks_count,
        embedding_model=embedding_model,
        is_semantic_embedding=_is_semantic_model(embedding_model),
        data=data,
        meta={
            "offset": offset,
            "limit": limit,
            "returned": len(data),
            "next_offset": offset + len(data) if len(data) == limit else None,
        },
    )


@router.post("/{material_id}/reingest", response_model=MaterialOut)
async def reingest_material(
    material_id: UUID,
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> MaterialOut:
    """Re-procesa un material desde su archivo original en storage.

    Útil cuando un material quedó en `failed` o sin chunks (ej. embedder caído),
    o para re-indexar tras activar el embedder real. Re-descarga el original,
    borra los chunks viejos y re-corre extracción + chunking + embedding. La
    ingesta ya es idempotente por `material_id` (borra chunks previos)."""
    material = await db.get(Material, material_id)
    if material is None or material.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Material {material_id} no encontrado",
        )
    # FIX C (prioritario): reingest es DESTRUCTIVO (borra y re-crea chunks).
    # Fail-closed por propiedad para que un docente no reprocese material ajeno.
    assert_material_owner(user, material)

    storage = get_storage()
    key = storage_key_from_path(material.storage_path)
    try:
        content = await storage.get(key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El archivo original ya no está disponible en storage; no se puede reprocesar.",
        ) from exc

    pipeline = IngestionPipeline(db)
    await pipeline.ingest(material, content, material.nombre)

    refreshed = await db.get(Material, material_id)
    return MaterialOut.model_validate(refreshed or material)


@router.delete("/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_material(
    material_id: UUID,
    user: User = Depends(require_role(*MATERIAL_UPLOAD_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Soft-delete: marca el material como borrado y sus chunks dejan de ser retornados.

    El contenido físico en storage se conserva (F5 decidirá política de GC).

    Solo lo borra quien lo subió, o supervisión: el rol no alcanza, porque con
    Clerk toda cuenta trae `docente`. Un material ya borrado responde 404.
    """
    result = await db.execute(select(Material).where(Material.id == material_id))
    material = result.scalar_one_or_none()
    if material is None or material.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Material {material_id} no encontrado",
        )
    assert_material_owner(user, material)
    material.deleted_at = utc_now()
    await db.flush()
