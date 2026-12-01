# Spec Delta — correccion-grading

## ADDED Requirements

### Requirement: Aviso al pedir corrección de un trabajo aprobado
El modal "Pedir corrección" del web-teacher SHALL mostrar un aviso cuando la nota de la entrega es de 6 o más sobre 10, y SHALL rotular la confirmación "Pedir corrección igual". El aviso SHALL NOT impedir la devolución. Con una nota menor que 6, o sin nota, el modal SHALL NOT mostrar el aviso.

#### Scenario: Nota aprobada
- **GIVEN** una entrega `graded` con nota 8
- **WHEN** el docente abre "Pedir corrección"
- **THEN** ve "Este trabajo está aprobado (nota 8)" y el botón "Pedir corrección igual"
- **AND** si elige un ejercicio y confirma, la entrega pasa a `returned` como siempre

#### Scenario: El 6 aprueba
- **GIVEN** una entrega con nota 6
- **WHEN** el docente abre "Pedir corrección"
- **THEN** ve el aviso

#### Scenario: Nota desaprobada
- **GIVEN** una entrega con nota 5.5
- **WHEN** el docente abre "Pedir corrección"
- **THEN** no hay aviso y el botón dice "Confirmar"
