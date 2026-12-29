# Spec Delta

## Purpose

Define cómo la plataforma recibe los avisos de la política de contenido que manda el navegador y qué parte de ellos puede salir hacia un tercero.

## ADDED Requirements

### Requirement: Los avisos van a la plataforma y no a un tercero
La política de contenido SHALL indicar como destino de los avisos una ruta del mismo sitio, nunca un dominio externo.

#### Scenario: Build con Sentry configurado
- **WHEN** se genera la política con un DSN válido
- **THEN** el destino es `/api/v1/avisos-csp` y la política no contiene la clave del DSN

#### Scenario: Build sin Sentry
- **WHEN** se genera la política sin DSN
- **THEN** la política no tiene destino de avisos

### Requirement: El aviso reenviado no identifica al alumno
El sistema SHALL construir el aviso reenviado solo con campos permitidos. Las direcciones del propio sitio MUST ir sin query ni fragmento y con los UUID reemplazados por `:id`. De una dirección externa MUST quedar solo el origen, y de una que no sea http ni https, solo el esquema. Lo que no se pueda interpretar MUST omitirse.

#### Scenario: Página con el alumno en la dirección
- **WHEN** ocurre una violación en `/teacher/student-longitudinal?studentId=<uuid>`
- **THEN** Sentry recibe `https://<sitio>/teacher/student-longitudinal` y el UUID no aparece en ninguna parte del pedido

#### Scenario: Identificador dentro de la ruta
- **WHEN** ocurre una violación en `/episodio/<uuid>`
- **THEN** Sentry recibe `https://<sitio>/episodio/:id`

#### Scenario: Recurso externo con datos en su dirección
- **WHEN** se bloquea `https://otro-sitio/ruta/dato.png?x=dato`
- **THEN** Sentry recibe solo `https://otro-sitio`

#### Scenario: Dirección que no es http
- **WHEN** se bloquea `blob:https://<sitio>/<uuid>` o `data:image/png;base64,…`
- **THEN** Sentry recibe solo `blob` o `data`

#### Scenario: Campos no previstos
- **WHEN** el aviso trae `referrer`, `script-sample`, `original-policy` o un campo desconocido
- **THEN** ese campo no se reenvía

### Requirement: El reenvío no arrastra datos del pedido
El sistema SHALL NOT reenviar cookies, `Authorization`, `Referer`, encabezados `X-*` ni la IP del cliente, y SHALL NOT escribir el aviso original en los logs ni en los errores que el propio gateway manda a Sentry.

#### Scenario: Pedido con cookie y referer
- **WHEN** el navegador manda el aviso con cookie de sesión y `Referer`
- **THEN** ninguno de los dos llega a Sentry

#### Scenario: Error al procesar el aviso
- **WHEN** falla la lectura o el reenvío
- **THEN** ni el log ni el error registrado contienen el cuerpo, la dirección de la página o el `Referer`

### Requirement: La ruta abierta está acotada
La ruta SHALL aceptar avisos sin sesión y SHALL limitar el tamaño del cuerpo y la cantidad de reenvíos por minuto. Los avisos iguales MUST reenviarse una sola vez por período. La excepción de sesión MUST valer solo para `POST` a esa ruta exacta.

#### Scenario: Aviso sin sesión
- **WHEN** llega un aviso válido sin `Authorization`
- **THEN** la respuesta es 204

#### Scenario: Cuerpo inválido
- **WHEN** el cuerpo no es un aviso de política de contenido
- **THEN** la respuesta es 204 y no se reenvía nada

#### Scenario: Cuerpo demasiado grande
- **WHEN** el cuerpo supera el tope
- **THEN** la respuesta es 413 y no se reenvía nada

#### Scenario: Tope de reenvíos alcanzado
- **WHEN** se superó el tope por minuto o no se puede leer el contador
- **THEN** la respuesta es 204 y el aviso se descarta

#### Scenario: Aviso repetido
- **WHEN** llegan muchos avisos iguales y después uno distinto
- **THEN** se reenvían uno de los iguales y el distinto

#### Scenario: Otro método
- **WHEN** llega un `GET` o un `PUT` sin sesión a `/api/v1/avisos-csp`
- **THEN** la respuesta es 401

#### Scenario: Ruta parecida
- **WHEN** llega un pedido sin sesión a `/api/v1/avisos-csp/otra`
- **THEN** la respuesta es 401

### Requirement: Un fallo de Sentry no afecta a la plataforma
El sistema SHALL responder 204 aunque Sentry no responda o no esté configurado.

#### Scenario: Sentry caído
- **WHEN** el reenvío falla o vence
- **THEN** la respuesta es 204 y queda una advertencia en el log sin el contenido del aviso
