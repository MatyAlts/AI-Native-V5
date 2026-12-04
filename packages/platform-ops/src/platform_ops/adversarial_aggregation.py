"""Agregación de eventos adversos por cohorte (ADR-019, RN-129).

Función pura sobre lista de eventos `intento_adverso_detectado` (cada uno
ya con `category, severity, student_pseudonym, matched_text, ts, pattern_id`)
que produce el output del endpoint `/cohort/{id}/adversarial-events`.

Diseño: separar la agregación pura del fetching cross-DB. La función vive
en platform-ops, testeable sin DB con mocks. El endpoint en
analytics-service llama `RealLongitudinalDataSource.summarize_adversarial_events_by_comision`
(conteos agrupados en la base sobre TODOS los eventos + los 50 más recientes)
y le pasa el resultado a `aggregate_adversarial_counts` (HU-090: antes contaba
sobre los últimos 50).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

# Limite de matched_text en el output (defensa contra payloads gigantes)
_MAX_MATCHED_TEXT_OUTPUT = 200

# Cuantos top students mostrar
_TOP_STUDENTS_LIMIT = 10

# Cuantos eventos sueltos devolver en `recent_events` (los totales no se cortan)
_RECENT_EVENTS_LIMIT = 50


def aggregate_adversarial_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Construye el output del endpoint `/cohort/{id}/adversarial-events`.

    Args:
        events: lista de dicts con keys: `episode_id`, `student_pseudonym`, `ts`,
            `category`, `severity`, `pattern_id`, `matched_text`,
            `guardrails_corpus_hash`. Asume eventos ya filtrados por comisión
            y por `event_type='intento_adverso_detectado'`. Los totales se
            cuentan sobre esta lista: pasale TODOS los eventos, no un corte.
            Para la comisión entera el endpoint usa `aggregate_adversarial_counts`
            con los conteos que agrupa la base (HU-090).

    Returns:
        Dict con:
            - `n_events_total`: int.
            - `counts_by_category`: {category: count}.
            - `counts_by_severity`: {"1": n, "2": n, ..., "5": n}.
            - `counts_by_student`: {student_pseudonym: count}.
            - `top_students_by_n_events`: [{student_pseudonym, n_events}], top 10.
            - `recent_events`: lista de los más recientes (asume input ya ordenado
              desc por ts; si no, se reordena defensivamente). matched_text
              truncado a 200 chars.

    Función pura, idempotente.
    """
    counts = [
        {
            "student_pseudonym": ev.get("student_pseudonym", "unknown"),
            "category": ev.get("category", "unknown"),
            "severity": ev.get("severity", 0),
            "n_events": 1,
        }
        for ev in events
    ]
    return aggregate_adversarial_counts(counts, events)


def aggregate_adversarial_counts(
    counts: list[dict[str, Any]], recent_events: list[dict[str, Any]]
) -> dict[str, Any]:
    """Arma el output del endpoint desde conteos ya agrupados (HU-090).

    Args:
        counts: filas `{student_pseudonym, category, severity, n_events}` que
            cubren TODOS los eventos de la comisión (el datasource las saca con
            `COUNT(*) ... GROUP BY`). Los totales salen de acá.
        recent_events: eventos sueltos para la lista; se ordenan desc por `ts`
            y se cortan a 50. NO intervienen en los totales.

    Mismo shape de salida que `aggregate_adversarial_events`. Función pura.
    """
    counts_by_category: Counter[str] = Counter()
    counts_by_severity: Counter[str] = Counter()
    counts_by_student: Counter[str] = Counter()

    for row in counts:
        n = int(row.get("n_events", 0))
        counts_by_category[row.get("category") or "unknown"] += n
        counts_by_severity[str(row.get("severity", 0))] += n
        counts_by_student[row.get("student_pseudonym", "unknown")] += n

    # Top students por count
    top_students = [
        {"student_pseudonym": alias, "n_events": count}
        for alias, count in counts_by_student.most_common(_TOP_STUDENTS_LIMIT)
    ]

    # Severity buckets fijos 1..5 (incluso si no hay eventos en algunos)
    severity_full = {str(s): counts_by_severity.get(str(s), 0) for s in range(1, 6)}

    # Recent events con matched_text truncado defensivamente
    sorted_events = sorted(
        recent_events,
        key=lambda e: e.get("ts") or "",
        reverse=True,
    )
    recent = []
    for ev in sorted_events[:_RECENT_EVENTS_LIMIT]:
        matched = ev.get("matched_text", "")
        if len(matched) > _MAX_MATCHED_TEXT_OUTPUT:
            matched = matched[:_MAX_MATCHED_TEXT_OUTPUT] + "..."
        recent.append(
            {
                "episode_id": ev.get("episode_id", ""),
                "student_pseudonym": ev.get("student_pseudonym", ""),
                "ts": ev.get("ts", ""),
                "category": ev.get("category", "unknown"),
                "severity": int(ev.get("severity", 0)),
                "pattern_id": ev.get("pattern_id", ""),
                "matched_text": matched,
            }
        )

    return {
        "n_events_total": sum(counts_by_category.values()),
        "counts_by_category": dict(counts_by_category),
        "counts_by_severity": severity_full,
        "counts_by_student": dict(counts_by_student),
        "top_students_by_n_events": top_students,
        "recent_events": recent,
    }
