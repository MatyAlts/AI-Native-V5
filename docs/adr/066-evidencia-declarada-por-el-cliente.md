# ADR-066 — Evidencia declarada por el cliente: se verifica lo que decide una nota y se declara el resto

- **Estado**: Aceptado
- **Fecha**: 2026-12-28
- **Deciders**: Alberto Cortez, director de tesis
- **Tags**: seguridad, integridad, evaluation-service, execution-service, ctr, clasificador, tesis
- **Relacionado**: [ADR-033](033-sandbox-pyodide-only-piloto-1.md) y [ADR-064](064-pseint-interprete-propio.md) (Python y PSeInt se ejecutan en el navegador), [ADR-060](060-ejecucion-java-docker-directo-sin-judge0.md) (ejecución en el servidor, cuotas y la regla de las fallas de infraestructura), [ADR-020](020-event-labeler-n-level.md) y [ADR-057](057-juez-llm-clasificador-oficial-y-eje-autonomo.md) (qué consume el clasificador). Hallazgo ANV5-INTEG-001.

## Contexto y problema

Para Python y PSeInt las pruebas corren en el navegador del alumno (Pyodide y el intérprete de `packages/pseint`). El servidor nunca ve esa corrida. Dos datos que salen de ahí se usan después como si fueran hechos:

1. **El conteo de pruebas de la entrega.** Al cerrar un ejercicio, el navegador manda `pruebas_pasadas` y `pruebas_total` en el `PATCH /api/v1/entregas/{id}/ejercicio/{orden}` (HU-063). El docente lee «Completado · x/y pruebas» en la corrección, al lado de la nota que va a poner.
2. **La traza del episodio.** Los eventos `tests_ejecutados` de Python y PSeInt, `edicion_codigo` (con su `origin`), `lectura_enunciado`, `codigo_ejecutado` y los de pegado y pérdida de foco llevan lo que el cliente declare. El servidor controla `seq`, `ts` y que `tests_hidden` sea 0. El clasificador N4 los consume tal cual.

La cadena de hashes del CTR prueba que el registro no cambió después de escrito. No prueba que lo escrito sea cierto. Una cuenta de alumno, con su propio token, puede declarar pruebas que no pasó.

Las dos cosas no pesan igual ni se arreglan igual. El conteo de la entrega influye en una nota y se puede recalcular: el servidor recibe el código en la entrega y ya sabe ejecutarlo (lo hace para la corrección con IA). La traza es la evidencia de la tesis, y cambiar lo que consume el clasificador obliga a un bump de `tree_version`, a reclasificar y a tocar el texto de la tesis.

## Drivers de la decisión

- Lo que el docente mira para decidir una nota no puede depender solo de la palabra del navegador.
- Cerrar un ejercicio y entregar no pueden volverse más lentos ni fallar porque el sandbox esté caído.
- Una falla de infraestructura no es información sobre el código del alumno (regla del ADR-060).
- La reproducibilidad bit a bit del piloto: ningún cambio de pasada en el CTR ni en el clasificador.
- Honestidad académica: lo que no se verifica se declara como tal.

## Opciones consideradas

### Opción A. Ejecutar todo en el servidor, también dentro del episodio
Sacar a Python y PSeInt de `LENGUAJES_DE_NAVEGADOR` y que cada Probar pase por el sandbox. Cierra el problema de raíz, pero multiplica la carga del sandbox por cada Probar de cada alumno, cambia el origen de `tests_ejecutados` para todos los episodios nuevos (dos poblaciones de eventos no comparables) y revierte los ADR-033 y 064. Descartada para este ADR.

### Opción B. Verificar en el servidor solo el resultado de la entrega, y declarar la traza
El servidor corre el código entregado contra todos los casos del ejercicio y guarda su resultado junto al declarado. El CTR y el clasificador no cambian; la limitación queda escrita.

### Opción C. Solo marcar el origen
Agregar a la API la marca «declarado por el cliente» y nada más. No le da al docente ningún dato verificado.

## Decisión

Opción elegida: **B**, en cuatro partes.

### a. El resultado que ve el docente se verifica en el servidor

El evaluation-service le pide al execution-service que corra el código final de cada ejercicio contra **todos** sus casos (públicos y ocultos) y guarda el resultado en `ejercicio_estados`, en una clave nueva del estado del ejercicio:

```json
"verificacion_servidor": {
  "estado": "ok | sin_verificar",
  "pasadas": 4, "total": 6, "compila": true,
  "motivo": null,
  "sha256": "<hash del código verificado>",
  "verificado_en": "2026-12-28T14:00:00+00:00"
}
```

- Es JSONB: no hay migración.
- El valor declarado (`pruebas_pasadas`, `pruebas_total`) **se conserva** y no se pisa. Queda marcado como declarado (parte d).
- La clave la escribe **solo el servidor**. El body del PATCH y el del submit no la tienen; si el cliente la manda, se ignora.
- La corrida usa la identidad y el tenant del **alumno dueño de la entrega**, sin `episode_id`.
- `sha256` es el del código que se corrió. El resultado se guarda solo si ese sigue siendo el código de la entrega, y un ejercicio con verificación `ok` del mismo código no se vuelve a correr (idempotencia).

**Cuándo corre.** El servidor recibe el código en `POST /entregas/{id}/submit` (`entrega_artefactos`), no en el PATCH de cierre. Por eso:

- El PATCH de cierre guarda el conteo declarado y deja `verificacion_servidor` en `sin_verificar` con motivo `codigo_no_entregado`. Si había una verificación de un intento anterior, se descarta: era de otro código.
- El submit anota los ejercicios como `pendiente` y dispara la verificación.

El docente corrige entregas enviadas, así que el dato verificado está cuando lo necesita. No se agregó un envío de código en el PATCH: sería un flujo nuevo en el navegador.

### b. La verificación es best-effort y no bloquea

- Corre **después de responder**, como tarea en segundo plano (`BackgroundTasks`, el mismo mecanismo de la corrección con IA), con sus propias sesiones cortas.
- El cierre y la entrega responden igual con el execution-service caído.
- Una falla de infraestructura, el cupo agotado, la ejecución desactivada, un lenguaje sin runtime o un ejercicio sin casos dejan `estado: "sin_verificar"` con su `motivo` y **sin conteos**. Nunca se traducen a pruebas falladas ni a pruebas pasadas. Es la regla del ADR-060.
- Un código que no compila sí es información sobre el código: queda `ok` con `compila: false`.
- `sin_verificar` no se reintenta solo. Se vuelve a intentar en la próxima entrega del alumno.

Motivos: `codigo_no_entregado`, `pendiente`, `sin_ejercicio`, `sin_casos`, `cupo_agotado`, `ejecucion_no_disponible`, `casos_no_ejecutados` (el lenguaje no tiene runtime en el servidor o los casos son de un tipo que el servidor no corre, como `pytest_assert`), `falla_de_infraestructura`.

**Cupo.** La corrida se pide con el rol interno `correccion_ia` sobre la identidad del alumno, así que se cobra de `exec:quota-correccion:{tenant}:{alumno}`: no gasta el cupo del editor del alumno ni el cupo de corrección de ningún docente. No hizo falta tocar el execution-service. El evaluation-service limita además cuántas entregas verifica a la vez (`VERIFICACION_SERVIDOR_CONCURRENCIA`).

### c. El CTR y el clasificador no cambian. La limitación queda declarada

En este ADR:

- No hay evento nuevo ni cambia ningún payload.
- No cambian `tree_version` ni `LABELER_VERSION`.
- Con `episode_id` el servidor sigue sin ejecutar Python ni PSeInt. La verificación va sin episodio y no emite nada al CTR.

**Limitación declarada.** Los eventos `tests_ejecutados` de Python y PSeInt y `edicion_codigo` (y con ellos `lectura_enunciado`, `codigo_ejecutado` y los de pegado y foco) son **evidencia declarada por el cliente**. El clasificador N4 los consume tal cual. Las etiquetas N1 a N4 y los regímenes de apropiación de esos episodios descansan en ese testimonio. La cadena criptográfica garantiza que no se alteró después, no que sea verdadero.

**Trabajo futuro**, que decide el equipo de investigación y este ADR no implementa:

1. Un evento de origen servidor con el resultado de la verificación, o una marca de origen que no altere los payloads existentes.
2. Una regla del clasificador del tipo «sin pruebas de origen servidor no sale autónomo competente».
3. Con eso, bump deliberado de `tree_version`, reclasificación de lo histórico y la nota correspondiente en la tesis.

### d. La API marca qué es declarado

`EntregaOut.ejercicio_estados` suma dos claves calculadas al leer (no se guardan):

- `pruebas_origen`: `declarado_por_cliente` cuando hay conteo del navegador; `null` si no declaró nada.
- `pruebas_vigentes`: `{pasadas, total, origen}`. Si hay verificación `ok`, gana el servidor (`origen: "verificado_por_servidor"`); si no, vale el declarado (`origen: "declarado_por_cliente"`).

Es solo API. Las pantallas no cambian en este ADR.

## Consecuencias

### Positivas
- El docente puede contar con un conteo que no escribió el alumno, sobre todos los casos y no solo los públicos.
- Lo declarado y lo verificado quedan separados y nombrados; nada se pisa.
- Cerrar y entregar no dependen del sandbox.
- La reproducibilidad del piloto queda intacta.

### Negativas / trade-offs
- Entre el cierre y la entrega el ejercicio está `sin_verificar`. Un TP en borrador solo tiene conteos declarados.
- Cada entrega suma al sandbox una corrida por ejercicio. Es acotada (una entrega a la vez por alumno, cupo por caso, tope de concurrencia) y se apaga con `VERIFICACION_SERVIDOR_ENABLED=false`.
- El alumno lee su propia entrega y ve cuántos casos, contando los ocultos, pasó su código entregado. Es el mismo dato que ya recibe el alumno de Java en cada Probar, y solo una vez por entrega.
- La traza cognitiva sigue siendo testimonio del cliente. Este ADR lo declara, no lo cierra.
- Las entregas anteriores no tienen verificación: se leen como declaradas.

### Neutras
- La corrección con IA sigue reejecutando por su cuenta; no usa `verificacion_servidor`.
- El panel docente sigue mostrando el conteo declarado hasta que se actualice la pantalla de corrección (necesita mockup).

## Referencias

- `apps/evaluation-service/src/evaluation_service/services/verificacion_servidor.py` y `services/origen_pruebas.py`.
- `apps/evaluation-service/tests/unit/test_adr066_verificacion_servidor.py`.
- `docs/servicios/evaluation-service.md`.
