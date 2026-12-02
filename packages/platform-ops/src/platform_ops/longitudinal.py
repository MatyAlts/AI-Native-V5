"""Análisis longitudinal de la progresión N4 por estudiante.

La hipótesis central de la tesis es que, a lo largo del cuatrimestre,
los estudiantes deberían mover su apropiación desde "delegación pasiva"
o "apropiación superficial" hacia "apropiación reflexiva". Este módulo
provee las métricas para verificarlo empíricamente.

Dos niveles de análisis:

  1. **Por estudiante**: serie temporal de clasificaciones ordenadas por
     `classified_at`. Una trayectoria es "mejorando" si el último tercio
     de episodios tiene mayor fracción de apropiacion_reflexiva que el
     primer tercio.

  2. **Por cohorte**: agregación de las trayectorias de todos los
     estudiantes de una comisión, con un indicador de "net progression"
     (% de estudiantes mejorando − % empeorando).

El análisis se hace a partir del mismo data_source que ya consume el
AcademicExporter (desacoplado de la DB, testeable).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

AppropriationValue = Literal[
    "delegacion_pasiva", "apropiacion_superficial", "apropiacion_reflexiva"
]

# Ordinal scores para comparar progresión (mayor = mejor). SOLO el continuo
# superficial↔reflexiva tiene ordinal. Etiquetas oficiales ortogonales al
# continuo (ej. `autonomo` = trabajo sin tutor) NO están acá: los consumidores
# del slope/tercil las SALTEAN (no asumir que toda etiqueta tiene ordinal).
#
# B2b (6.3, explícito 2026-09-27): `sin_clasificar` TAMPOCO tiene posición
# acá, y la exclusión es deliberada, no un olvido. No es un punto del
# continuo — es la ausencia de medición (el árbol corrió y no pudo decidir
# un eje). Misma disciplina con la que `cii_longitudinal.py` excluye TPs
# huérfanas del cálculo longitudinal: ambas exclusiones tratan la falta de
# dato como falta de dato, no como un cero silencioso en la escala ordinal.
# El resultado ya era correcto por el membership check (`in
# APPROPRIATION_ORDINAL`) de cada consumidor de abajo — este comentario deja
# escrito el porqué, que antes era implícito.
APPROPRIATION_ORDINAL: dict[str, int] = {
    "delegacion_pasiva": 0,
    "apropiacion_superficial": 1,
    "apropiacion_reflexiva": 2,
}

# Subgrupo que emite la regla de sobreuso (`dependiente_sobreuso` en
# apps/classifier-service/.../services/subgrupo.py). Mantener sincronizado.
SUBGRUPO_SOBREUSO = "dependiente_sobreuso"


def subgrupo_key_de(features: object) -> str | None:
    """`features['subgrupo']['key']` de una clasificación, o None si falta.

    Defensivo: clasificaciones viejas no tienen subgrupo y `features` es JSONB
    libre, así que cualquier forma inesperada devuelve None (= como hoy).
    """
    if not isinstance(features, dict):
        return None
    subgrupo = features.get("subgrupo")
    if not isinstance(subgrupo, dict):
        return None
    key = subgrupo.get("key")
    return key if isinstance(key, str) else None


def pasiva_por_sobreuso(appropriation: str | None, features: object) -> bool:
    """True si la pasiva vino SOLO de la regla de sobreuso y nadie la confirmó
    (change `sobreuso-no-es-delegacion`, P1 del plan CIbSE 2027; HU-007).

    Es el ÚNICO lugar donde vive esta regla: datasources, API y frontends usan
    el booleano que devuelve, no la recalculan. Exige las cuatro condiciones:

    - `appropriation == "delegacion_pasiva"` (si una revisión humana cambió la
      etiqueta, el subgrupo viejo no la pisa);
    - `features.subgrupo.key == "dependiente_sobreuso"`;
    - sin `features.revision_humana`: `services/review.py` copia `features` al
      anular, así que un docente que confirmó la pasiva conserva el subgrupo;
    - sin `features.regimen_llm.estado == "ok"`: si el juez del eje fino
      gobernó, la pasiva la decidió él, no la regla de frecuencia.

    Defensiva: `features` es JSONB libre; cualquier forma inesperada devuelve
    False (= se ve como delegación, como antes del change). La etiqueta
    persistida no se toca: esto decide solo presentación y progreso.
    """
    if appropriation != "delegacion_pasiva" or not isinstance(features, dict):
        return False
    if subgrupo_key_de(features) != SUBGRUPO_SOBREUSO:
        return False
    if features.get("revision_humana"):
        return False
    regimen = features.get("regimen_llm")
    return not (isinstance(regimen, dict) and regimen.get("estado") == "ok")


def sin_veredicto(features: object) -> bool:
    """True si el juez no decidió y ningún docente lo revisó (HU-068).

    Es el ÚNICO lugar de la regla, como `pasiva_por_sobreuso`: datasources,
    API y frontends usan el booleano que devuelve, no la recalculan. Exige:

    - `features.needs_review` verdadero (el juez marcó el episodio para
      revisión: inconsistente, abstención o error);
    - sin `features.revision_humana`: `services/review.py` copia `features` al
      anular, así que una revisión ya registrada conserva `needs_review` y no
      por eso deja de tener veredicto.

    En ese caso la etiqueta persistida es la del proxy conductual, no un
    veredicto: la UI dice «sin veredicto» en vez de mostrarla como definitiva.
    La etiqueta no se toca. Defensiva: `features` es JSONB libre; cualquier
    forma inesperada devuelve False.
    """
    if not isinstance(features, dict):
        return False
    return features.get("needs_review") is True and not features.get("revision_humana")


def ordinal_progreso(appropriation: str | None, pasiva_por_sobreuso: bool = False) -> int | None:
    """Posición en la escala ordinal de progreso, o None si no participa.

    No participan: `autonomo` y `sin_clasificar` (fuera de APPROPRIATION_ORDINAL)
    y la pasiva por sobreuso (A1 del plan CIbSE 2027): el estudio de 150
    episodios mostró que esa regla mide frecuencia de consultas, no delegación,
    así que contarla como 0 haría aparecer "empeorando" a quien consultó mucho.
    `pasiva_por_sobreuso` es el booleano ya calculado por la función homónima;
    acá no se vuelve a decidir.
    """
    if appropriation is None or appropriation not in APPROPRIATION_ORDINAL:
        return None
    if pasiva_por_sobreuso:
        return None
    return APPROPRIATION_ORDINAL[appropriation]


@dataclass
class ClassificationPoint:
    """Un punto en la serie temporal de un estudiante."""

    episode_id: UUID
    classified_at: datetime
    appropriation: str
    # Opcional: coherencias individuales para análisis más fino
    ct_summary: float | None = None
    ccd_mean: float | None = None
    ccd_orphan_ratio: float | None = None
    cii_stability: float | None = None
    cii_evolution: float | None = None
    # `features.subgrupo.key` de la clasificación (aditivo, puede faltar).
    subgrupo_key: str | None = None
    # Calculado por `pasiva_por_sobreuso()` en el datasource; si falta, False.
    pasiva_por_sobreuso: bool = False


@dataclass
class StudentTrajectory:
    """Trayectoria longitudinal de un estudiante."""

    student_pseudonym: str  # UUID del estudiante (string). Solo se anonimiza en `academic_export`.
    points: list[ClassificationPoint] = field(default_factory=list)

    @property
    def n_episodes(self) -> int:
        return len(self.points)

    @property
    def first_classification(self) -> str | None:
        return self.points[0].appropriation if self.points else None

    @property
    def last_classification(self) -> str | None:
        return self.points[-1].appropriation if self.points else None

    def tercile_means(self) -> tuple[float, float, float] | None:
        """Devuelve (media_primer_tercio, medio, último_tercio) en escala ordinal.

        Con al menos 3 episodios con ordinal; si hay menos, devuelve None.
        Los episodios con etiqueta ortogonal (sin ordinal, ej. `autonomo`) se
        saltean — no participan del continuo longitudinal.
        """
        scores = [
            o
            for p in self.points
            if (o := ordinal_progreso(p.appropriation, p.pasiva_por_sobreuso)) is not None
        ]
        if len(scores) < 3:
            return None
        n = len(scores)
        size = n // 3
        first = scores[:size]
        last = scores[-size:]
        # Tercio medio: puede solaparse si n no divide en 3
        mid_start = size
        mid_end = n - size
        mid = scores[mid_start:mid_end] if mid_end > mid_start else scores[size : size + 1]
        return (
            sum(first) / len(first),
            sum(mid) / len(mid),
            sum(last) / len(last),
        )

    def progression_label(self) -> str:
        """Clasifica la trayectoria global:
        - 'mejorando'   si el último tercio es mayor que el primero
        - 'estable'     si son iguales
        - 'empeorando'  si baja
        - 'insuficiente' si hay menos de 3 episodios
        """
        terciles = self.tercile_means()
        if terciles is None:
            return "insuficiente"
        first, _mid, last = terciles
        # Margen de 0.25 para tolerar ruido dentro de una misma categoría
        if last - first > 0.25:
            return "mejorando"
        if first - last > 0.25:
            return "empeorando"
        return "estable"

    def max_appropriation_reached(self) -> str | None:
        """La clasificación máxima (en el continuo ordinal) alcanzada en algún
        punto. Episodios con etiqueta ortogonal (sin ordinal, ej. `autonomo`) se
        saltean; si NINGÚN punto tiene ordinal, devuelve None."""
        ordinals = [
            o
            for p in self.points
            if (o := ordinal_progreso(p.appropriation, p.pasiva_por_sobreuso)) is not None
        ]
        if not ordinals:
            return None
        max_ordinal = max(ordinals)
        for a, o in APPROPRIATION_ORDINAL.items():
            if o == max_ordinal:
                return a
        return None


@dataclass
class CohortProgression:
    """Resumen de progresiones en una cohorte."""

    comision_id: UUID
    n_students: int
    n_students_with_enough_data: int  # >= 3 episodios
    mejorando: int = 0
    estable: int = 0
    empeorando: int = 0
    insuficiente: int = 0

    @property
    def net_progression_ratio(self) -> float:
        """(mejorando - empeorando) / students_with_enough_data.

        Rango [-1, 1]. Positivo indica cohorte mejorando netamente.
        """
        if self.n_students_with_enough_data == 0:
            return 0.0
        return (self.mejorando - self.empeorando) / self.n_students_with_enough_data


class _DataSource(Protocol):
    """Interface mínima — `Protocol`, no clase base.

    Es structural a propósito: ningún data source real hereda de esta clase. El
    `RealLongitudinalDataSource` de producción y los adapters de los tests son
    todos duck-typed, así que declararla como clase común obligaba a un
    `# type: ignore[arg-type]` en cada call site aguas arriba.

    Declara `language` porque `build_trajectories` lo reenvía cuando viene
    seteado. Los data sources anteriores a `multi-language-research-integrity`
    no conocen el kwarg y siguen funcionando en runtime mientras nadie pida
    filtro — ese soporte es deliberado pero NO se puede expresar en un Protocol,
    y por eso no está declarado acá. Cubierto por
    `packages/platform-ops/tests/test_longitudinal_language_kwarg.py`.
    """

    async def list_classifications_grouped_by_student(
        self,
        comision_id: UUID,
        language: str | None = None,
    ) -> dict[str, list[dict]]:
        """Devuelve {student_pseudonym: [classification_dict, ...]} ordenados por classified_at."""
        ...


async def build_trajectories(
    data_source: _DataSource,
    comision_id: UUID,
    language: str | None = None,
) -> list[StudentTrajectory]:
    """Construye trayectorias de todos los estudiantes de una comisión.

    `language` (opcional, multi-language-research-integrity sección 4.8):
    reenviado al data source SOLO si viene seteado — así los data sources
    (mocks de test incluidos) que no conocen el kwarg `language` siguen
    funcionando sin filtro, preservando el comportamiento actual (sección
    4.10) sin tener que actualizar cada duck-typed implementation.
    """
    if language is not None:
        grouped = await data_source.list_classifications_grouped_by_student(
            comision_id, language=language
        )
    else:
        grouped = await data_source.list_classifications_grouped_by_student(comision_id)
    trajectories: list[StudentTrajectory] = []

    for student_pseudonym, raw_list in grouped.items():
        points: list[ClassificationPoint] = []
        for row in raw_list:
            points.append(
                ClassificationPoint(
                    episode_id=UUID(row["episode_id"])
                    if isinstance(row["episode_id"], str)
                    else row["episode_id"],
                    classified_at=(
                        row["classified_at"]
                        if isinstance(row["classified_at"], datetime)
                        else datetime.fromisoformat(row["classified_at"].replace("Z", "+00:00"))
                    ),
                    appropriation=row["appropriation"],
                    ct_summary=row.get("ct_summary"),
                    ccd_mean=row.get("ccd_mean"),
                    ccd_orphan_ratio=row.get("ccd_orphan_ratio"),
                    cii_stability=row.get("cii_stability"),
                    cii_evolution=row.get("cii_evolution"),
                    subgrupo_key=row.get("subgrupo_key"),
                    pasiva_por_sobreuso=bool(row.get("pasiva_por_sobreuso", False)),
                )
            )
        # Sort defensivo por si el data source no garantiza orden
        points.sort(key=lambda p: p.classified_at)
        trajectories.append(StudentTrajectory(student_pseudonym=student_pseudonym, points=points))

    return trajectories


def summarize_cohort(comision_id: UUID, trajectories: list[StudentTrajectory]) -> CohortProgression:
    """Agrega las trayectorias en un resumen por cohorte."""
    summary = CohortProgression(
        comision_id=comision_id,
        n_students=len(trajectories),
        n_students_with_enough_data=sum(1 for t in trajectories if t.n_episodes >= 3),
    )
    for t in trajectories:
        label = t.progression_label()
        if label == "mejorando":
            summary.mejorando += 1
        elif label == "empeorando":
            summary.empeorando += 1
        elif label == "estable":
            summary.estable += 1
        else:
            summary.insuficiente += 1
    return summary


__all__ = [
    "APPROPRIATION_ORDINAL",
    "SUBGRUPO_SOBREUSO",
    "ClassificationPoint",
    "CohortProgression",
    "StudentTrajectory",
    "build_trajectories",
    "ordinal_progreso",
    "pasiva_por_sobreuso",
    "subgrupo_key_de",
    "summarize_cohort",
]
