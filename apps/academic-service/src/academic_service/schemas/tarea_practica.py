"""Schemas para Tarea Práctica (TP).

ADR-047: los ejercicios dejaron de vivir embebidos como JSONB. Ahora
son entidad de primera clase (`Ejercicio`) asociada a TPs via la tabla
intermedia `tp_ejercicios`. Los schemas de composición viven en
`packages/contracts/.../academic/ejercicio.py` (`TpEjercicioCreate`,
`TpEjercicioRead`).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from platform_contracts.academic import DEFAULT_LANGUAGE, Language, validar_casos_pseint
from pydantic import BaseModel, ConfigDict, Field, model_validator

# Tipos de test case admitidos. Espeja el `Literal` de
# `platform_contracts.academic.TestCaseSchema.type`, que es el contrato tipado
# del ejercicio. Acá se replica a mano porque `TareaPractica.test_cases` sigue
# siendo `list[dict[str, Any]]` suelto y NO reusa `TestCaseSchema` — unificar los
# dos caminos de tipado es un refactor con radio propio, fuera de esta change.
_TEST_CASE_TYPES = frozenset({"stdin_stdout", "pytest_assert", "junit_assert"})


def _validar_tipos_de_test_case(test_cases: list[dict[str, Any]]) -> None:
    """Rechaza tipos de test case desconocidos.

    Se aplica SOLO en los schemas de escritura (Create/Update), nunca en el de
    lectura. `TareaPracticaOut` hereda de `TareaPracticaBase`, asi que un
    validator puesto ahi correria tambien al serializar desde la DB: una TP
    historica con un `type` inesperado pasaria de leerse bien a devolver 500.
    Validar la entrada no puede romper la salida.
    """
    for i, tc in enumerate(test_cases):
        tipo = tc.get("type")
        if tipo is not None and tipo not in _TEST_CASE_TYPES:
            admitidos = ", ".join(sorted(_TEST_CASE_TYPES))
            raise ValueError(
                f"test_cases[{i}].type = '{tipo}' no es un tipo valido (admitidos: {admitidos})"
            )


class TareaPracticaBase(BaseModel):
    codigo: str = Field(min_length=1, max_length=20)
    titulo: str = Field(min_length=2, max_length=200)
    enunciado: str = Field(min_length=1)
    inicial_codigo: str | None = Field(default=None, max_length=5000)
    fecha_inicio: datetime | None = None
    fecha_fin: datetime | None = None
    peso: Decimal = Field(default=Decimal("1.0"), ge=0, le=1)
    rubrica: dict[str, Any] | None = None
    # ADR-034 (Sec 9): test cases ejecutables. Cada elemento:
    # {id, name, type, code, expected, is_public, weight}.
    test_cases: list[dict[str, Any]] = Field(default_factory=list)
    # El docente decide si el alumno puede pausar/retomar episodios de esta TP
    # (botón "Seguir después"). True por default (retrocompat ADR-025/055).
    permite_pausa: bool = True
    # Lenguaje de la TP. Debe coincidir con el de todos sus ejercicios de banco
    # (se valida al agregar cada uno y al publicar). El default preserva la
    # semántica de las 31 TPs existentes, todas Python.
    language: Language = DEFAULT_LANGUAGE

    @model_validator(mode="after")
    def check_dates(self) -> TareaPracticaBase:
        if (
            self.fecha_inicio is not None
            and self.fecha_fin is not None
            and self.fecha_fin <= self.fecha_inicio
        ):
            raise ValueError("fecha_fin debe ser posterior a fecha_inicio")
        return self


class TareaPracticaCreate(TareaPracticaBase):
    comision_id: UUID
    # ADR-036 (Sec 11): TRUE si el wizard TP-gen IA fue el origen.
    created_via_ai: bool = False
    # ADR-041: Unidad temática opcional al crear la TP.
    unidad_id: UUID | None = None
    # Trazabilidad: si el TP nació inspirado por un brief (plantilla) lo
    # referenciamos para auditoría. NO copia campos — el TP es independiente.
    template_id: UUID | None = None

    @model_validator(mode="after")
    def check_test_case_types(self) -> TareaPracticaCreate:
        _validar_tipos_de_test_case(self.test_cases)
        # HU-058: una TP PSeInt solo acepta casos de entrada y salida.
        validar_casos_pseint(self.language, self.test_cases)
        return self


class TareaPracticaUpdate(BaseModel):
    # BUG-02: el TS manda `codigo` en el PATCH del form de TP, pero este schema
    # no lo declaraba — sin `extra="forbid"`, Pydantic lo ignoraba en silencio
    # (PATCH 200 OK, codigo intacto, sin error visible). Misma validación que
    # `TareaPracticaBase.codigo`. No entra en `_MUTABLE_REGARDLESS_OF_ESTADO`
    # (tarea_practica_service.py): es contenido versionado, editable sólo en
    # draft — el gate de inmutabilidad existente ya lo cubre.
    codigo: str | None = Field(default=None, min_length=1, max_length=20)
    titulo: str | None = Field(default=None, min_length=2, max_length=200)
    enunciado: str | None = Field(default=None, min_length=1)
    inicial_codigo: str | None = Field(default=None, max_length=5000)
    fecha_inicio: datetime | None = None
    fecha_fin: datetime | None = None
    peso: Decimal | None = Field(default=None, ge=0, le=1)
    rubrica: dict[str, Any] | None = None
    test_cases: list[dict[str, Any]] | None = None
    # ADR-041: asignación opcional a Unidad temática. null = quitar de la Unidad.
    unidad_id: UUID | None = None
    # Editable incluso en TPs published (decisión operativa, no contenido).
    permite_pausa: bool | None = None
    language: Language | None = None

    @model_validator(mode="after")
    def check_test_case_types(self) -> TareaPracticaUpdate:
        if self.test_cases is not None:
            _validar_tipos_de_test_case(self.test_cases)
        # HU-058: PATCH parcial, solo se cruza si vienen los dos campos. Si viene
        # uno solo, lo cruza `TareaPracticaService.update` contra lo guardado.
        validar_casos_pseint(self.language, self.test_cases)
        return self


class TareaPracticaOut(TareaPracticaBase):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    comision_id: UUID
    estado: Literal["draft", "published", "archived"]
    version: int
    parent_tarea_id: UUID | None = None
    template_id: UUID | None = None
    has_drift: bool = False
    created_via_ai: bool = False
    # ADR-041: Unidad temática asignada (None = "Sin unidad").
    unidad_id: UUID | None = None
    created_by: UUID
    created_at: datetime
    deleted_at: datetime | None = None


class TareaPracticaVersionRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    estado: Literal["draft", "published", "archived"]
    titulo: str
    created_at: datetime
    is_current: bool
