# Spec Delta

## Purpose

Lets a docente see that another docente has the same entrega open for grading, so two people do not grade it at the same time. It is an advisory indicator only: it never blocks reading or grading.

## ADDED Requirements

### Requirement: Docente announces they are grading an entrega
`PUT /api/v1/entregas/{id}/presencia` SHALL record that the caller has the entrega open for grading, stamped with the server time. Only callers allowed to grade that entrega SHALL be accepted. Repeating the call SHALL refresh the same record, not create another.

#### Scenario: Teacher opens an entrega
- **WHEN** a teacher of the entrega's comision calls `PUT /api/v1/entregas/{id}/presencia`
- **THEN** the API returns 200 and the teacher is recorded as present on that entrega

#### Scenario: Caller outside the comision
- **WHEN** a user who cannot see the entrega's comision calls `PUT /api/v1/entregas/{id}/presencia`
- **THEN** the API rejects it the same way it rejects grading that entrega, and nothing is recorded

### Requirement: Presence response lists the other active docentes
The response of `PUT /presencia` SHALL list the other docentes present on that entrega, each with `email` and `desde` (when they first announced in the current stretch). A docente SHALL count as present only while their last announcement is at most 90 seconds old. The caller SHALL NOT appear in the list.

#### Scenario: Another teacher is grading
- **GIVEN** teacher A announced presence on an entrega 20 seconds ago
- **WHEN** teacher B calls `PUT /presencia` on the same entrega
- **THEN** the response lists A's email and not B's

#### Scenario: Presence expires on its own
- **GIVEN** teacher A's last announcement on an entrega is 2 minutes old
- **WHEN** teacher B calls `PUT /presencia` on the same entrega
- **THEN** the response does not list A

#### Scenario: Presence is isolated by tenant
- **WHEN** a teacher of tenant B calls `PUT /presencia`
- **THEN** no presence records of tenant A are visible or counted

### Requirement: Docente announces they left
`DELETE /api/v1/entregas/{id}/presencia` SHALL remove the caller's presence on that entrega and SHALL return 204 even when there was none.

#### Scenario: Teacher closes the entrega
- **GIVEN** teacher A is present on an entrega
- **WHEN** A calls `DELETE /api/v1/entregas/{id}/presencia`
- **THEN** the next `PUT /presencia` by teacher B does not list A

### Requirement: Grading view shows who else is grading
While a teacher has an entrega open in the web-teacher grading form, the form SHALL announce presence when it opens and every 30 seconds, and SHALL announce leaving when it closes. When the response lists other docentes, the form SHALL show a notice naming them by email. The notice SHALL NOT disable any action.

#### Scenario: Two teachers open the same entrega
- **GIVEN** teacher A has an entrega open in the grading form
- **WHEN** teacher B opens the same entrega
- **THEN** B sees a notice saying A's email is grading it
- **AND** B can still grade

#### Scenario: Notice disappears after the other teacher leaves
- **GIVEN** teacher B sees the notice for teacher A
- **WHEN** A closes the entrega or stops announcing for more than 90 seconds
- **THEN** the notice disappears from B's form within the next announcement cycle
