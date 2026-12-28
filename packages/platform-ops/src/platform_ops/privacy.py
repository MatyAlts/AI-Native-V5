"""Privacy controls — export de datos y right to be forgotten.

Dos funciones principales según GDPR / Ley 25.326 (Argentina):

  1. `export_student_data(student_pseudonym)` — recolecta TODOS los datos
     asociados a un estudiante específico y devuelve un JSON firmado.
     Incluye: eventos CTR, clasificaciones N4, episodios, materiales
     subidos por el estudiante (si aplica).

  2. `anonymize_student(student_pseudonym)` — deja los datos en forma
     agregada pero DESVINCULADOS del estudiante. Reemplaza el
     `student_pseudonym` por un nuevo UUID aleatorio (rotación de
     pseudónimo). Los eventos CTR quedan en la cadena (no se pueden
     borrar sin romper la integridad criptográfica) pero ya no son
     identificables con el estudiante original.

El "right to be forgotten" estricto (DELETE completo) NO es compatible
con la append-only del CTR. En su lugar ofrecemos disociación, que es
lo que permite la regulación cuando hay interés legítimo en preservar
el registro auditable de una interacción (art. 17.3.e GDPR).

El procedimiento que se ejecuta ante un pedido real es `olvidar_alumno`
(mas abajo), que trabaja con UNA fuente por base: las tablas con datos del
alumno estan repartidas en `academic_main` y `ctr_store`, y entre bases no
hay joins ni transaccion comun. `INVENTARIO_OLVIDO` dice que se hace con
cada tabla y `PASOS_OLVIDO` con que sentencia. `anonymize_student` queda
como la primitiva de una sola fuente que usan los tests y el adaptador de
la correccion asistida.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)


@dataclass
class ExportedData:
    """Paquete exportable de datos de un estudiante."""

    export_id: UUID
    student_pseudonym: UUID
    exported_at: datetime
    episodes: list[dict[str, Any]] = field(default_factory=list)
    classifications: list[dict[str, Any]] = field(default_factory=list)
    materials_uploaded: list[dict[str, Any]] = field(default_factory=list)
    signature_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "export_id": str(self.export_id),
            "student_pseudonym": str(self.student_pseudonym),
            "exported_at": self.exported_at.isoformat().replace("+00:00", "Z"),
            "episodes": self.episodes,
            "classifications": self.classifications,
            "materials_uploaded": self.materials_uploaded,
            "signature_hash": self.signature_hash,
        }

    def compute_signature(self) -> str:
        """Hash SHA-256 del contenido (sin el signature) para verificar integridad."""
        body = {k: v for k, v in self.to_dict().items() if k != "signature_hash"}
        canonical = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class AnonymizationReport:
    original_pseudonym: UUID
    new_pseudonym: UUID
    episodes_updated: int
    classifications_preserved: int
    events_untouched: int  # cadena CTR inmutable
    # Lo que agrega la correccion asistida (Epic 5 de `correccion-activeia`):
    # el codigo que el alumno entrego, y lo que se mando a un servicio externo.
    # Cuentan aparte de los episodios porque la garantia es distinta: el CTR se
    # disocia rotando el pseudonimo, esto se BORRA.
    artefactos_borrados: int = 0
    correcciones_rotadas: int = 0
    pdfs_borrados: int = 0
    # PDF que no se pudieron borrar del storage. Un olvido incompleto que se
    # reporta como completo es peor que uno que falla: el dato sigue ahi y
    # nadie lo sabe.
    pdfs_con_error: list[str] = field(default_factory=list)
    # Si se pidio el borrado del lado de Active-IA, y si contesto. `None` =
    # no se intento (la integracion no expone el endpoint todavia).
    borrado_externo_ok: bool | None = None
    # Los identificadores que Active-IA le dio a las entregas de este alumno.
    # Van en el informe porque mientras el borrado por API no exista, ESTO es
    # lo unico con lo que alguien puede encontrar y borrar esa copia desde su
    # panel — sin esto, "hay que borrarlo a mano" no es accionable.
    ids_externos_a_borrar: list[str] = field(default_factory=list)
    performed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# ── Interfaces mínimas para testeo sin DB ──────────────────────────────


class _DataSource:
    """Contract mínimo. En prod lo implementa un adaptador que toca SQLA."""

    async def list_episodes_by_student(self, pseudonym: UUID) -> list[dict]:
        raise NotImplementedError

    async def list_events_by_episodes(self, episode_ids: list[UUID]) -> list[dict]:
        raise NotImplementedError

    async def list_classifications_by_episodes(self, episode_ids: list[UUID]) -> list[dict]:
        raise NotImplementedError

    async def list_materials_by_uploader(self, user_id: UUID) -> list[dict]:
        raise NotImplementedError

    async def update_episodes_pseudonym(self, original: UUID, new: UUID) -> int:
        """Actualiza el pseudónimo en los episodios y devuelve cuántos cambió."""
        raise NotImplementedError

    # ── Correccion asistida ────────────────────────────────────────────
    #
    # Estos tres son OPCIONALES: un `data_source` que no los implemente
    # (los tests viejos, o un servicio que no tenga correcciones) deja el
    # informe en cero en vez de romper. Pero si los implementa a medias, el
    # informe lo dice — un olvido parcial reportado como completo es peor
    # que uno que falla.

    async def list_correcciones_by_student(self, pseudonym: UUID) -> list[dict]:
        """Las correcciones del alumno, con su `pdf_storage_key`."""
        raise NotImplementedError

    async def delete_artefactos_by_student(self, pseudonym: UUID) -> int:
        """Borra el codigo entregado. Devuelve cuantas filas borro.

        Se BORRA y no se rota: el artefacto ES el dato personal (el codigo que
        escribio esa persona), no una referencia a el. Rotar el pseudonimo lo
        dejaria igual de legible.
        """
        raise NotImplementedError

    async def update_correcciones_pseudonym(self, original: UUID, new: UUID) -> int:
        """Rota el pseudonimo en las correcciones."""
        raise NotImplementedError

    async def delete_pdf(self, storage_key: str) -> bool:
        """Borra un PDF del storage. `True` si quedo borrado."""
        raise NotImplementedError

    async def borrar_en_activeia(self, pseudonym: UUID) -> bool:
        """Pide el borrado del alumno del lado de Active-IA.

        Depende del pedido 3.6 de el pedido de cambios a Active-IA. Mientras el
        endpoint no exista, el adaptador puede no implementarlo y el informe
        queda con `borrado_externo_ok=None` — que significa "no se intento",
        no "salio bien".
        """
        raise NotImplementedError


# ── Export ────────────────────────────────────────────────────────────


async def export_student_data(
    student_pseudonym: UUID,
    data_source: _DataSource,
    include_materials: bool = False,
    uploader_id: UUID | None = None,
) -> ExportedData:
    """Exporta todos los datos asociados al student_pseudonym."""
    export = ExportedData(
        export_id=uuid4(),
        student_pseudonym=student_pseudonym,
        exported_at=datetime.now(UTC),
    )

    # 1. Episodios del estudiante
    episodes = await data_source.list_episodes_by_student(student_pseudonym)
    export.episodes = episodes

    if episodes:
        episode_ids = [UUID(e["id"]) if isinstance(e["id"], str) else e["id"] for e in episodes]

        # 2. Clasificaciones de esos episodios
        classifications = await data_source.list_classifications_by_episodes(episode_ids)
        export.classifications = classifications

        # 3. Eventos CTR (los embeddemos dentro del episodio correspondiente)
        events = await data_source.list_events_by_episodes(episode_ids)
        events_by_episode: dict[str, list[dict]] = {}
        for ev in events:
            ep_id = str(ev["episode_id"])
            events_by_episode.setdefault(ep_id, []).append(ev)
        for ep in export.episodes:
            ep["events"] = events_by_episode.get(str(ep["id"]), [])

    # 4. Materiales (solo si el estudiante es uploader — caso raro)
    if include_materials and uploader_id:
        export.materials_uploaded = await data_source.list_materials_by_uploader(uploader_id)

    # 5. Firma
    export.signature_hash = export.compute_signature()
    return export


# ── Anonimización ─────────────────────────────────────────────────────


async def anonymize_student(
    student_pseudonym: UUID,
    data_source: _DataSource,
    new_pseudonym: UUID | None = None,
) -> AnonymizationReport:
    """Rota el pseudónimo del estudiante para disociar datos preservados.

    `new_pseudonym` permite RETOMAR un olvido que quedo a medias: el mismo
    pseudonimo nuevo tiene que usarse en todas las bases. Sin el, se genera
    uno al azar.

    Propiedad clave: los eventos CTR ya persistidos NO se tocan. Su hash
    canónico incluye el student_pseudonym del payload, por lo que
    cambiar ese campo rompería la cadena criptográfica. En su lugar
    rotamos el pseudónimo SOLO en los objetos derivados que permiten
    UPDATE (`episodes.student_pseudonym`).

    El CTR queda sin modificar pero los eventos dejan de ser vinculables
    externamente al estudiante: sin la fila del episodio (que ahora tiene
    un nuevo pseudónimo), no hay forma de ir del estudiante original a
    los eventos.

    Alternativa más estricta (futuro): tombstone rows que marcan el
    episodio como 'olvidado' + redacción de payloads sensibles en DB (no
    en el hash, que queda inmutable como evidencia de que *algo* ocurrió).
    """
    if new_pseudonym is None:
        new_pseudonym = uuid4()

    # 1. Contar episodios asociados
    episodes = await data_source.list_episodes_by_student(student_pseudonym)
    episode_ids = [UUID(e["id"]) if isinstance(e["id"], str) else e["id"] for e in episodes]

    # 2. Actualizar el pseudónimo en esos episodios
    updated = await data_source.update_episodes_pseudonym(
        original=student_pseudonym, new=new_pseudonym
    )

    # 3. Las clasificaciones ya apuntan por episode_id; no necesitan cambio.
    classifications = await data_source.list_classifications_by_episodes(episode_ids)

    # 4. Los eventos CTR quedan sin tocar
    events = await data_source.list_events_by_episodes(episode_ids)

    # 5. La correccion asistida. Va DESPUES de lo anterior y en su propio
    #    bloque: si el `data_source` no la implementa, el resto del olvido ya
    #    ocurrio y el informe lo dice con ceros, en vez de perderse entero.
    extra = await olvidar_correccion_asistida(student_pseudonym, new_pseudonym, data_source)

    return AnonymizationReport(
        original_pseudonym=student_pseudonym,
        new_pseudonym=new_pseudonym,
        episodes_updated=updated,
        classifications_preserved=len(classifications),
        events_untouched=len(events),
        performed_at=datetime.now(UTC),
        **extra,
    )


async def _borrar_pdfs(correcciones: list[dict], data_source: _DataSource) -> tuple[int, list[str]]:
    """Borra los PDF y devuelve `(cuantos, cuales fallaron)`.

    Un PDF que no se puede borrar se REPORTA, no se traga: un olvido
    incompleto informado como completo es peor que uno que falla, porque el
    dato sigue ahi y nadie lo sabe.
    """
    borrados = 0
    con_error: list[str] = []
    for c in correcciones:
        key = c.get("pdf_storage_key")
        if not key:
            continue
        try:
            ok = await data_source.delete_pdf(str(key))
        except NotImplementedError:
            ok = False
        except Exception:
            ok = False
        if ok:
            borrados += 1
        else:
            con_error.append(str(key))
    return borrados, con_error


async def olvidar_correccion_asistida(
    original: UUID, nuevo: UUID, data_source: _DataSource
) -> dict:
    """Borra el artefacto y los PDF, y rota el pseudonimo en las correcciones.

    **El artefacto y el PDF se BORRAN; el pseudonimo se rota.** No es
    inconsistencia: el artefacto es el codigo que escribio esa persona y el
    PDF lleva su nombre y la devolucion sobre su trabajo — son el dato
    personal, no una referencia a el, y rotar un identificador los dejaria
    igual de legibles. La fila de la correccion, en cambio, se conserva
    disociada: que hubo una correccion es parte de la trazabilidad del
    piloto, quien fue no.

    Un PDF que no se puede borrar se REPORTA, no se traga. Un olvido
    incompleto que se informa como completo es peor que uno que falla.
    """
    out: dict = {
        "artefactos_borrados": 0,
        "correcciones_rotadas": 0,
        "pdfs_borrados": 0,
        "pdfs_con_error": [],
        "borrado_externo_ok": None,
        "ids_externos_a_borrar": [],
    }

    # `hasattr` y NO `except AttributeError`. La diferencia importa: el
    # `except` no distingue "este objeto no tiene el metodo" de "el metodo
    # existe y adentro reventO". Con el catch, un typo en un atributo del
    # modelo, un cambio de nombre de columna o un `None` inesperado producian
    # un informe de olvido EXITOSO con ceros — identico al de un servicio que
    # legitimamente no tiene correcciones — y el codigo seguia en la base.
    #
    # Con `hasattr`, un adaptador viejo se saltea (que es lo correcto) y un
    # adaptador roto EXPLOTA, que es lo unico honesto: mejor un olvido que
    # falla ruidosamente que uno que miente.
    if not hasattr(data_source, "list_correcciones_by_student"):
        return out

    try:
        correcciones = await data_source.list_correcciones_by_student(original)
    except NotImplementedError:
        return out

    out["ids_externos_a_borrar"] = [
        str(c["external_entrega_id"]) for c in correcciones if c.get("external_entrega_id")
    ]

    for c in correcciones:
        key = c.get("pdf_storage_key")
        if not key:
            continue
        try:
            ok = await data_source.delete_pdf(str(key))
        except NotImplementedError:
            ok = False
        except Exception:
            # Se atrapa para poder LISTARLO, no para ignorarlo: el PDF entra
            # en `pdfs_con_error` y el informe deja de ser un exito limpio.
            ok = False
        if ok:
            out["pdfs_borrados"] += 1
        else:
            out["pdfs_con_error"].append(str(key))

    if hasattr(data_source, "delete_artefactos_by_student"):
        with contextlib.suppress(NotImplementedError):
            out["artefactos_borrados"] = await data_source.delete_artefactos_by_student(original)

    if hasattr(data_source, "update_correcciones_pseudonym"):
        with contextlib.suppress(NotImplementedError):
            out["correcciones_rotadas"] = await data_source.update_correcciones_pseudonym(
                original, nuevo
            )

    # El borrado del otro lado depende de un endpoint que Active-IA todavia no
    # expone. `None` significa "no se intento" y NO "salio bien": el informe
    # tiene que poder distinguirlos, porque de eso depende si el olvido esta
    # completo o si queda una copia afuera.
    if hasattr(data_source, "borrar_en_activeia"):
        try:
            out["borrado_externo_ok"] = await data_source.borrar_en_activeia(original)
        except NotImplementedError:
            # "No se intento porque el endpoint no existe". Distinto de
            # `False`, que seria "se pidio y dijo que no".
            out["borrado_externo_ok"] = None

    return out


# ── Olvido por base (ANV5-PRIV-001) ───────────────────────────────────
#
# Los datos de un alumno viven en bases distintas: `academic_main` (perfil,
# inscripciones, entregas, instrumentos, pedidos) y `ctr_store` (episodios y
# eventos). No hay joins ni transaccion entre bases, asi que el olvido es una
# secuencia de pasos, cada uno contra la base donde vive su tabla y con su
# propia transaccion. Lo que une los pasos es el pseudonimo NUEVO: tiene que
# ser el mismo en todas las bases, tambien cuando se retoma una corrida que
# quedo a medias.

BASE_ACADEMIC = "academic_main"
BASE_CTR = "ctr_store"
BASE_CLASSIFIER = "classifier_db"
BASE_CONTENT = "content_db"

# Orden de ejecucion. Primero la base con el dato que identifica (nombre y
# email), despues el CTR; las dos ultimas solo se leen.
ORDEN_BASES: tuple[str, ...] = (BASE_ACADEMIC, BASE_CTR, BASE_CLASSIFIER, BASE_CONTENT)
# Sin estas dos no hay olvido. En las otras el procedimiento no escribe nada.
BASES_OBLIGATORIAS: frozenset[str] = frozenset({BASE_ACADEMIC, BASE_CTR})

ROTAR = "rotar"  # se reemplaza el pseudonimo: la fila queda, disociada
BORRAR = "borrar"  # se borra la fila: ES el dato personal
VACIAR = "vaciar"  # la fila queda, se vacian las columnas con contenido del alumno
INMUTABLE = "inmutable"  # no se puede tocar por diseno; se informa
FUERA_DE_ALCANCE = "fuera_de_alcance"  # no es dato del alumno; se dice por que

TRATAMIENTOS_QUE_ESCRIBEN: frozenset[str] = frozenset({ROTAR, BORRAR, VACIAR})


@dataclass(frozen=True)
class TablaOlvido:
    """Que hace el olvido con una tabla, y por que."""

    base: str
    tabla: str
    tratamiento: str
    detalle: str


_STAFF = "identifica a quien actua como docente o administrador, no al alumno"

INVENTARIO_OLVIDO: tuple[TablaOlvido, ...] = (
    # ── academic_main ────────────────────────────────────────────────
    TablaOlvido(BASE_ACADEMIC, "student_profiles", BORRAR, "nombre real y email del alumno"),
    TablaOlvido(
        BASE_ACADEMIC,
        "inscripciones",
        ROTAR,
        "se rota el pseudonimo y la inscripcion queda dada de baja (deleted_at)",
    ),
    TablaOlvido(BASE_ACADEMIC, "declaraciones_unidad", ROTAR, "los textos son del docente"),
    TablaOlvido(
        BASE_ACADEMIC, "respuestas_cuestionario_ia", ROTAR, "respuestas del instrumento, disociadas"
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "respuestas_pretest_autoeficacia",
        ROTAR,
        "respuestas del instrumento, disociadas",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "respuestas_test_transferencia",
        ROTAR,
        "respuestas del instrumento, disociadas",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "pedidos_ayuda",
        VACIAR,
        "se rota el pseudonimo y se vacian mensaje y contexto (texto libre del alumno)",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "entregas",
        ROTAR,
        "se rota el pseudonimo y se borra artefacto_sha256 (OlvidoCorreccionAdapter)",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "entrega_artefactos",
        BORRAR,
        "el codigo que escribio el alumno (OlvidoCorreccionAdapter)",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "correcciones_ia",
        VACIAR,
        "tests_snapshot, desglose, artefacto_sha256 y el PDF (OlvidoCorreccionAdapter)",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "calificaciones",
        VACIAR,
        "feedback_general y detalle_criterios (texto del docente sobre el alumno); "
        "la nota queda, disociada",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "audit_log",
        ROTAR,
        "user_id, resource_id y el pseudonimo dentro de changes; se borra la IP de sus acciones",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "usuarios_comision",
        FUERA_DE_ALCANCE,
        _STAFF + "; si la cuenta tiene filas, el informe lo avisa",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "presencias_correccion",
        FUERA_DE_ALCANCE,
        _STAFF + "; si la cuenta tiene filas, el informe lo avisa",
    ),
    TablaOlvido(
        BASE_ACADEMIC,
        "activeia_credenciales",
        FUERA_DE_ALCANCE,
        _STAFF + "; si la cuenta tiene filas, el informe lo avisa",
    ),
    TablaOlvido(BASE_ACADEMIC, "byok_keys", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "universidades", FUERA_DE_ALCANCE, "dominio de email del tenant"),
    TablaOlvido(BASE_ACADEMIC, "facultades", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "carreras", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "unidades", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "tareas_practicas", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "tareas_practicas_templates", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "ejercicios", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_ACADEMIC, "plantillas_campus", FUERA_DE_ALCANCE, _STAFF),
    # ── ctr_store ────────────────────────────────────────────────────
    TablaOlvido(BASE_CTR, "episodes", ROTAR, "es lo que liga los eventos con el alumno"),
    TablaOlvido(
        BASE_CTR,
        "events",
        INMUTABLE,
        "append-only (ADR-010). El payload de episodio_abierto conserva el pseudonimo "
        "original y los demas payloads, lo que el alumno escribio; el informe los cuenta",
    ),
    TablaOlvido(
        BASE_CTR,
        "dead_letters",
        FUERA_DE_ALCANCE,
        "evidencia de una cadena rota; el informe cuenta los que nombran al alumno",
    ),
    # ── classifier_db ────────────────────────────────────────────────
    TablaOlvido(
        BASE_CLASSIFIER,
        "classifications",
        FUERA_DE_ALCANCE,
        "no lleva pseudonimo: se llega por episode_id, que queda disociado al rotar episodes",
    ),
    TablaOlvido(BASE_CLASSIFIER, "classification_reviews", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_CLASSIFIER, "interrater_ratings", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_CLASSIFIER, "codebook_version", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_CLASSIFIER, "estudio_codificacion", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_CLASSIFIER, "estudio_ancla", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(BASE_CLASSIFIER, "estudio_enunciado", FUERA_DE_ALCANCE, _STAFF),
    TablaOlvido(
        BASE_CLASSIFIER,
        "estudio_membresia",
        FUERA_DE_ALCANCE,
        "email y cuenta de los codificadores del estudio, no de alumnos",
    ),
    # ── content_db ───────────────────────────────────────────────────
    TablaOlvido(
        BASE_CONTENT,
        "materiales",
        FUERA_DE_ALCANCE,
        _STAFF + "; si la cuenta subio materiales, el informe lo avisa",
    ),
)

# Lo que el procedimiento NO alcanza por estar fuera de Postgres. Va en el
# informe de cada corrida: un olvido que calla sus limites se lee como total.
FUERA_DE_LAS_BASES: tuple[str, ...] = (
    "La cuenta en el proveedor de identidad (Clerk): hay que borrarla alla. Mientras "
    "exista, el alumno vuelve a entrar con el MISMO pseudonimo (se deriva de su id).",
    "Los backups: conservan los datos hasta que vence su retencion.",
    "Los logs de los servicios y las sesiones en Redis (vencen solas).",
    "Los datos agregados ya exportados o publicados.",
)


@dataclass(frozen=True)
class PasoOlvido:
    """Una sentencia del olvido sobre una tabla.

    Parametros disponibles: `:t` tenant, `:o` pseudonimo original, `:n`
    pseudonimo nuevo (los tres uuid), `:ot` y `:nt` (los mismos como texto) y
    `:eps` (ids de los episodios del alumno, uuid[]).

    `aplicar=None` es un paso de solo lectura. `por_adaptador=True` es una
    tabla que escribe `OlvidoCorreccionAdapter` (el paso extra de la base): aca
    solo se cuentan las filas, antes de que el adaptador las trate.
    """

    base: str
    tabla: str
    clave: str
    contar: str
    aplicar: str | None = None
    por_adaptador: bool = False
    aviso: str | None = None  # si el conteo es > 0, se agrega al informe


def _rotar(base: str, tabla: str, extra: str = "") -> PasoOlvido:
    """El paso tipico: reemplazar `student_pseudonym` en las filas del tenant."""
    return PasoOlvido(
        base,
        tabla,
        f"{tabla}_rotadas",
        f"SELECT count(*) FROM {tabla} WHERE tenant_id = :t AND student_pseudonym = :o",
        f"UPDATE {tabla} SET student_pseudonym = :n{extra} "
        "WHERE tenant_id = :t AND student_pseudonym = :o",
    )


def _como_staff(tabla: str, columna: str) -> PasoOlvido:
    return PasoOlvido(
        BASE_ACADEMIC,
        tabla,
        f"{tabla}_de_la_cuenta",
        f"SELECT count(*) FROM {tabla} WHERE tenant_id = :t AND {columna} = :o",
        aviso=f"la cuenta tiene filas en {tabla} (rol docente): no se tocaron, revisar a mano",
    )


_ENTREGAS_DEL_ALUMNO = "SELECT id FROM entregas WHERE tenant_id = :t AND student_pseudonym = :o"
_NOMBRA_AL_ALUMNO = "LIKE '%' || CAST(:ot AS text) || '%'"

PASOS_OLVIDO: tuple[PasoOlvido, ...] = (
    # ── academic_main ────────────────────────────────────────────────
    PasoOlvido(
        BASE_ACADEMIC,
        "student_profiles",
        "student_profiles_borrados",
        "SELECT count(*) FROM student_profiles WHERE tenant_id = :t AND student_pseudonym = :o",
        "DELETE FROM student_profiles WHERE tenant_id = :t AND student_pseudonym = :o",
    ),
    _rotar(BASE_ACADEMIC, "inscripciones", ", deleted_at = COALESCE(deleted_at, now())"),
    _rotar(BASE_ACADEMIC, "declaraciones_unidad"),
    _rotar(BASE_ACADEMIC, "respuestas_cuestionario_ia"),
    _rotar(BASE_ACADEMIC, "respuestas_pretest_autoeficacia"),
    _rotar(BASE_ACADEMIC, "respuestas_test_transferencia"),
    _rotar(BASE_ACADEMIC, "pedidos_ayuda", ", mensaje = NULL, contexto = CAST('{}' AS jsonb)"),
    PasoOlvido(
        BASE_ACADEMIC,
        "calificaciones",
        "calificaciones_vaciadas",
        "SELECT count(*) FROM calificaciones WHERE tenant_id = :t "
        f"AND entrega_id IN ({_ENTREGAS_DEL_ALUMNO}) "
        "AND (feedback_general IS NOT NULL OR detalle_criterios <> CAST('[]' AS jsonb))",
        "UPDATE calificaciones SET feedback_general = NULL, "
        "detalle_criterios = CAST('[]' AS jsonb) WHERE tenant_id = :t "
        f"AND entrega_id IN ({_ENTREGAS_DEL_ALUMNO}) "
        "AND (feedback_general IS NOT NULL OR detalle_criterios <> CAST('[]' AS jsonb))",
    ),
    PasoOlvido(
        BASE_ACADEMIC,
        "audit_log",
        "audit_log_rotadas",
        "SELECT count(*) FROM audit_log WHERE tenant_id = :t AND (user_id = :o "
        f"OR resource_id = :o OR CAST(changes AS text) {_NOMBRA_AL_ALUMNO})",
        "UPDATE audit_log SET "
        "ip_address = CASE WHEN user_id = :o THEN NULL ELSE ip_address END, "
        "user_id = CASE WHEN user_id = :o THEN :n ELSE user_id END, "
        "resource_id = CASE WHEN resource_id = :o THEN :n ELSE resource_id END, "
        "changes = CASE WHEN changes IS NULL THEN NULL ELSE CAST(replace("
        "CAST(changes AS text), CAST(:ot AS text), CAST(:nt AS text)) AS jsonb) END "
        "WHERE tenant_id = :t AND (user_id = :o OR resource_id = :o "
        f"OR CAST(changes AS text) {_NOMBRA_AL_ALUMNO})",
    ),
    # Los tres que siguen los escribe OlvidoCorreccionAdapter (necesita el
    # storage para los PDF). Aca se cuentan para la corrida en seco.
    PasoOlvido(
        BASE_ACADEMIC,
        "entrega_artefactos",
        "artefactos_borrados",
        f"SELECT count(*) FROM entrega_artefactos WHERE entrega_id IN ({_ENTREGAS_DEL_ALUMNO})",
        por_adaptador=True,
    ),
    PasoOlvido(
        BASE_ACADEMIC,
        "correcciones_ia",
        "correcciones_vaciadas",
        "SELECT count(*) FROM correcciones_ia WHERE tenant_id = :t "
        f"AND entrega_id IN ({_ENTREGAS_DEL_ALUMNO})",
        por_adaptador=True,
    ),
    PasoOlvido(
        BASE_ACADEMIC,
        "entregas",
        "entregas_rotadas",
        "SELECT count(*) FROM entregas WHERE tenant_id = :t AND student_pseudonym = :o",
        por_adaptador=True,
    ),
    _como_staff("usuarios_comision", "user_id"),
    _como_staff("presencias_correccion", "user_id"),
    _como_staff("activeia_credenciales", "user_id"),
    # ── ctr_store ────────────────────────────────────────────────────
    _rotar(BASE_CTR, "episodes"),
    PasoOlvido(
        BASE_CTR,
        "events",
        "eventos_conservados",
        "SELECT count(*) FROM events WHERE tenant_id = :t AND episode_id = ANY(CAST(:eps AS uuid[]))",
    ),
    PasoOlvido(
        BASE_CTR,
        "events",
        "eventos_con_el_pseudonimo_original",
        "SELECT count(*) FROM events WHERE tenant_id = :t "
        f"AND CAST(payload AS text) {_NOMBRA_AL_ALUMNO}",
        aviso="hay eventos que conservan el pseudonimo original en su payload: son "
        "inmutables (ADR-010). Quien lea ctr_store y conozca ese pseudonimo los encuentra",
    ),
    PasoOlvido(
        BASE_CTR,
        "dead_letters",
        "dead_letters_con_el_pseudonimo_original",
        "SELECT count(*) FROM dead_letters WHERE tenant_id = :t "
        f"AND CAST(raw_payload AS text) {_NOMBRA_AL_ALUMNO}",
        aviso="hay dead letters que nombran al alumno: no se tocaron, revisar a mano",
    ),
    # ── classifier_db (solo lectura) ─────────────────────────────────
    PasoOlvido(
        BASE_CLASSIFIER,
        "classifications",
        "clasificaciones_conservadas",
        "SELECT count(*) FROM classifications WHERE tenant_id = :t "
        "AND episode_id = ANY(CAST(:eps AS uuid[]))",
    ),
    # ── content_db (solo lectura) ────────────────────────────────────
    PasoOlvido(
        BASE_CONTENT,
        "materiales",
        "materiales_de_la_cuenta",
        "SELECT count(*) FROM materiales WHERE tenant_id = :t AND uploaded_by = :o",
        aviso="la cuenta subio materiales (rol docente): no se tocaron, revisar a mano",
    ),
)

# Los episodios del alumno, antes y despues de rotar: una corrida retomada los
# encuentra por el pseudonimo nuevo.
SQL_EPISODIOS_DEL_ALUMNO = (
    "SELECT id FROM episodes WHERE tenant_id = :t AND student_pseudonym IN (:o, :n)"
)

# Un pseudonimo nuevo que ya tiene perfil es el de OTRA persona: rotar hacia el
# fundiria dos alumnos en uno.
SQL_EL_NUEVO_YA_ES_DE_ALGUIEN = (
    "SELECT count(*) FROM student_profiles WHERE tenant_id = :t AND student_pseudonym = :n"
)

_PARAMETRO = re.compile(r"(?<!:):([a-z]+)\b")


def pasos_de(base: str) -> tuple[PasoOlvido, ...]:
    return tuple(p for p in PASOS_OLVIDO if p.base == base)


@dataclass
class ResultadoBase:
    """Lo que paso en una base."""

    base: str
    # "ok" | "fallo" | "sin_verificar" (no se cargo su URL; solo bases de lectura)
    estado: str
    conteos: dict[str, int] = field(default_factory=dict)
    # Lo que queda por cerrar a mano para que el olvido este completo.
    pendientes: list[str] = field(default_factory=list)
    # Limites y cosas a revisar que no dependen de volver a correr.
    avisos: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class InformeOlvido:
    original: UUID
    nuevo: UUID
    confirmado: bool
    bases: list[ResultadoBase] = field(default_factory=list)
    performed_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def bases_con_fallo(self) -> list[str]:
        return [b.base for b in self.bases if b.estado == "fallo"]

    @property
    def completo(self) -> bool:
        """Sin bases caidas ni pendientes. Una corrida en seco nunca es completa."""
        return (
            self.confirmado
            and not self.bases_con_fallo
            and not any(b.pendientes for b in self.bases)
        )

    @property
    def sin_datos(self) -> bool:
        """No se encontro NADA: suele ser un pseudonimo o un tenant mal escritos."""
        return not self.bases_con_fallo and not any(
            n for b in self.bases for n in b.conteos.values()
        )


class FuenteDeBase(Protocol):
    """Lo que `olvidar_alumno` necesita de cada base."""

    async def procesar(
        self,
        original: UUID,
        nuevo: UUID,
        *,
        confirmar: bool,
        contexto: dict[str, Any],
    ) -> ResultadoBase: ...


class _Sesion(Protocol):
    async def execute(self, statement: Any, params: Any = ...) -> Any: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


# Paso extra de una base que no es SQL puro (hoy, la correccion asistida:
# borra los PDF del storage). Recibe la sesion ya abierta y con el tenant
# fijado, y devuelve `(conteos, pendientes)`.
PasoExtra = Callable[[Any, UUID, UUID, bool], Awaitable[tuple[dict[str, int], list[str]]]]


class FuenteSQL:
    """Los pasos de UNA base, en una sola transaccion.

    `abrir` devuelve una sesion de esa base. En seco solo se ejecutan los
    `SELECT count(*)`; con `confirmar` se ejecutan las escrituras y se hace
    commit al final. Si algo falla, la transaccion entera se descarta: una
    base queda olvidada del todo o no se toco.
    """

    def __init__(
        self,
        base: str,
        abrir: Callable[[], AbstractAsyncContextManager[_Sesion]],
        tenant_id: UUID,
        *,
        extra: PasoExtra | None = None,
    ) -> None:
        self.base = base
        self._abrir = abrir
        self._tenant_id = tenant_id
        self._extra = extra

    async def procesar(
        self,
        original: UUID,
        nuevo: UUID,
        *,
        confirmar: bool,
        contexto: dict[str, Any],
    ) -> ResultadoBase:
        resultado = ResultadoBase(base=self.base, estado="ok")
        async with self._abrir() as db:
            try:
                await self._ejecutar(
                    db,
                    "SELECT set_config('app.current_tenant', CAST(:tt AS text), true)",
                    {"tt": str(self._tenant_id)},
                )
                params: dict[str, Any] = {
                    "t": self._tenant_id,
                    "o": original,
                    "n": nuevo,
                    "ot": str(original),
                    "nt": str(nuevo),
                }
                if self.base == BASE_ACADEMIC:
                    ya = await self._ejecutar(db, SQL_EL_NUEVO_YA_ES_DE_ALGUIEN, params)
                    if int(ya.scalar_one()):
                        raise ValueError(
                            "el pseudonimo nuevo ya tiene un perfil: es el de otra persona"
                        )
                if self.base == BASE_CTR:
                    filas = await self._ejecutar(db, SQL_EPISODIOS_DEL_ALUMNO, params)
                    contexto["episode_ids"] = [f[0] for f in filas.all()]
                params["eps"] = contexto.get("episode_ids")

                for paso in pasos_de(self.base):
                    await self._paso(db, paso, params, confirmar, resultado)

                if self._extra is not None:
                    conteos, pendientes = await self._extra(db, original, nuevo, confirmar)
                    resultado.conteos.update(conteos)
                    resultado.pendientes.extend(pendientes)

                if confirmar:
                    await db.commit()
                else:
                    await db.rollback()
            except BaseException:
                await db.rollback()
                raise
        return resultado

    async def _paso(
        self,
        db: _Sesion,
        paso: PasoOlvido,
        params: dict[str, Any],
        confirmar: bool,
        resultado: ResultadoBase,
    ) -> None:
        escribe = confirmar and paso.aplicar is not None
        sql = paso.aplicar if escribe and paso.aplicar is not None else paso.contar
        if "eps" in _PARAMETRO.findall(sql) and params.get("eps") is None:
            # Sin los episodios (ctr_store no respondio) no se puede contar.
            resultado.avisos.append(
                f"{paso.clave}: no se pudo contar porque {BASE_CTR} no respondio"
            )
            return
        res = await self._ejecutar(db, sql, params)
        n = int(getattr(res, "rowcount", 0) or 0) if escribe else int(res.scalar_one())
        if paso.por_adaptador and confirmar and self._extra is None and n:
            # Lo escribe el paso extra. Si no hay, esas filas quedaron como estaban.
            resultado.pendientes.append(
                f"{paso.tabla}: {n} fila(s) sin tratar (falta el adaptador de la correccion)"
            )
            return
        resultado.conteos[paso.clave] = n
        if paso.aviso and n:
            resultado.avisos.append(f"{paso.clave} = {n}: {paso.aviso}")

    @staticmethod
    async def _ejecutar(db: _Sesion, sql: str, params: dict[str, Any]) -> Any:
        from sqlalchemy import text

        usados = set(_PARAMETRO.findall(sql))
        return await db.execute(text(sql), {k: v for k, v in params.items() if k in usados})


def _resumen_del_error(exc: BaseException) -> str:
    """Tipo y primera linea, sin la sentencia ni sus parametros."""
    primera = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return f"{type(exc).__name__}: {primera}"[:300]


async def olvidar_alumno(
    original: UUID,
    fuentes: Mapping[str, FuenteDeBase | None],
    *,
    nuevo: UUID | None = None,
    confirmar: bool = False,
) -> InformeOlvido:
    """Ejecuta el olvido de un alumno, base por base.

    - **En seco por defecto**: sin `confirmar=True` no escribe nada.
    - **Una transaccion por base, ninguna entre bases.** Si una base falla, las
      otras siguen y el informe dice cual fallo. Para retomar se vuelve a
      correr con el MISMO `nuevo`: las bases ya hechas no encuentran nada para
      el pseudonimo original y la que fallo se completa.
    - **Idempotente**: correrlo dos veces deja lo mismo que correrlo una.

    `fuentes` lleva una fuente por base. `academic_main` y `ctr_store` son
    obligatorias; las otras dos pueden faltar (o ser `None`) y quedan como
    `sin_verificar`, porque en ellas no se escribe nada.
    """
    faltan = sorted(b for b in BASES_OBLIGATORIAS if fuentes.get(b) is None)
    if faltan:
        raise ValueError(f"faltan las fuentes de: {', '.join(faltan)}")
    if nuevo is None:
        nuevo = uuid4()
    if nuevo == original:
        raise ValueError("el pseudonimo nuevo no puede ser el original")

    informe = InformeOlvido(original=original, nuevo=nuevo, confirmado=confirmar)
    contexto: dict[str, Any] = {}
    for base in ORDEN_BASES:
        fuente = fuentes.get(base)
        if fuente is None:
            informe.bases.append(ResultadoBase(base=base, estado="sin_verificar"))
            continue
        try:
            resultado = await fuente.procesar(
                original, nuevo, confirmar=confirmar, contexto=contexto
            )
        except Exception as exc:
            logger.exception("olvido_base_fallo base=%s", base)
            resultado = ResultadoBase(base=base, estado="fallo", error=_resumen_del_error(exc))
        informe.bases.append(resultado)
    return informe
