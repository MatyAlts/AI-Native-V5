"""Adaptador DB real para exportación académica + análisis longitudinal.

Reemplaza los `_StubDataSource` de F7 con queries reales que respetan
la arquitectura de 3 bases lógicas:

  - **ctr_store**: episodes + events (con RLS por tenant)
  - **classifier_db**: classifications (con RLS por tenant)

Ambas DBs se acceden con **sesiones separadas** (ADR-005). El adaptador
abre dos sesiones, una por DB, y las coordina. RLS se activa seteando
`SET LOCAL app.current_tenant` al inicio de cada transacción.

Uso:
    async with get_ctr_session() as ctr_s, get_classifier_session() as cls_s:
        ds = RealDataSource(
            ctr_session=ctr_s,
            classifier_session=cls_s,
            tenant_id=tenant_id,
        )
        dataset = await exporter.export_cohort(...)

Los tests de este módulo usan SQLite in-memory (sin RLS real, pero
suficiente para verificar la lógica de joins y filtros).
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime
from uuid import UUID

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from platform_ops.desanimo import senales_de_desanimo
from platform_ops.language_segmentation import DEFAULT_LANGUAGE, resolve_episode_languages
from platform_ops.longitudinal import pasiva_por_sobreuso, sin_veredicto, subgrupo_key_de

logger = logging.getLogger(__name__)


class RealCohortDataSource:
    """DataSource real que implementa la interface del AcademicExporter.

    Requiere dos sesiones (ctr_store + classifier_db) ya con el RLS
    aplicado vía `SET LOCAL app.current_tenant = '<uuid>'`.
    """

    def __init__(
        self,
        ctr_session: AsyncSession,
        classifier_session: AsyncSession,
        tenant_id: UUID,
    ) -> None:
        self.ctr = ctr_session
        self.classifier = classifier_session
        self.tenant_id = tenant_id

    async def list_episodes_in_comision(self, comision_id: UUID, since: datetime) -> list[dict]:
        """Lista episodios de la comisión abiertos desde `since`.

        RLS filtra automáticamente por tenant; el WHERE doble es
        defensivo (patrón recomendado en ADR-007).
        """
        # Import late para evitar ciclos en testing
        from ctr_service.models import Episode

        stmt = (
            select(Episode)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)  # doble filtro
            .where(Episode.opened_at >= since)
            .order_by(Episode.opened_at.asc())
        )
        result = await self.ctr.execute(stmt)
        episodes = result.scalars().all()
        return [
            {
                "id": ep.id,
                "comision_id": ep.comision_id,
                "student_pseudonym": ep.student_pseudonym,
                "problema_id": getattr(ep, "problema_id", None),
                "opened_at": ep.opened_at,
            }
            for ep in episodes
        ]

    async def list_events_for_episode(self, episode_id: UUID) -> list[dict]:
        """Lista los eventos de un episodio, ordenados por seq."""
        from ctr_service.models import Event

        stmt = (
            select(Event)
            .where(Event.episode_id == episode_id)
            .where(Event.tenant_id == self.tenant_id)  # doble filtro
            .order_by(Event.seq.asc())
        )
        result = await self.ctr.execute(stmt)
        events = result.scalars().all()
        return [
            {
                "seq": ev.seq,
                "event_type": ev.event_type,
                "ts": ev.ts.isoformat().replace("+00:00", "Z") if ev.ts else None,
                "payload": ev.payload or {},
            }
            for ev in events
        ]

    async def get_current_classification(self, episode_id: UUID) -> dict | None:
        """Obtiene la clasificación actual (`is_current=true`) de un episodio."""
        from classifier_service.models import Classification

        stmt = (
            select(Classification)
            .where(Classification.episode_id == episode_id)
            .where(Classification.tenant_id == self.tenant_id)
            .where(Classification.is_current.is_(True))
            .order_by(Classification.classified_at.desc())
            .limit(1)
        )
        result = await self.classifier.execute(stmt)
        c = result.scalar_one_or_none()
        if c is None:
            return None
        return {
            "appropriation": c.appropriation,
            "appropiation": c.appropriation,  # compat con academic_export.py
            "classifier_config_hash": c.classifier_config_hash,
            "ct_summary": c.ct_summary,
            "ccd_mean": c.ccd_mean,
            "ccd_orphan_ratio": c.ccd_orphan_ratio,
            "cii_stability": c.cii_stability,
            "cii_evolution": c.cii_evolution,
        }


def _ejercicio_id_de(meta: object) -> str | None:
    """`Episode.meta['ejercicio_id']` como string, o None (HU-068).

    `meta` es JSONB libre; los episodios de TPs sin ejercicios no lo traen.
    """
    if not isinstance(meta, dict):
        return None
    valor = meta.get("ejercicio_id")
    return str(valor) if valor else None


INTEGRITY_EVENT_TYPES = (
    "pestana_perdida",
    "pestana_recuperada",
    "copia_intentada",
    "pega_intentada",
)


def _ts_iso(ts: datetime | None) -> str | None:
    return ts.isoformat().replace("+00:00", "Z") if ts else None


def _as_int(value: object) -> int:
    """Severidad del payload: puede llegar como int (SQLite) o texto (Postgres `->>`)."""
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 0


def _adversarial_event_dict(ev, student_id: str) -> dict:
    payload = ev.payload or {}
    return {
        "episode_id": str(ev.episode_id),
        "student_pseudonym": student_id,
        "ts": _ts_iso(ev.ts),
        "category": payload.get("category", "unknown"),
        "severity": int(payload.get("severity", 0)),
        "pattern_id": payload.get("pattern_id", ""),
        "matched_text": payload.get("matched_text", ""),
        "guardrails_corpus_hash": payload.get("guardrails_corpus_hash", ""),
    }


def _integrity_event_dict(ev, student_id: str) -> dict:
    return {
        "episode_id": str(ev.episode_id),
        "student_pseudonym": student_id,
        "ts": _ts_iso(ev.ts),
        "event_type": ev.event_type,
        "payload": ev.payload or {},
    }


class RealLongitudinalDataSource:
    """DataSource real para análisis longitudinal.

    La query clave cruza episodes (para obtener student_pseudonym) con
    classifications (para las etiquetas) y agrupa por estudiante.
    """

    def __init__(
        self,
        ctr_session: AsyncSession,
        classifier_session: AsyncSession,
        tenant_id: UUID,
        pseudonymize_fn=None,
    ) -> None:
        self.ctr = ctr_session
        self.classifier = classifier_session
        self.tenant_id = tenant_id
        # Si se provee, las filas se anonimizan (útil para endpoint público)
        self.pseudonymize_fn = pseudonymize_fn

    async def _filter_episode_ids_by_language(
        self, episode_ids: list[UUID], language: str | None
    ) -> list[UUID]:
        """Restringe `episode_ids` a los que resuelven al `language` pedido.

        `language=None` (sin filtro) devuelve `episode_ids` intacto — no
        ejecuta query extra. El filtro se aplica ANTES de que el caller siga
        armando su query de agregación (progresión, alertas, eventos
        adversariales, etc.), para que la métrica se recalcule sobre el
        subconjunto en vez de filtrarse después de agregar (multi-language-
        research-integrity, sección 4.8).
        """
        if language is None or not episode_ids:
            return episode_ids
        resolved = await resolve_episode_languages(self.ctr, self.tenant_id, episode_ids)
        return [eid for eid in episode_ids if resolved.get(eid, DEFAULT_LANGUAGE) == language]

    async def list_classifications_grouped_by_student(
        self, comision_id: UUID, language: str | None = None
    ) -> dict[str, list[dict]]:
        """Devuelve {student_pseudonym: [classification_dict, ...]}.

        Cuando el caller pasa `pseudonymize_fn`, la key del dict puede ser
        un alias anonimizado en vez del pseudonym crudo — uso reservado a
        export académico (`academic_export.py`). En el flujo de UI interna
        (progression, adversarial-events) `pseudonymize_fn=None` y la key
        es el `str(student_pseudonym)` directo.

        `language` (opcional, multi-language-research-integrity sección 4.8):
        restringe la agregación a los episodios de ese lenguaje ANTES de
        traer las clasificaciones — la ausencia del parámetro preserva el
        comportamiento actual.

        La agrupación por estudiante se hace en Python en vez de SQL
        porque las dos tablas viven en DBs distintas (3-base pattern).
        Esto es OK para cohortes del piloto (<500 episodios).
        """
        from classifier_service.models import Classification
        from ctr_service.models import Episode

        # 1. Traer episodios de la comisión para resolver episode_id →
        #    student_pseudonym.
        ep_stmt = (
            select(Episode.id, Episode.student_pseudonym)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
        )
        ep_result = await self.ctr.execute(ep_stmt)
        ep_to_student: dict[UUID, UUID] = {row.id: row.student_pseudonym for row in ep_result.all()}
        if not ep_to_student:
            return {}

        episode_ids = await self._filter_episode_ids_by_language(
            list(ep_to_student.keys()), language
        )
        if not episode_ids:
            return {}
        ep_to_student = {eid: ep_to_student[eid] for eid in episode_ids}

        # 2. Traer clasificaciones current de esos episodios
        cls_stmt = (
            select(Classification)
            .where(Classification.comision_id == comision_id)
            .where(Classification.tenant_id == self.tenant_id)
            .where(Classification.is_current.is_(True))
            .where(Classification.episode_id.in_(ep_to_student.keys()))
            .order_by(Classification.classified_at.asc())
        )
        cls_result = await self.classifier.execute(cls_stmt)

        # 3. Agrupar por estudiante
        grouped: dict[str, list[dict]] = {}
        for c in cls_result.scalars().all():
            student_pseudo = ep_to_student.get(c.episode_id)
            if student_pseudo is None:
                continue  # episodio de otra comisión (shouldn't happen con RLS)

            alias = (
                self.pseudonymize_fn(student_pseudo)
                if self.pseudonymize_fn
                else str(student_pseudo)
            )
            grouped.setdefault(alias, []).append(
                {
                    "episode_id": c.episode_id,
                    "classified_at": c.classified_at,
                    "appropriation": c.appropriation,
                    "ct_summary": c.ct_summary,
                    "ccd_mean": c.ccd_mean,
                    "ccd_orphan_ratio": c.ccd_orphan_ratio,
                    "cii_stability": c.cii_stability,
                    "cii_evolution": c.cii_evolution,
                    "subgrupo_key": subgrupo_key_de(c.features),
                    "pasiva_por_sobreuso": pasiva_por_sobreuso(c.appropriation, c.features),
                }
            )

        return grouped

    async def list_adversarial_events_by_comision(
        self,
        comision_id: UUID,
        limit_recent: int = 50,
        language: str | None = None,
    ) -> list[dict]:
        """ADR-019: lista eventos `intento_adverso_detectado` de una comisión.

        Cross-DB CTR: cruza `Event` (event_type='intento_adverso_detectado')
        con `Episode` (para obtener `student_pseudonym` + `comision_id`).
        Devuelve lista plana de dicts; el caller agrega contadores.

        `language` (opcional, multi-language-research-integrity sección 4.8):
        restringe a los episodios de ese lenguaje ANTES de traer los eventos.

        `limit_recent` corta la LISTA: no cuentes sobre ella. Para totales de la
        comisión usá `summarize_adversarial_events_by_comision` (HU-090).
        """
        from ctr_service.models import Episode, Event

        # 1. Episodios de la comision para resolver episode_id → student
        ep_stmt = (
            select(Episode.id, Episode.student_pseudonym)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
        )
        ep_result = await self.ctr.execute(ep_stmt)
        ep_to_student: dict[UUID, UUID] = {row.id: row.student_pseudonym for row in ep_result.all()}
        if not ep_to_student:
            return []

        episode_ids = await self._filter_episode_ids_by_language(
            list(ep_to_student.keys()), language
        )
        if not episode_ids:
            return []
        ep_to_student = {eid: ep_to_student[eid] for eid in episode_ids}

        # 2. Eventos adversos de esos episodios
        ev_stmt = (
            select(Event)
            .where(Event.event_type == "intento_adverso_detectado")
            .where(Event.tenant_id == self.tenant_id)
            .where(Event.episode_id.in_(ep_to_student.keys()))
            .order_by(Event.ts.desc())
        )
        ev_result = await self.ctr.execute(ev_stmt)

        out: list[dict] = []
        for ev in ev_result.scalars().all():
            student_pseudo = ep_to_student.get(ev.episode_id)
            if student_pseudo is None:
                continue
            out.append(_adversarial_event_dict(ev, self._student_id(student_pseudo)))

        return out[:limit_recent] if limit_recent else out

    async def list_integrity_events_by_comision(
        self,
        comision_id: UUID,
        limit_recent: int = 50,
    ) -> list[dict]:
        """Lista eventos de integridad del episodio (foco + clipboard) de una comisión.

        Cubre los 4 event_types side-channel del epic Tab Focus & Clipboard:
          - `pestana_perdida` / `pestana_recuperada` (cambio de foco del browser)
          - `copia_intentada` / `pega_intentada` (clipboard bloqueado en Monaco)

        A diferencia de `intento_adverso_detectado` (prompt-based, ADR-019),
        estos eventos NO tienen `category`/`severity`/`pattern_id` — cada uno
        tiene su propio shape de payload. Devuelve dicts con el payload crudo
        para que el frontend lo formatee según el tipo.

        `limit_recent` corta la LISTA: no cuentes sobre ella. Para totales de la
        comisión usá `summarize_integrity_events_by_comision` (HU-090).
        """
        from ctr_service.models import Episode, Event

        ep_stmt = (
            select(Episode.id, Episode.student_pseudonym)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
        )
        ep_result = await self.ctr.execute(ep_stmt)
        ep_to_student: dict[UUID, UUID] = {row.id: row.student_pseudonym for row in ep_result.all()}
        if not ep_to_student:
            return []

        ev_stmt = (
            select(Event)
            .where(Event.event_type.in_(INTEGRITY_EVENT_TYPES))
            .where(Event.tenant_id == self.tenant_id)
            .where(Event.episode_id.in_(ep_to_student.keys()))
            .order_by(Event.ts.desc())
        )
        ev_result = await self.ctr.execute(ev_stmt)

        out: list[dict] = []
        for ev in ev_result.scalars().all():
            student_pseudo = ep_to_student.get(ev.episode_id)
            if student_pseudo is None:
                continue
            out.append(_integrity_event_dict(ev, self._student_id(student_pseudo)))

        return out[:limit_recent] if limit_recent else out

    def _student_id(self, student_pseudo: UUID) -> str:
        return self.pseudonymize_fn(student_pseudo) if self.pseudonymize_fn else str(student_pseudo)

    async def summarize_adversarial_events_by_comision(
        self,
        comision_id: UUID,
        limit_recent: int = 50,
        language: str | None = None,
    ) -> dict:
        """HU-090: conteos de TODOS los `intento_adverso_detectado` de la comisión
        y sólo los `limit_recent` más recientes como lista.

        A diferencia de `list_adversarial_events_by_comision` (que corta la
        lista y dejaba que el caller contara sobre el corte), acá los conteos
        salen de la base con `COUNT(*) ... GROUP BY` (episodio, categoría,
        severidad) y los recientes con `ORDER BY ts DESC LIMIT n`.

        Devuelve:
            - `counts`: [{student_pseudonym, category, severity, n_events}].
            - `recent_events`: misma forma que `list_adversarial_events_by_comision`,
              del más nuevo al más viejo.
            - `episode_ids`: episodios con al menos un evento (para declarar
              `languages_present` sobre todos, no sólo sobre los recientes).
        """
        from ctr_service.models import Event

        ep_to_student = await self._episodes_of_comision(comision_id, language)
        vacio: dict = {"counts": [], "recent_events": [], "episode_ids": []}
        if not ep_to_student:
            return vacio

        def _filtro(stmt):
            return (
                stmt.where(Event.event_type == "intento_adverso_detectado")
                .where(Event.tenant_id == self.tenant_id)
                .where(Event.episode_id.in_(ep_to_student.keys()))
            )

        # Subconsulta etiquetada: así el GROUP BY agrupa por las mismas
        # columnas que el SELECT (en Postgres, repetir `payload ->> $n` con
        # otro parámetro no cuenta como la misma expresión).
        sub = _filtro(
            select(
                Event.episode_id.label("episode_id"),
                Event.payload["category"].as_string().label("category"),
                Event.payload["severity"].as_string().label("severity"),
            )
        ).subquery()
        counts_stmt = select(
            sub.c.episode_id, sub.c.category, sub.c.severity, func.count().label("n")
        ).group_by(sub.c.episode_id, sub.c.category, sub.c.severity)

        counts: list[dict] = []
        episode_ids: set[UUID] = set()
        for row in (await self.ctr.execute(counts_stmt)).all():
            student_pseudo = ep_to_student.get(row.episode_id)
            if student_pseudo is None:
                continue
            episode_ids.add(row.episode_id)
            counts.append(
                {
                    "student_pseudonym": self._student_id(student_pseudo),
                    "category": row.category or "unknown",
                    "severity": _as_int(row.severity),
                    "n_events": int(row.n),
                }
            )

        recent_stmt = (
            _filtro(select(Event)).order_by(Event.ts.desc(), Event.id.desc()).limit(limit_recent)
        )
        recent = [
            _adversarial_event_dict(ev, self._student_id(ep_to_student[ev.episode_id]))
            for ev in (await self.ctr.execute(recent_stmt)).scalars().all()
            if ev.episode_id in ep_to_student
        ]
        return {"counts": counts, "recent_events": recent, "episode_ids": sorted(episode_ids)}

    async def summarize_integrity_events_by_comision(
        self,
        comision_id: UUID,
        limit_recent: int = 50,
    ) -> dict:
        """HU-090: conteos por tipo y por alumno sobre TODOS los eventos de
        integridad (foco + clipboard) de la comisión; sólo `recent_events`
        se limita a `limit_recent`, del más nuevo al más viejo.

        Devuelve `{n_events_total, counts_by_type, counts_by_student,
        recent_events}`; los recientes con la forma de
        `list_integrity_events_by_comision`.
        """
        from ctr_service.models import Event

        ep_to_student = await self._episodes_of_comision(comision_id, None)
        resumen: dict = {
            "n_events_total": 0,
            "counts_by_type": {},
            "counts_by_student": {},
            "recent_events": [],
        }
        if not ep_to_student:
            return resumen

        def _filtro(stmt):
            return (
                stmt.where(Event.event_type.in_(INTEGRITY_EVENT_TYPES))
                .where(Event.tenant_id == self.tenant_id)
                .where(Event.episode_id.in_(ep_to_student.keys()))
            )

        counts_stmt = _filtro(
            select(Event.episode_id, Event.event_type, func.count().label("n"))
        ).group_by(Event.episode_id, Event.event_type)
        by_type: Counter[str] = Counter()
        by_student: Counter[str] = Counter()
        for row in (await self.ctr.execute(counts_stmt)).all():
            student_pseudo = ep_to_student.get(row.episode_id)
            if student_pseudo is None:
                continue
            by_type[row.event_type] += int(row.n)
            by_student[self._student_id(student_pseudo)] += int(row.n)

        recent_stmt = (
            _filtro(select(Event)).order_by(Event.ts.desc(), Event.id.desc()).limit(limit_recent)
        )
        recent = [
            _integrity_event_dict(ev, self._student_id(ep_to_student[ev.episode_id]))
            for ev in (await self.ctr.execute(recent_stmt)).scalars().all()
            if ev.episode_id in ep_to_student
        ]
        resumen.update(
            n_events_total=sum(by_type.values()),
            counts_by_type=dict(by_type),
            counts_by_student=dict(by_student),
            recent_events=recent,
        )
        return resumen

    async def _episodes_of_comision(
        self, comision_id: UUID, language: str | None
    ) -> dict[UUID, UUID]:
        """{episode_id: student_pseudonym} de la comisión en este tenant,
        restringido a `language` si viene."""
        from ctr_service.models import Episode

        ep_stmt = (
            select(Episode.id, Episode.student_pseudonym)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
        )
        ep_to_student: dict[UUID, UUID] = {
            row.id: row.student_pseudonym for row in (await self.ctr.execute(ep_stmt)).all()
        }
        if not ep_to_student:
            return {}
        episode_ids = await self._filter_episode_ids_by_language(
            list(ep_to_student.keys()), language
        )
        return {eid: ep_to_student[eid] for eid in episode_ids}

    async def list_episodes_with_classifications_for_student(
        self,
        student_pseudonym: UUID,
        comision_id: UUID,
        academic_session: AsyncSession,
        con_desanimo: bool = False,
    ) -> list[dict]:
        """ADR-018 + drill-down: lista de episodios del estudiante con
        classification + template_id. Pensado para que el frontend muestre un
        dropdown "selectable" en vez de pedir UUIDs pegados.

        Incluye cerrados y pausados (ADR-055): el episodio abandonado queda
        `paused` y el docente lo ve marcado para decidir qué hacer. NO incluye
        `open` a propósito: son episodios en curso (o transitorios por el race
        del worker) y no deben aparecer como "sesiones" en el drill-down del
        docente. La reanudación de un `open` sin cerrar la garantiza la
        idempotencia server-side de `open_episode` (find_open_episode), no esta
        lista — así no se ensucia la vista del docente. Read-only; no toca CTR.

        Triple cross-DB ctr + classifier + academic. Ordenado por
        `closed_at` desc con NULLs primero (paused, que no tienen closed_at,
        arriba — son los que piden atención).

        Excluye episodios fantasma (`meta['superseded'] == True`, marcados por
        `scripts/mark-ghost-episodes.py`): son intentos redundantes de un
        ejercicio ya completado en otra sesion (ghost_resume_duplicate) y NO
        deben contar como "sesiones" en el drill-down. El filtro se aplica en
        Python sobre el `meta` (JSONB) traido en el SELECT — robusto contra
        diferencias de operador JSONB entre Postgres y el SQLite de los tests.

        HU-072: con `con_desanimo=True` (solo la vista del docente) cada
        episodio trae `desanimo`, las citas de `senales_de_desanimo` sobre los
        `prompt_enviado` del alumno. Una sola consulta extra al CTR para todos
        los episodios; no se devuelven los mensajes completos, solo las citas.
        Sin el flag, `desanimo` es `[]` y no se lee ningún mensaje.
        """
        from academic_service.models.operacional import TareaPractica
        from classifier_service.models import Classification
        from ctr_service.models import Episode, Event

        ep_stmt = (
            select(
                Episode.id,
                Episode.problema_id,
                Episode.opened_at,
                Episode.closed_at,
                Episode.estado,
                Episode.events_count,
                Episode.meta,
            )
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
            .where(Episode.student_pseudonym == student_pseudonym)
            .where(Episode.estado.in_(["closed", "paused"]))
            .order_by(Episode.closed_at.desc().nullsfirst())
        )
        ep_result = await self.ctr.execute(ep_stmt)
        # Excluir superseded (ghost resume duplicates) — filtro en Python sobre
        # el meta JSONB para no depender del operador JSONB del backend.
        episodes_raw = [row for row in ep_result.all() if not (row.meta or {}).get("superseded")]
        if not episodes_raw:
            return []

        ep_ids = [row.id for row in episodes_raw]
        problema_ids = list({row.problema_id for row in episodes_raw})

        # Templates (por TP)
        tp_stmt = (
            select(
                TareaPractica.id,
                TareaPractica.template_id,
                TareaPractica.codigo,
                TareaPractica.titulo,
            )
            .where(TareaPractica.id.in_(problema_ids))
            .where(TareaPractica.tenant_id == self.tenant_id)
        )
        tp_result = await academic_session.execute(tp_stmt)
        tp_by_id: dict[UUID, dict] = {
            row.id: {"template_id": row.template_id, "codigo": row.codigo, "titulo": row.titulo}
            for row in tp_result.all()
        }

        # Classifications current
        cls_stmt = (
            select(Classification)
            .where(Classification.episode_id.in_(ep_ids))
            .where(Classification.tenant_id == self.tenant_id)
            .where(Classification.is_current.is_(True))
        )
        cls_result = await self.classifier.execute(cls_stmt)
        cls_by_episode: dict[UUID, dict] = {
            c.episode_id: {
                "appropriation": c.appropriation,
                "classified_at": c.classified_at,
                "subgrupo_key": subgrupo_key_de(c.features),
                "pasiva_por_sobreuso": pasiva_por_sobreuso(c.appropriation, c.features),
                # HU-068: el juez no decidió y nadie lo revisó. La regla vive
                # en `platform_ops.sin_veredicto`; el front usa el booleano.
                "sin_veredicto": sin_veredicto(c.features),
            }
            for c in cls_result.scalars().all()
        }

        # HU-072: mensajes del alumno por episodio, en orden, en UNA consulta.
        mensajes_por_episodio: dict[UUID, list[str]] = {}
        if con_desanimo:
            ev_stmt = (
                select(Event.episode_id, Event.payload)
                .where(Event.episode_id.in_(ep_ids))
                .where(Event.tenant_id == self.tenant_id)
                .where(Event.event_type == "prompt_enviado")
                .order_by(Event.episode_id, Event.seq.asc())
            )
            for ev in (await self.ctr.execute(ev_stmt)).all():
                contenido = (ev.payload or {}).get("content")
                if isinstance(contenido, str):
                    mensajes_por_episodio.setdefault(ev.episode_id, []).append(contenido)

        out: list[dict] = []
        for row in episodes_raw:
            tp = tp_by_id.get(row.problema_id, {})
            cls = cls_by_episode.get(row.id)
            out.append(
                {
                    "episode_id": str(row.id),
                    "problema_id": str(row.problema_id),
                    "estado": row.estado,
                    "tarea_codigo": tp.get("codigo"),
                    "tarea_titulo": tp.get("titulo"),
                    "template_id": str(tp["template_id"]) if tp.get("template_id") else None,
                    "opened_at": row.opened_at.isoformat().replace("+00:00", "Z")
                    if row.opened_at
                    else None,
                    "closed_at": row.closed_at.isoformat().replace("+00:00", "Z")
                    if row.closed_at
                    else None,
                    "events_count": row.events_count,
                    "appropriation": cls["appropriation"] if cls else None,
                    "subgrupo_key": cls["subgrupo_key"] if cls else None,
                    "pasiva_por_sobreuso": cls["pasiva_por_sobreuso"] if cls else False,
                    "sin_veredicto": cls["sin_veredicto"] if cls else False,
                    # HU-068: el ejercicio del episodio (ADR-049, `meta`), para
                    # que el docente lo lea por ejercicio y no como «Sesión N».
                    "ejercicio_id": _ejercicio_id_de(row.meta),
                    # HU-072: señal para acompañar, no parte del veredicto.
                    "desanimo": senales_de_desanimo(mensajes_por_episodio.get(row.id, [])),
                    "classified_at": (
                        cls["classified_at"].isoformat().replace("+00:00", "Z")
                        if cls and cls["classified_at"]
                        else None
                    ),
                }
            )
        return out

    async def resumen_de_episodios(
        self,
        episode_ids: list[UUID],
        comision_id: UUID,
        academic_session: AsyncSession,
    ) -> list[dict]:
        """HU-068: quién, qué y cuándo de cada episodio, para la cola de revisión.

        Devuelve, por episodio de `comision_id` y del tenant (un id de otra
        comisión se ignora aunque se pida, N01): `episode_id`,
        `student_pseudonym`, `tarea_titulo` (de `tareas_practicas` por
        `problema_id`), `ejercicio_titulo` (de `ejercicios` por
        `meta.ejercicio_id`) y `opened_at`.

        Sin joins cross-base: una consulta al CTR y una por tabla de
        `academic_main`, con su propia sesión (RLS la aplica el caller), como
        `list_episodes_with_classifications_for_student`. Read-only.
        """
        from academic_service.models.operacional import Ejercicio, TareaPractica
        from ctr_service.models import Episode

        if not episode_ids:
            return []
        ep_stmt = (
            select(
                Episode.id,
                Episode.student_pseudonym,
                Episode.problema_id,
                Episode.opened_at,
                Episode.meta,
            )
            .where(Episode.id.in_(list(episode_ids)))
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
        )
        episodios = (await self.ctr.execute(ep_stmt)).all()
        if not episodios:
            return []

        # Se compara como texto (`CAST(id AS VARCHAR)` contra `str(uuid)`):
        # en Postgres da el mismo resultado que comparar uuid, y además
        # funciona con tablas que guardan el id como texto con guiones (el
        # SQLite de los tests). Las dos tablas son chicas (decenas a cientos de
        # filas por tenant), así que perder el índice de la PK no pesa.
        tp_ids = sorted({str(row.problema_id) for row in episodios})
        tp_result = await academic_session.execute(
            select(cast(TareaPractica.id, String).label("id"), TareaPractica.titulo)
            .where(cast(TareaPractica.id, String).in_(tp_ids))
            .where(cast(TareaPractica.tenant_id, String) == str(self.tenant_id))
        )
        tp_titulo = {str(row.id): row.titulo for row in tp_result.all()}

        ej_ids: set[str] = set()
        for row in episodios:
            ej = _ejercicio_id_de(row.meta)
            if ej is not None:
                try:
                    ej_ids.add(str(UUID(ej)))
                except ValueError:
                    continue
        ej_titulo: dict[str, str] = {}
        if ej_ids:
            ej_result = await academic_session.execute(
                select(cast(Ejercicio.id, String).label("id"), Ejercicio.titulo)
                .where(cast(Ejercicio.id, String).in_(sorted(ej_ids)))
                .where(cast(Ejercicio.tenant_id, String) == str(self.tenant_id))
            )
            ej_titulo = {str(row.id): row.titulo for row in ej_result.all()}

        out: list[dict] = []
        for row in episodios:
            ej = _ejercicio_id_de(row.meta)
            try:
                ej_norm = str(UUID(ej)) if ej else None
            except ValueError:
                ej_norm = None
            out.append(
                {
                    "episode_id": str(row.id),
                    "student_pseudonym": str(row.student_pseudonym),
                    "tarea_titulo": tp_titulo.get(str(row.problema_id)),
                    "ejercicio_titulo": ej_titulo.get(ej_norm) if ej_norm else None,
                    "opened_at": row.opened_at.isoformat().replace("+00:00", "Z")
                    if row.opened_at
                    else None,
                }
            )
        return out

    async def list_classifications_with_templates_for_student(
        self,
        student_pseudonym: UUID,
        comision_id: UUID,
        academic_session: AsyncSession,
        language: str | None = None,
    ) -> list[dict]:
        """ADR-018: devuelve clasificaciones de UN estudiante en una comision,
        cada una con `template_id` resuelto vía academic_main.

        Triple cross-DB: ctr (Episode) + classifier (Classification) +
        academic (TareaPractica.template_id). Cada query con su propia
        sesion (RLS aplicado por el caller).

        `language` (opcional, multi-language-research-integrity sección 4.8):
        restringe a los episodios de ese lenguaje ANTES de resolver templates
        y traer clasificaciones.

        Devuelve lista plana de dicts; el caller agrupa por template_id
        via `compute_evolution_per_template`.
        """
        # Late imports para evitar ciclos en testing
        from academic_service.models.operacional import TareaPractica
        from classifier_service.models import Classification
        from ctr_service.models import Episode

        # 1. Episodios del estudiante en la comision
        ep_stmt = (
            select(Episode.id, Episode.problema_id)
            .where(Episode.comision_id == comision_id)
            .where(Episode.tenant_id == self.tenant_id)
            .where(Episode.student_pseudonym == student_pseudonym)
        )
        ep_result = await self.ctr.execute(ep_stmt)
        ep_to_problema: dict[UUID, UUID] = {row.id: row.problema_id for row in ep_result.all()}
        if not ep_to_problema:
            return []

        episode_ids = await self._filter_episode_ids_by_language(
            list(ep_to_problema.keys()), language
        )
        if not episode_ids:
            return []
        ep_to_problema = {eid: ep_to_problema[eid] for eid in episode_ids}

        # 2. Resolver problema_id → template_id + unidad_id via academic_main
        problema_ids = list(set(ep_to_problema.values()))
        tp_stmt = (
            select(TareaPractica.id, TareaPractica.template_id, TareaPractica.unidad_id)
            .where(TareaPractica.id.in_(problema_ids))
            .where(TareaPractica.tenant_id == self.tenant_id)
        )
        tp_result = await academic_session.execute(tp_stmt)
        tp_data: dict[UUID, dict] = {
            row.id: {"template_id": row.template_id, "unidad_id": row.unidad_id}
            for row in tp_result.all()
        }

        # 3. Classifications current de esos episodios
        cls_stmt = (
            select(Classification)
            .where(Classification.comision_id == comision_id)
            .where(Classification.tenant_id == self.tenant_id)
            .where(Classification.is_current.is_(True))
            .where(Classification.episode_id.in_(ep_to_problema.keys()))
            .order_by(Classification.classified_at.asc())
        )
        cls_result = await self.classifier.execute(cls_stmt)

        # 4. Construir lista con template_id + unidad_id resueltos
        out: list[dict] = []
        for c in cls_result.scalars().all():
            problema_id = ep_to_problema.get(c.episode_id)
            tp = tp_data.get(problema_id, {}) if problema_id else {}
            out.append(
                {
                    "episode_id": c.episode_id,
                    "problema_id": problema_id,
                    "template_id": tp.get(
                        "template_id"
                    ),  # None si TP huerfana → skipped downstream
                    "unidad_id": tp.get(
                        "unidad_id"
                    ),  # None si sin unidad → "sin_unidad" downstream
                    "classified_at": c.classified_at,
                    "appropriation": c.appropriation,
                    "subgrupo_key": subgrupo_key_de(c.features),
                    "pasiva_por_sobreuso": pasiva_por_sobreuso(c.appropriation, c.features),
                }
            )

        return out

    async def list_unidades_by_ids(
        self,
        unidad_ids: list[UUID],
        academic_session: AsyncSession,
    ) -> dict[str, dict]:
        """Resuelve unidad_id → {nombre} via academic_main.

        Devuelve dict keyed by str(unidad_id) para alinear con el sentinel
        "sin_unidad" que usa compute_evolution_per_unidad.

        Guard: si la lista esta vacia devuelve {} sin ejecutar query
        (evita IN clause vacia que falla en Postgres).
        """
        if not unidad_ids:
            return {}

        from academic_service.models.operacional import Unidad

        stmt = (
            select(Unidad.id, Unidad.nombre)
            .where(Unidad.id.in_(unidad_ids))
            .where(Unidad.tenant_id == self.tenant_id)
            .where(Unidad.deleted_at.is_(None))
        )
        result = await academic_session.execute(stmt)
        return {str(row.id): {"nombre": row.nombre} for row in result.all()}


# ── Helper para setear RLS ────────────────────────────────────────────


async def set_tenant_rls(session: AsyncSession, tenant_id: UUID) -> None:
    """Setea el tenant_id para que RLS filtre automáticamente.

    Debe llamarse al inicio de cada transacción. SET LOCAL dura solo
    hasta el final de la transacción actual — por eso rollbacks + new
    txn necesitan re-setearlo.
    """
    from sqlalchemy import text

    # SET LOCAL no admite bind parameters (Postgres utility statement).
    # Interpolamos literal: tenant_id es UUID validado por type hint,
    # no puede contener comillas ni caracteres que inyecten SQL.
    await session.execute(text(f"SET LOCAL app.current_tenant = '{tenant_id}'"))


__all__ = [
    "RealCohortDataSource",
    "RealLongitudinalDataSource",
    "set_tenant_rls",
]
