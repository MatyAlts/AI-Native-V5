# Spec Delta — correccion-asistida-por-entrega

## ADDED Requirements

### Requirement: Corregir todos los ejercicios de una entrega con una confirmación
El formulario de corrección del web-teacher SHALL ofrecer "Corregir todo con IA". Al apretarlo SHALL pedir la vista previa de cada ejercicio de la entrega (`confirmado: false`, que no gasta cuota) y mostrar **una** vista previa consolidada, sin disparar ninguna corrección. Recién con "Confirmar" SHALL enviar un pedido `confirmado: true` por cada ejercicio que se corrige.

#### Scenario: Vista previa consolidada antes de gastar
- **GIVEN** una entrega con 4 ejercicios: el 1 ya corregido con el mismo código, el 3 sin código, y el 2 y el 4 sin corregir
- **WHEN** el docente aprieta "Corregir todo con IA"
- **THEN** ve una sola vista previa: el 2 y el 4 se corrigen, el 1 "ya corregido, se omite" y el 3 "no se puede corregir" con el motivo del servidor
- **AND** la vista previa dice que se gastan 2 correcciones y cuántas le quedan hoy
- **AND** todavía no se envió ningún pedido con `confirmado: true`

#### Scenario: Confirmar dispara sólo los que se corrigen
- **WHEN** el docente confirma esa vista previa
- **THEN** se envía exactamente un pedido `confirmado: true` para el ejercicio 2 y otro para el 4, y ninguno para el 1 ni para el 3

#### Scenario: La cuota no alcanza
- **GIVEN** 5 ejercicios para corregir y 2 correcciones disponibles en la cuota
- **WHEN** el docente abre la vista previa
- **THEN** el botón dice "Corregir los primeros 2" y confirmar corrige sólo los ejercicios 1 y 2, en ese orden

### Requirement: Nunca más de tres correcciones en vuelo por pestaña
El web-teacher SHALL tener como máximo 3 pedidos confirmados sin terminar (`pending` o `running`). El siguiente SHALL salir recién cuando alguno termina (`done` o `error`).

#### Scenario: Cinco ejercicios
- **WHEN** el docente confirma la corrección de 5 ejercicios
- **THEN** salen 3 pedidos, y el cuarto sale recién cuando uno de esos 3 pasa a `done` o `error`

### Requirement: Los resultados se ven sin desplegar los ejercicios
Mientras alguna corrección encolada de la entrega esté esperando para salir, `pending` o `running`, el formulario SHALL mostrar en el resumen de la IA el estado de cada ejercicio (en cola, corrigiendo, listo, falló) y SHALL actualizarlo sin que el docente despliegue ningún ejercicio. Cuando todas terminan, la nota sugerida SHALL aparecer en el resumen.

#### Scenario: El resumen se completa solo
- **GIVEN** el docente confirmó "Corregir todo" y no desplegó ningún ejercicio
- **WHEN** las correcciones terminan en el servidor
- **THEN** el resumen muestra cada ejercicio como listo y la nota sugerida, sin recargar

### Requirement: El lote corrige con IA una entrega por delante
"Corregir en lote" SHALL ofrecer "Corregir con IA cada entrega", apagado por defecto. Prenderlo SHALL mostrar antes el costo total de la cola: entregas, ejercicios y cuota restante. Con la opción prendida, el web-teacher SHALL corregir la entrega en pantalla y, cuando ésta no tenga ejercicios esperando para salir, la siguiente de la cola. **Nunca** SHALL haber trabajos encolados de más de dos entregas a la vez.

#### Scenario: Una entrega por delante
- **GIVEN** una cola de 10 entregas y la opción prendida
- **WHEN** el docente está en la entrega 1
- **THEN** sólo hay correcciones encoladas de las entregas 1 y 2, y las de la 2 salen recién cuando todas las de la 1 salieron

#### Scenario: Se acaba la cuota en medio del lote
- **WHEN** un pedido responde 429
- **THEN** la opción se apaga, se avisa "Se terminó tu cuota de correcciones de hoy" y no se envían más pedidos
