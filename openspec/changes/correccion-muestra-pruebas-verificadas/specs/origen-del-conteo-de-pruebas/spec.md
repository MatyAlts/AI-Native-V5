## ADDED Requirements

### Requirement: La corrección muestra el conteo vigente con su origen
El panel docente SHALL mostrar, por cada ejercicio de una entrega, el conteo de pruebas vigente que devuelve la API y MUST distinguir a la vista si lo verificó el servidor o lo declaró el navegador del alumno.

#### Scenario: El servidor verificó y pasan todas
- **WHEN** el ejercicio tiene `pruebas_vigentes` con origen `verificado_por_servidor` y pasadas igual a total
- **THEN** la pastilla es verde, lleva el tilde de verificado y dice «N de N pruebas»

#### Scenario: El servidor verificó y hay fallas
- **WHEN** el origen es `verificado_por_servidor` y pasadas es menor que total
- **THEN** la pastilla es roja, lleva el tilde de verificado y muestra el conteo del servidor, no el declarado

#### Scenario: El código entregado no compila
- **WHEN** la verificación del servidor terminó con `compila` en falso
- **THEN** la pastilla es roja y dice «No compila»

#### Scenario: No hubo verificación
- **WHEN** el origen es `declarado_por_cliente`
- **THEN** la pastilla es neutra, muestra el conteo declarado seguido de «sin verificar», y no usa verde ni rojo

#### Scenario: La verificación está en curso
- **WHEN** la verificación del servidor está `sin_verificar` con motivo `pendiente`
- **THEN** la pastilla neutra dice «verificando» en lugar de «sin verificar»

#### Scenario: No hay ningún conteo
- **WHEN** el ejercicio no tiene conteo declarado ni verificado
- **THEN** no se muestra pastilla de pruebas

### Requirement: El detalle explica los dos conteos
Con el ejercicio abierto, el panel SHALL mostrar un recuadro «Pruebas» con el conteo del servidor y el del navegador del alumno cuando exista alguno. Un motivo de falta de verificación MUST NOT presentarse como pruebas falladas.

#### Scenario: Los conteos difieren
- **WHEN** el servidor dio 2 de 5 y el alumno había visto 2 de 2
- **THEN** el recuadro muestra los dos, cada uno con su explicación, sin marcar la diferencia como error

#### Scenario: Sin verificación por un problema del servidor
- **WHEN** el motivo es `cupo_agotado`, `ejecucion_no_disponible` o `falla_de_infraestructura`
- **THEN** el recuadro dice que el servidor no pudo correr las pruebas y que eso no dice nada sobre el código del alumno
