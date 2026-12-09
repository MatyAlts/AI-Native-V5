# Spec Delta

## Purpose

Define cómo se decide si la salida de un caso de prueba de entrada y salida coincide con la esperada: la normalización de base, la tolerancia opcional a las tildes por ejercicio y la paridad entre los tres correctores de la plataforma.

## ADDED Requirements

### Requirement: Normalización de base de la salida
Antes de comparar, el sistema SHALL normalizar la salida obtenida y la esperada así: unificar los fines de línea, recortar los blancos al final de cada línea, descartar las líneas en blanco de los extremos y recortar los blancos al principio de la primera línea. Mayúsculas, tildes, espacios internos y líneas en blanco intermedias SHALL seguir contando.

#### Scenario: Fin de línea de Windows
- **WHEN** el alumno imprime `hola\r\n` y la salida esperada es `hola`
- **THEN** el caso pasa

#### Scenario: La tilde cuenta por defecto
- **WHEN** el ejercicio no tiene prendida la opción de ignorar tildes, el alumno imprime `Ingrese el numero` y se espera `Ingrese el número`
- **THEN** el caso falla

#### Scenario: Las mayúsculas cuentan
- **WHEN** el alumno imprime `hola` y se espera `Hola`
- **THEN** el caso falla, tenga o no prendida la opción de ignorar tildes

### Requirement: Opción por ejercicio para ignorar tildes
Cada ejercicio SHALL tener una opción "ignorar tildes en la salida", apagada por defecto. Un ejercicio guardado antes de este cambio SHALL comportarse como si la tuviera apagada.

#### Scenario: Ejercicio existente
- **WHEN** se corrige un ejercicio creado antes de este cambio
- **THEN** su veredicto es idéntico al que daba antes, caso por caso

#### Scenario: El docente prende la opción
- **WHEN** el docente marca "Ignorar tildes en la salida" en el formulario del ejercicio y guarda
- **THEN** la opción queda guardada y se aplica a todos los casos de entrada y salida de ese ejercicio

### Requirement: Comparación sin tildes
Con la opción prendida, el sistema SHALL comparar las dos salidas ya normalizadas después de quitarles los diacríticos a ambas. Las vocales con tilde, con diéresis o con cualquier otro acento SHALL valer igual que la vocal sin él, y la `ñ` SHALL valer igual que la `n`, en mayúscula y en minúscula.

#### Scenario: Falta la tilde
- **WHEN** la opción está prendida, el alumno imprime `Ingrese el numero` y se espera `Ingrese el número`
- **THEN** el caso pasa

#### Scenario: Sobra la tilde
- **WHEN** la opción está prendida, el alumno imprime `Él ganó` y se espera `El gano`
- **THEN** el caso pasa

#### Scenario: La ñ escrita como n
- **WHEN** la opción está prendida, el alumno imprime `Ingrese el ano` y se espera `Ingrese el año`
- **THEN** el caso pasa

#### Scenario: Diéresis y mayúscula acentuada
- **WHEN** la opción está prendida, el alumno imprime `PINGUINO AREA` y se espera `PINGÜINO ÁREA`
- **THEN** el caso pasa

#### Scenario: Otra diferencia además de la tilde
- **WHEN** la opción está prendida, el alumno imprime `Ingrese numero` y se espera `Ingrese el número`
- **THEN** el caso falla

### Requirement: Alcance de la opción
La opción SHALL aplicarse solo a los casos que se corrigen comparando la salida (entrada y salida). Los casos que se corrigen con asserts de código SHALL mantener su veredicto, tenga o no la opción.

#### Scenario: Caso con assert
- **WHEN** el ejercicio tiene la opción prendida y un caso `pytest_assert` compara strings con tilde dentro del código de prueba
- **THEN** el veredicto de ese caso no cambia por la opción

### Requirement: Mismo veredicto en los tres correctores
El navegador del alumno, "Probar ejercicio" del docente y el servicio de ejecución SHALL dar el mismo veredicto para la misma salida obtenida, la misma salida esperada y el mismo valor de la opción. La tabla de casos compartida SHALL cubrir la opción prendida y apagada.

#### Scenario: Probar del docente contra la cohorte
- **WHEN** el docente prueba un ejercicio con la opción prendida y el caso da verde en "Probar ejercicio"
- **THEN** la misma salida da verde en el navegador del alumno y en la corrección con IA

#### Scenario: Paridad verificada
- **WHEN** corre la suite de cualquiera de los tres correctores
- **THEN** cada fila de la tabla compartida, incluidas las de la opción prendida, da el veredicto que la tabla declara

### Requirement: Aviso cuando sólo difieren las tildes
Cuando un caso falla y su salida coincide con la esperada salvo por diacríticos (incluida la ñ), el detalle del caso que ve el alumno SHALL decirlo explícitamente. El aviso SHALL ser informativo: no cambia el veredicto, ni los conteos, ni lo que se registra en la traza.

#### Scenario: Falla sólo por tildes
- **WHEN** la opción está apagada, el alumno imprime `Ingrese el numero` y se espera `Ingrese el número`
- **THEN** el caso figura como fallado y el detalle dice que la salida coincide salvo por las tildes

#### Scenario: Falla por otra cosa
- **WHEN** el alumno imprime `Ingrese numero` y se espera `Ingrese el número`
- **THEN** el detalle muestra la diferencia habitual, sin el aviso de tildes

#### Scenario: Caso oculto
- **WHEN** un caso oculto falla sólo por tildes
- **THEN** el aviso no revela la salida esperada; a lo sumo indica que la diferencia es de tildes
