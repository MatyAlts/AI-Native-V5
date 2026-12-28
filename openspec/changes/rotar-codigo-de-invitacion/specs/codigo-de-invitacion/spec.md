## ADDED Requirements

### Requirement: Rotar el código de invitación
El staff de una comisión y la supervisión SHALL poder reemplazar el código de invitación de esa comisión por uno nuevo. El código anterior MUST dejar de servir para inscribirse desde ese momento.

#### Scenario: El docente de la comisión genera un código nuevo
- **WHEN** un docente que es staff de la comisión confirma «Generar código nuevo»
- **THEN** la comisión pasa a tener un código distinto, la tarjeta lo muestra, y el código anterior responde «código inválido» al canjearlo

#### Scenario: Una cuenta que no es staff de la comisión
- **WHEN** una cuenta que no es staff de esa comisión ni supervisión pide rotar el código
- **THEN** recibe 403 y el código no cambia

#### Scenario: Los inscriptos no se ven afectados
- **WHEN** se rota el código de una comisión
- **THEN** las inscripciones existentes siguen igual

### Requirement: La rotación pide confirmación y queda auditada
El panel MUST pedir confirmación antes de rotar, diciendo que el código actual deja de servir. La rotación MUST quedar en el registro de auditoría sin incluir el código anterior ni el nuevo.

#### Scenario: Cancelar la confirmación
- **WHEN** el docente abre la confirmación y elige «Cancelar»
- **THEN** no se hace ningún pedido y el código sigue siendo el mismo
