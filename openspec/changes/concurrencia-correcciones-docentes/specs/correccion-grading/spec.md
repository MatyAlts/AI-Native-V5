# Spec Delta

## ADDED Requirements

### Requirement: Calificacion carries a version and the grader's email
Each calificacion SHALL expose an integer `version` and the `graded_by_email` of the docente who last wrote it. `version` SHALL be 1 when the calificacion is created and SHALL increase by one on every successful re-calificacion. `graded_by_email` SHALL be set on create and on every re-calificacion; calificaciones written before this change MAY have it empty.

#### Scenario: New calificacion starts at version 1
- **WHEN** a teacher grades an entrega with `POST /api/v1/entregas/{id}/calificar`
- **THEN** the returned calificacion has `version=1` and `graded_by_email` equal to the caller's email

#### Scenario: Re-calificacion bumps the version
- **WHEN** a teacher re-grades a calificacion that has `version=3` with `PATCH /api/v1/entregas/{id}/calificacion`
- **THEN** the returned calificacion has `version=4` and `graded_by_email` equal to the caller's email

#### Scenario: Legacy calificacion without email
- **GIVEN** a calificacion created before this change
- **WHEN** a teacher reads it with `GET /api/v1/entregas/{id}/calificacion`
- **THEN** it is returned with `version=1` and `graded_by_email` empty

### Requirement: Re-calificacion rejects a stale version
`PATCH /api/v1/entregas/{id}/calificacion` SHALL accept an optional `expected_version`. When present and different from the current `version`, the API SHALL return 409 without changing the calificacion. The 409 body SHALL include `code="calificacion_modificada"`, a readable `message` and the current calificacion (`nota_final`, `version`, `graded_by_email`, `graded_at`, `updated_at`).

#### Scenario: Matching version is applied
- **WHEN** a teacher sends `PATCH /calificacion` with `expected_version` equal to the current version
- **THEN** the change is applied and the version increases by one

#### Scenario: Another teacher graded in between
- **GIVEN** teachers A and B both loaded a calificacion at `version=1`
- **AND** teacher A re-graded it, leaving it at `version=2` with `nota_final=7`
- **WHEN** teacher B sends `PATCH /calificacion` with `expected_version=1` and `nota_final=4`
- **THEN** the API returns 409 with `code="calificacion_modificada"` and the current calificacion with `nota_final=7`, `version=2` and A's email
- **AND** the stored `nota_final` is still 7

#### Scenario: Client that does not send a version keeps current behavior
- **WHEN** a client sends `PATCH /calificacion` without `expected_version`
- **THEN** the change is applied as before this change and the version increases by one

### Requirement: Duplicate grading returns the existing calificacion
When `POST /api/v1/entregas/{id}/calificar` is rejected with 409 because a calificacion already exists, the 409 body SHALL include `code="calificacion_existente"`, a readable `message` and the existing calificacion with the same fields as the stale-version conflict.

#### Scenario: Second teacher grades an already graded entrega
- **GIVEN** teacher A graded an entrega with `nota_final=7`
- **WHEN** teacher B calls `POST /calificar` on the same entrega
- **THEN** the API returns 409 with `code="calificacion_existente"` and the calificacion with `nota_final=7` and A's email

### Requirement: Grading view never overwrites another teacher's grade silently
The web-teacher grading form SHALL NOT replace a calificacion written by someone else after the teacher opened the form without telling the teacher. On a conflict it SHALL show who graded, the grade and when, and offer to replace it or keep the existing one. A calificacion older than the entrega's last submission is a stale grade from a re-entrega and SHALL be updated without asking.

#### Scenario: Conflict on first grading
- **GIVEN** teacher B has the grading form open for an entrega
- **AND** teacher A graded it after its last submission
- **WHEN** teacher B clicks "Calificar"
- **THEN** the form shows that A already graded it, with A's grade and time, and does not save B's grade
- **AND** B can choose to replace it, which saves B's grade, or to keep A's grade

#### Scenario: Conflict on re-calificacion
- **GIVEN** teacher B opened a graded entrega to edit its grade
- **AND** teacher A changed that grade afterwards
- **WHEN** teacher B saves the new grade
- **THEN** the form shows A's current grade and asks before replacing it

#### Scenario: Stale grade from a re-entrega is updated silently
- **GIVEN** an entrega that was graded, returned and re-submitted
- **AND** the form did not know about the previous calificacion
- **WHEN** the teacher clicks "Calificar" and the API answers 409 with a calificacion older than the last submission
- **THEN** the form updates that calificacion with the new grade without showing a conflict
