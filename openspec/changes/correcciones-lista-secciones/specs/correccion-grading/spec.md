# Spec Delta — correccion-grading

## MODIFIED Requirements

### Requirement: Grading view in web-teacher
The web-teacher SHALL include a "Correcciones" section accessible from the sidebar. It SHALL display the entregas of the selected comision grouped in four sections by what the teacher has to do, with drill-down to a grading form showing the rubrica criteria, score inputs per criterion, and a general feedback textarea.

#### Scenario: Teacher navigates to grading view
- **WHEN** a teacher clicks "Correcciones" in the sidebar
- **THEN** the entregas of the selected comision are displayed in four sections, in this order: "Pendiente a corregir" (`submitted`), "Correcciones devueltas para mejoras" (`returned`), "Corregido" (`graded`) and "Trabajos en proceso" (`draft`)
- **AND** each row shows the student, the TP code and title, and the detail of its section

#### Scenario: Teacher opens grading form
- **WHEN** a teacher clicks on a submitted entrega
- **THEN** a grading form appears with: rubrica criteria from the TP, score input per criterion, feedback textarea, and "Calificar" button

## ADDED Requirements

### Requirement: Totales por estado de las entregas visibles
`GET /api/v1/entregas/conteos?comision_id=<uuid>[&tarea_practica_id=<uuid>]` SHALL devolver cuántas entregas hay en cada estado (`draft`, `submitted`, `graded`, `returned`) y cuántas de las `submitted` son re-entregas. Cada número SHALL ser igual a la cantidad total de entregas que `GET /api/v1/entregas` devuelve al pedir ese estado con los mismos filtros, recorriendo todas sus páginas.

#### Scenario: Totales de una comisión del docente
- **GIVEN** un docente asignado a la comisión C, que tiene 3 entregas `draft`, 7 `submitted` (2 de ellas re-entregas), 22 `graded` y 3 `returned`
- **WHEN** pide `GET /api/v1/entregas/conteos?comision_id=C`
- **THEN** recibe `{draft: 3, submitted: 7, graded: 22, returned: 3, reentregas: 2}`

#### Scenario: Los totales respetan el filtro por TP
- **GIVEN** la comisión C con entregas de los TPs T1 y T2
- **WHEN** el docente pide `GET /api/v1/entregas/conteos?comision_id=C&tarea_practica_id=T1`
- **THEN** cada total cuenta sólo las entregas de T1

#### Scenario: Una comisión ajena no revela nada
- **GIVEN** un docente sin asignación en la comisión X
- **WHEN** pide `GET /api/v1/entregas/conteos?comision_id=X`
- **THEN** recibe todos los totales en 0, igual que el listado le devuelve una lista vacía

#### Scenario: Las entregas borradas no cuentan
- **GIVEN** una entrega con `deleted_at` no nulo
- **WHEN** el docente pide los totales de su comisión
- **THEN** esa entrega no suma en ningún estado

### Requirement: Texto de ayuda por sección
Cada sección de la lista de Correcciones SHALL mostrar, siempre visible bajo su título, un texto corto que le dice al docente si tiene que hacer algo en ella.

#### Scenario: Textos de las cuatro secciones
- **WHEN** el docente abre Correcciones
- **THEN** "Pendiente a corregir" dice que el alumno ya entregó y espera la nota, que las re-entregas están marcadas y que el orden es de la más vieja a la más nueva
- **AND** "Correcciones devueltas para mejoras" dice que no hay nada que hacer, y que cuando el alumno vuelva a entregar el trabajo pasa a Pendiente a corregir y hay que corregirlo de nuevo
- **AND** "Corregido" dice que el alumno ya ve la nota y que no hay nada pendiente
- **AND** "Trabajos en proceso" dice que el alumno todavía no entregó y que no hay nada que corregir

### Requirement: Totales reales en la lista de Correcciones
La lista de Correcciones SHALL mostrar en cada sección, y en el resumen de arriba, el total que devuelve el endpoint de totales, y no la cantidad de filas cargadas en pantalla.

#### Scenario: Más entregas que las cargadas
- **GIVEN** una comisión con 60 entregas `graded`, de las que la pantalla cargó 5
- **WHEN** el docente mira la sección "Corregido"
- **THEN** el total dice 60
- **AND** la sección ofrece cargar las 55 restantes

#### Scenario: Los totales no dependen de la sección abierta
- **WHEN** el docente abre o cierra cualquier sección
- **THEN** los cuatro totales no cambian

### Requirement: Filtro por trabajo práctico en Correcciones
La lista de Correcciones SHALL ofrecer un selector de trabajo práctico, con "Todos los TPs" por defecto. Al elegir un TP, las cuatro secciones, sus totales y la cola de "Corregir en lote" SHALL contar sólo las entregas de ese TP.

#### Scenario: Elegir un TP
- **WHEN** el docente elige "TP-04" en el selector
- **THEN** las cuatro secciones muestran sólo entregas de TP-04
- **AND** los totales y el número de "Corregir en lote" cuentan sólo TP-04
- **AND** un texto indica que se está viendo sólo TP-04, con una acción para volver a todos los TPs

#### Scenario: Sección sin entregas para el TP elegido
- **WHEN** el TP elegido no tiene entregas en una sección
- **THEN** la sección sigue visible, con total 0 y el texto "No hay trabajos de este TP en esta sección"

### Requirement: Contenido de cada sección
Cada fila SHALL mostrar el dato que el docente necesita en su sección: en Pendiente a corregir, la fecha de entrega y la marca de re-entrega; en Devueltas, qué ejercicios se pidió rehacer y la nota anterior; en Corregido, la nota; en Trabajos en proceso, cuántos ejercicios lleva completados del total.

#### Scenario: Pendientes de la más vieja a la más nueva
- **GIVEN** tres entregas `submitted` entregadas el 26/11, el 29/11 y el 30/11
- **WHEN** el docente abre "Pendiente a corregir"
- **THEN** aparecen en ese orden

#### Scenario: Re-entrega marcada
- **GIVEN** una entrega `submitted` que ya tenía calificación con nota 5, y en la que el alumno rehizo los ejercicios 2 y 4
- **WHEN** el docente mira su fila en "Pendiente a corregir"
- **THEN** la fila dice "Re-entrega · antes 5" y que rehízo los ejercicios 2 y 4

#### Scenario: Avance de un trabajo en proceso
- **GIVEN** una entrega `draft` de un TP de 5 ejercicios, con 3 marcados como completados
- **WHEN** el docente abre "Trabajos en proceso"
- **THEN** la fila dice "3 de 5 ejercicios hechos"

### Requirement: Secciones abiertas y cerradas
"Pendiente a corregir" y "Correcciones devueltas para mejoras" SHALL arrancar abiertas, y "Corregido" y "Trabajos en proceso" SHALL arrancar cerradas. Cada sección SHALL poder abrirse y cerrarse con el teclado.

#### Scenario: Estado inicial
- **WHEN** el docente abre Correcciones
- **THEN** ve las filas de Pendientes y de Devueltas
- **AND** de Corregido y de Trabajos en proceso ve sólo el título, el total y el texto de ayuda

#### Scenario: Ir a una sección desde el resumen
- **WHEN** el docente toca el total de "Corregido" en el resumen de arriba
- **THEN** la sección "Corregido" se abre y la página se desplaza hasta ella

### Requirement: Corregir en lote desde Pendientes
El botón "Corregir en lote" SHALL estar en el encabezado de "Pendiente a corregir". Su cola SHALL ser la de las entregas pendientes que respetan el TP y la búsqueda elegidos, de la más vieja a la más nueva.

#### Scenario: Sin pendientes
- **WHEN** no hay entregas pendientes para el filtro actual
- **THEN** el botón "Corregir en lote" no se muestra
