# Spec Delta

## Purpose

Que el alumno pueda volver a mirar, en solo lectura, lo que hizo en sus episodios cerrados (consigna, código final y conversación con el tutor), también en los intentos anteriores a una reapertura, sin efectos sobre el CTR, el tutor ni la clasificación.

## ADDED Requirements

### Requirement: Vista de solo lectura de un episodio cerrado propio
El web-student SHALL ofrecer una vista de solo lectura de un episodio cerrado del propio alumno con tres partes: la consigna del ejercicio, el último código guardado y la conversación con el tutor en orden. La vista SHALL NOT ofrecer editor editable, chat, Ejecutar ni Probar.

#### Scenario: El alumno abre un episodio cerrado suyo
- **WHEN** el alumno abre la vista de lectura de un episodio propio en estado `closed`
- **THEN** ve la consigna del ejercicio, su último código y los mensajes del alumno y del tutor en el orden en que ocurrieron
- **AND** no hay campo para escribirle al tutor ni botones para ejecutar o probar

#### Scenario: Las etiquetas internas del tutor no se muestran
- **WHEN** un mensaje del tutor trae etiquetas internas del método (por ejemplo «(N3)» al principio)
- **THEN** la vista las quita al mostrar, igual que el chat del episodio

#### Scenario: Episodio todavía abierto
- **WHEN** el alumno pide la vista de lectura de un episodio propio que no está cerrado
- **THEN** la vista lo manda al episodio en curso en vez de mostrarlo en lectura

### Requirement: La lectura no tiene efectos
Abrir o recorrer la vista de lectura SHALL NOT emitir eventos al CTR, abrir ni reabrir episodios, cambiar la entrega ni el progreso del ejercicio, ni pedir una clasificación.

#### Scenario: Mirar no deja rastro en la traza
- **WHEN** el alumno abre la vista de lectura de un episodio cerrado y la recorre
- **THEN** la cadena CTR del episodio tiene la misma cantidad de eventos y el mismo último `chain_hash` que antes
- **AND** no se crea ningún episodio nuevo

### Requirement: Solo el dueño puede leer el episodio
La vista SHALL mostrar únicamente episodios del alumno autenticado y de su tenant. Un episodio ajeno o inexistente SHALL mostrarse como no encontrado, sin revelar su contenido.

#### Scenario: Episodio de otro alumno
- **WHEN** un alumno pide la vista de lectura con el id de un episodio de otro alumno
- **THEN** ve «No encontramos ese ejercicio» y ningún dato del episodio

### Requirement: Acceso desde el TP y desde la nota
Cada ejercicio con al menos un episodio cerrado SHALL ofrecer «Ver lo que hiciste» en la lista de ejercicios del TP y en el detalle de la entrega calificada o esperando corrección.

#### Scenario: TP entregado esperando corrección
- **WHEN** el alumno abre un TP entregado (`submitted`) de 3 ejercicios cerrados
- **THEN** cada ejercicio muestra «Ver lo que hiciste» y lleva a la vista de lectura de su episodio

#### Scenario: Ejercicio sin episodio cerrado
- **WHEN** un ejercicio todavía no tiene ningún episodio cerrado
- **THEN** no muestra «Ver lo que hiciste»

### Requirement: Los intentos anteriores a una reapertura siguen accesibles
Cuando un ejercicio se reabre y el alumno lo resuelve con un episodio nuevo, el episodio anterior SHALL seguir alcanzable desde la entrega, y la vista SHALL listar los intentos del ejercicio en orden («Intento 1», «Intento 2»…).

#### Scenario: Ejercicio reabierto y vuelto a cerrar
- **WHEN** el docente devuelve un ejercicio, el alumno lo resuelve en un episodio nuevo y lo cierra
- **THEN** «Ver lo que hiciste» ofrece «Intento 1» (el episodio anterior) e «Intento 2» (el nuevo)

#### Scenario: Entregas anteriores a este cambio
- **WHEN** la entrega no registró intentos anteriores (es previa a este cambio)
- **THEN** se ofrece solo el último episodio, sin error
