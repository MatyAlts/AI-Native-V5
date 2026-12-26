"""La ingesta de material tiene topes: de lectura, de ZIP, de chunks y de subidas por día.

Sin ellos, un solo archivo decide cuánta memoria usa el servicio y cuántas
llamadas de embeddings se le cobran a la clave institucional (una por chunk).
"""

from __future__ import annotations

import io
import zipfile
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from content_service.auth.dependencies import User
from content_service.config import settings
from content_service.extractors.code import CodeArchiveExtractor
from content_service.routes import materiales
from content_service.services import ingestion
from content_service.services.ingestion import IngestionPipeline
from content_service.services.topes import MaterialDemasiadoGrandeError, revisar_zip
from fastapi import HTTPException

TENANT = uuid4()
MATERIA = uuid4()
CUENTA = uuid4()
MB = 1024 * 1024


def _docente(roles: frozenset[str] = frozenset({"estudiante", "docente"})) -> User:
    return User(id=CUENTA, tenant_id=TENANT, email="d@utn.edu.ar", roles=roles, realm="utn")


def _zip(archivos: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre, contenido in archivos.items():
            zf.writestr(nombre, contenido)
    return buf.getvalue()


def _archivo(contenido: bytes, nombre: str = "apunte.md") -> Any:
    """Un `UploadFile` de mentira que respeta el tamaño que se le pide leer."""
    archivo = MagicMock()
    archivo.filename = nombre
    archivo.content_type = "application/octet-stream"

    async def _read(size: int = -1) -> bytes:
        return contenido if size < 0 else contenido[:size]

    archivo.read = AsyncMock(side_effect=_read)
    return archivo


class _Base:
    """Sesión de mentira: responde el conteo de subidas del día."""

    def __init__(self, subidas_hoy: int = 0) -> None:
        self.subidas_hoy = subidas_hoy
        self.add = MagicMock()
        self.flush = AsyncMock()
        self.commit = AsyncMock()
        self.get = AsyncMock(return_value=None)
        self.consultas: list[str] = []

    async def execute(self, stmt: Any) -> Any:
        self.consultas.append(str(stmt))
        resultado = MagicMock()
        resultado.scalar_one.return_value = self.subidas_hoy
        return resultado


@pytest.fixture
def subida(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Deja la subida lista hasta el almacenamiento, que queda espiado."""
    monkeypatch.setattr(materiales, "assert_staff_de_materia", AsyncMock())
    almacen = MagicMock()
    almacen.put = AsyncMock(return_value="s3://materials/x")
    monkeypatch.setattr(materiales, "get_storage", lambda: almacen)
    # La respuesta no es lo que estos tests miran: se devuelve el material tal cual.
    monkeypatch.setattr(materiales.MaterialOut, "model_validate", classmethod(lambda cls, m: m))
    return {"almacen": almacen}


async def _subir(archivo: Any, db: _Base, user: User | None = None) -> Any:
    return await materiales.upload_material(
        materia_id=MATERIA, file=archivo, comision_id=None, user=user or _docente(), db=db
    )


# ── Lectura con tope ───────────────────────────────────────────────────


async def test_un_archivo_de_mas_de_50_mb_corta_sin_leerse_entero(subida: dict[str, Any]) -> None:
    archivo = _archivo(b"x" * (materiales.MAX_BYTES + 5 * MB))

    with pytest.raises(HTTPException) as exc:
        await _subir(archivo, _Base())

    assert exc.value.status_code == 413
    # Se pidió el tope más un byte: nunca una lectura sin límite.
    archivo.read.assert_awaited_once_with(materiales.MAX_BYTES + 1)
    subida["almacen"].put.assert_not_awaited()


# ── ZIP ────────────────────────────────────────────────────────────────


def test_un_zip_de_alta_compresion_se_rechaza_por_su_tamano_descomprimido() -> None:
    bomba = _zip({"grande.py": b"\0" * (30 * MB)})
    assert len(bomba) < MB, "el ZIP comprimido es chico: por eso hay que mirar adentro"

    with pytest.raises(MaterialDemasiadoGrandeError):
        revisar_zip(bomba)


def test_un_zip_con_demasiados_archivos_se_rechaza() -> None:
    muchos = _zip({f"f{i}.py": b"x = 1\n" for i in range(settings.zip_max_archivos + 1)})

    with pytest.raises(MaterialDemasiadoGrandeError):
        revisar_zip(muchos)


def test_un_archivo_del_zip_demasiado_grande_se_rechaza() -> None:
    grande = _zip({"a.py": b"x" * (settings.zip_max_bytes_por_archivo + 1)})

    with pytest.raises(MaterialDemasiadoGrandeError):
        revisar_zip(grande)


def test_lo_que_no_es_codigo_no_cuenta_para_los_topes() -> None:
    """El extractor ignora esas entradas: no se leen ni se descomprimen."""
    con_relleno = _zip({"a.py": b"x = 1\n", "datos.bin": b"\0" * (30 * MB)})

    revisar_zip(con_relleno)


def test_un_zip_normal_pasa() -> None:
    revisar_zip(_zip({f"clase{i}.py": b"def f():\n    return 1\n" for i in range(20)}))


async def test_subir_un_zip_de_alta_compresion_da_413_antes_de_guardar(
    subida: dict[str, Any],
) -> None:
    archivo = _archivo(_zip({"grande.py": b"\0" * (30 * MB)}), nombre="codigo.zip")
    db = _Base()

    with pytest.raises(HTTPException) as exc:
        await _subir(archivo, db)

    assert exc.value.status_code == 413
    subida["almacen"].put.assert_not_awaited()
    db.add.assert_not_called()


async def test_el_extractor_lee_cada_entrada_con_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aunque el control previo no corra, o el ZIP declare otro tamaño."""
    monkeypatch.setattr(settings, "zip_max_bytes_por_archivo", 10)

    with pytest.raises(MaterialDemasiadoGrandeError):
        await CodeArchiveExtractor().extract(_zip({"a.py": b"x = 1\n" * 100}), "codigo.zip")


# ── Chunks por material ────────────────────────────────────────────────


def _material() -> Any:
    material = MagicMock()
    material.id = uuid4()
    material.meta = {}
    return material


async def test_un_material_con_demasiados_chunks_no_pide_ningun_embedding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "max_chunks_por_material", 2)
    embedder = MagicMock()
    embedder.is_semantic = True
    embedder.embed_documents = AsyncMock()
    monkeypatch.setattr(ingestion, "get_embedder", lambda: embedder)
    contenido = "\n\n".join(f"# Tema {i}\n\n" + ("palabra " * 600) for i in range(6)).encode()
    material = _material()
    sesion = MagicMock()
    sesion.flush = AsyncMock()

    resultado = await IngestionPipeline(sesion).ingest(material, contenido, "apunte.md")

    embedder.embed_documents.assert_not_awaited()
    assert resultado.estado == "failed"
    assert resultado.demasiado_grande is True
    assert material.estado == "failed"
    assert "2" in material.error_message


async def test_subir_un_material_con_demasiados_chunks_da_413_y_lo_deja_marcado(
    subida: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _ingest(self: Any, material: Any, content: bytes, filename: str) -> Any:
        material.estado = "failed"
        material.error_message = "El material produce 5000 fragmentos; el máximo es 2000."
        return ingestion.IngestionResult(
            material_id=material.id,
            estado="failed",
            chunks_created=0,
            error=material.error_message,
            demasiado_grande=True,
        )

    monkeypatch.setattr(materiales.IngestionPipeline, "ingest", _ingest)
    db = _Base()

    with pytest.raises(HTTPException) as exc:
        await _subir(_archivo(b"# apunte\n\ntexto"), db)

    assert exc.value.status_code == 413
    assert "2000" in exc.value.detail
    # El material queda guardado como fallido: el 413 no se lo lleva puesto.
    db.commit.assert_awaited_once()


# ── Cuota de subidas ───────────────────────────────────────────────────


async def test_pasada_la_cuota_del_dia_la_subida_da_429_sin_leer_el_archivo(
    subida: dict[str, Any],
) -> None:
    archivo = _archivo(b"# apunte")
    db = _Base(subidas_hoy=settings.max_subidas_por_dia)

    with pytest.raises(HTTPException) as exc:
        await _subir(archivo, db)

    assert exc.value.status_code == 429
    archivo.read.assert_not_awaited()
    subida["almacen"].put.assert_not_awaited()


async def test_la_cuota_cuenta_las_subidas_del_que_llama_en_el_ultimo_dia(
    subida: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(materiales.IngestionPipeline, "ingest", AsyncMock())
    db = _Base(subidas_hoy=settings.max_subidas_por_dia - 1)

    await _subir(_archivo(b"# apunte\n\ntexto"), db)

    (consulta,) = [c for c in db.consultas if "count" in c.lower()]
    assert "uploaded_by" in consulta
    assert "created_at" in consulta
    # Cuenta también lo borrado: borrar y volver a subir no devuelve cupo.
    assert "deleted_at" not in consulta


async def test_la_supervision_no_tiene_cuota(
    subida: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(materiales.IngestionPipeline, "ingest", AsyncMock())
    db = _Base(subidas_hoy=10_000)

    await _subir(_archivo(b"# apunte\n\ntexto"), db, _docente(frozenset({"docente_admin"})))

    assert not [c for c in db.consultas if "count" in c.lower()]
