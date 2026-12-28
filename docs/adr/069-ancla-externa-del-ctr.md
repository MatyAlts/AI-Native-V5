# ADR-069 — Ancla externa del CTR: una attestation por episodio cerrado, con clave y journal por institución

- **Estado**: Aceptado
- **Fecha**: 2026-12-28
- **Deciders**: Alberto Cortez, director de tesis
- **Tags**: integridad, criptografía, CTR, multi-tenancy
- **Hallazgo**: ANV5-MT-001 (auditoría de seguridad de diciembre de 2026); relacionado con ANV5-CTR-002, ANV5-CTR-004 y ANV5-CTR-006

## Contexto y problema

La cadena de hashes del CTR detecta una alteración hecha por alguien
que no puede recalcular la cadena. No detecta una alteración hecha por quien
sí puede: con acceso de escritura a `ctr_store` se reescriben los eventos y se
recalculan `self_hash` y `chain_hash`, y la verificación interna da verde.

El ADR-021 agregó la attestation externa: al cerrarse un episodio, un servicio
aparte firma con Ed25519 el hash final de la cadena y lo guarda en un journal
que el equipo del piloto no controla. El ADR-021 decidió el mecanismo. Lo que
no dejó escrito es qué garantiza y qué no como **ancla**, ni qué pasa con la
clave y el journal cuando haya más de una institución. Hoy hay una clave, un
journal y un tenant.

## Drivers de la decisión

- Decir con precisión qué prueba la attestation, para no afirmar en la tesis
  más de lo que el mecanismo sostiene.
- La clave de firma es de una institución: la custodia su área de informática,
  no el equipo del piloto (ADR-021, driver D3).
- No cambiar el buffer firmado ni el formato del journal: hay attestations
  emitidas.
- Con un solo tenant, no cambiar nada del comportamiento.

## Opciones consideradas

### Opción A: una clave y un journal para toda la plataforma
Es lo que hay. Con dos instituciones, la clave de una firma los episodios de
la otra, y el journal público de un día mezcla los de las dos.

### Opción B: una instancia del servicio por institución, con su clave y su journal
Cada institución despliega y custodia su servicio de attestation. El buffer
firmado no cambia. El CTR tiene que mandar cada pedido a la instancia de su
tenant.

### Opción C: una sola instancia con varias claves, una por tenant
Menos despliegues, pero todas las claves privadas quedan en un mismo host, que
alguien tiene que administrar. Contradice que cada institución custodie la
suya.

## Decisión

Opción elegida: **B** como regla para el segundo tenant. Con un solo tenant el
despliegue actual ya la cumple: hay una institución, una clave y un journal.

### 1. Qué es el ancla hoy

- Solo `episodio_cerrado` la dispara. Después de guardar el evento, el worker
  del CTR publica en el stream `attestation.requests` el `episode_id`, el
  `tenant_id`, el `final_chain_hash`, el `total_events` y el
  `ts_episode_closed`. El pedido se arma con lo guardado, no con el mensaje:
  el tenant sale de la fila del episodio y el hash final, de la cola de la
  cadena releída de la base (ANV5-CTR-002).
- El pedido lleva un HMAC del ctr-service (`ATTESTATION_REQUEST_HMAC_KEY`). Con
  la clave cargada, el servicio de attestation no firma un pedido sin MAC o
  con MAC inválido. Sin la clave firma como antes y avisa en el log.
- Hay una attestation por episodio: un pedido repetido con los mismos datos no
  agrega otra línea, y uno con datos distintos para un episodio ya atestado no
  se firma.
- El `integrity-attestation-service` firma el buffer canónico de la RN-128
  (`episode_id|tenant_id|final_chain_hash|total_events|ts_episode_closed|schema_version`)
  y agrega una línea a `attestations-YYYY-MM-DD.jsonl`, con el identificador
  de la clave que firmó (`signer_pubkey_id`).
- La clave pública y el journal de cada día se leen sin credenciales, para que
  un auditor verifique sin depender de la plataforma
  (`scripts/verify-attestations.py`).
- Es eventualmente consistente, con SLO de 24 horas. Si el servicio no está,
  el episodio se cierra igual y el pedido queda en el stream.

### 2. Qué garantiza

- **Que el episodio no cambió después de la firma.** Si alguien reescribe
  eventos de un episodio ya atestado y recalcula la cadena, el
  `final_chain_hash` de la base deja de coincidir con el firmado.
- **Que no se le agregaron ni quitaron eventos**: `total_events` está en el
  buffer.
- **A qué tenant pertenece el episodio atestado**: el `tenant_id` está dentro
  del buffer firmado. Una attestation de un tenant no sirve para un episodio
  de otro.
- **Quién firmó**: el `signer_pubkey_id` identifica la clave.

### 3. Qué no garantiza

- **Nada sobre lo que pasó antes de la firma.** El servicio de attestation no
  lee la base del CTR: confía en que el pedido autenticado trae el hash
  guardado. Un episodio alterado antes de cerrarse se firma igual, y quien
  tenga la clave del MAC puede pedir la firma de un episodio que no existe
  (ANV5-CTR-004). Sin `ATTESTATION_REQUEST_HMAC_KEY` cargada, cualquier proceso
  con acceso al Redis puede hacerlo.
- **Nada sobre episodios sin attestation.** Los abandonados no la piden, y un
  pedido perdido deja un episodio cerrado sin ancla. La ausencia no se detecta
  sola: falta el proceso que cruce base y journal.
- **El journal no está encadenado.** Cada línea se verifica por separado.
  Borrar una línea, o un archivo de un día entero, no deja rastro en el propio
  journal (ANV5-CTR-006).
- **No separa instituciones.** La misma clave firma cualquier `tenant_id` que
  llegue en el pedido, y el `GET` de un día devuelve las líneas de todos.
- **No dice nada del contenido.** Prueba que la cadena es la misma, no que los
  eventos describan lo que el alumno hizo.

### 4. La regla por institución

Para sumar un segundo tenant:

1. **Una clave por institución**, generada y custodiada por esa institución.
   Ninguna institución firma episodios de otra.
2. **Un journal por institución**, en infraestructura de esa institución. El
   journal público de una no contiene líneas de la otra.
3. **El servicio de una institución rechaza pedidos de otro tenant.** Cada
   instancia conoce su tenant por configuración y no firma un `tenant_id`
   distinto.
4. **El CTR manda cada pedido a la instancia de su tenant**: un stream por
   tenant, o un stream con consumidores que filtran por tenant. El tenant del
   pedido sale del episodio guardado, no de un valor por defecto (ADR-068).
5. **El buffer firmado no cambia.** Ya incluye el `tenant_id`, así que las
   attestations emitidas siguen verificando.
6. El verificador busca la clave por `signer_pubkey_id` en el llavero de la
   institución del episodio.

### 5. Lo que falta para que el ancla sea completa

No depende del segundo tenant y va en cambios aparte:

- Cotejar contra la base antes de firmar, por un camino que el emisor del
  pedido no controle. Hoy el cotejo es contra el propio journal (una
  attestation por episodio) y el pedido viene autenticado, pero lo arma el
  mismo servicio que escribe la base.
- Cerrar la transición del MAC: cargar la clave en los dos servicios y poner
  `ATTESTATION_REQUIRE_REQUEST_MAC=true`.
- Encadenar el journal, para que borrar una línea se note.
- Un proceso periódico que cruce el journal con la base en los dos sentidos:
  episodios cerrados sin attestation y attestations cuyo hash ya no coincide.

## Consecuencias

### Positivas
- La tesis puede decir exactamente qué prueba el registro externo: que un
  episodio cerrado y atestado no fue modificado después.
- La separación por institución queda decidida sin tocar el formato firmado.
- Con un tenant no cambia nada: el despliegue actual es el caso de una sola
  institución.

### Negativas / trade-offs
- Un servicio de attestation por institución es un despliegue más por cada
  una, con su custodia de clave.
- Hasta que se haga el punto 4, sumar un tenant con el servicio actual haría
  que la clave de la primera institución firme episodios de la segunda y que
  el journal público los mezcle.
- Las tres faltas del punto 5 siguen abiertas.

### Neutras
- El `tenant_id` del journal es un UUID, no un nombre. Publicar el journal no
  revela datos personales.

## Referencias

- ADR-010 (append-only), ADR-021 (registro externo auditable), RN-128 en
  `docs/specs/reglas.md`.
- `apps/ctr-service/src/ctr_service/services/attestation_producer.py`.
- `apps/integrity-attestation-service/src/integrity_attestation_service/`
  (`services/signing.py`, `services/journal.py`, `workers/attestation_consumer.py`).
- `docs/runbooks/ctr-events-append-only.md`.
