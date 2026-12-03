# Design — corregir-todo-ia

## Context

La corrección con IA es **por ejercicio**, y lo decidió `correccion-activeia`: cada ejercicio se corrige contra su propia rúbrica, y cada corrección se paga.

Límites del servidor (`services/correccion_worker.py`, `config.py`):

- **3 correcciones en paralelo por proceso** (`_MAX_CONCURRENTES`).
- **180 s de presupuesto** por corrección.
- **360 s como máximo esperando un lugar libre.** Pasado ese tiempo, la corrección se cierra con error.
- **100 correcciones por docente cada 24 h.** La cuota falla cerrada.

## Goals / Non-Goals

**Goals:**

- Con un clic y una confirmación se corrigen todos los ejercicios de una entrega.
- El docente ve el costo antes de gastar.
- Los resultados se ven sin desplegar los ejercicios.
- Usarlo en el lote no gasta toda la cuota de una vez ni satura al servidor.

**Non-Goals:**

- Un endpoint "corregir todo" en la API.
- Cambiar la cuota o la cantidad de correcciones en paralelo.
- Corregir la comisión entera en segundo plano.

## Decisions

### D1 — Todo en el frontend, con los mismos N pedidos

"Corregir todo" llama a `pedirCorreccionIA(entrega, orden, confirmado)` una vez por ejercicio. La vista previa (`confirmado:false`) no gasta, así que se pide para todos en paralelo y se arma una sola tarjeta.

**Alternativa descartada:** un endpoint que corrija todos los ejercicios. Rompía la decisión de `correccion-activeia` de que gastar N sea siempre explícito por ejercicio, y obligaba a replicar en el servidor la idempotencia, la cuota y el semáforo. Con N pedidos explícitos detrás de una confirmación consolidada no hace falta nada de eso.

### D2 — Vista previa consolidada

Se muestra una fila por ejercicio, en uno de tres estados:

- **"Se corrige"**: también aplica a un ejercicio con una corrección en error, que se reintenta.
- **"Ya corregido, se omite"**: la vista previa dice `ya_corregido` y la corrección vigente no está en error.
- **"No se puede corregir"**: el pedido devolvió 422, por ejemplo por falta de código o de rúbrica. Se muestra el `detail` del servidor.

Abajo van el total que se gasta y la cuota restante, el mínimo de lo que informaron las vistas previas. Si alguna rúbrica es simulada, se avisa como en la tarjeta individual. Si el total supera la cuota, el botón dice "Corregir los primeros K" y se corrigen en orden de ejercicio.

### D3 — Como máximo 3 en vuelo, del lado del cliente

Los pedidos confirmados salen de a 3, y el siguiente sale recién cuando uno de los tres termina (`done` o `error`). Así ningún ejercicio llega a los 360 s esperando lugar. Si saliera todo junto, con 5 ejercicios el quinto puede esperar dos correcciones completas (360 s en el peor caso) y cerrarse con error.

El límite es por pestaña. Dos docentes a la vez siguen compitiendo por los 3 lugares del servidor, igual que hoy.

### D4 — Un solo seguimiento, a nivel de la vista

Un hook nuevo, `useColaCorreccionIA`, guarda los trabajos (entrega y ejercicio) con su estado. Mientras alguno está `pending` o `running`, consulta `listarCorreccionesIA(entrega)` cada 3 s; después de 3 fallos seguidos espera cada vez más, hasta 12 s, como el panel. Lo que lee alimenta `correccionesIA` de `GradingFormView`, así que `ResumenCorreccionIA` se actualiza sin desplegar nada.

Los `CorreccionIAPanel` desplegados siguen consultando solos. La consulta duplicada sólo pasa con los paneles abiertos y es aceptable.

### D5 — El lote corrige una entrega por delante

En `BatchGradingView` hay un interruptor, "Corregir con IA cada entrega", apagado por defecto. Prenderlo abre una vista previa de la cola: cantidad de entregas, ejercicios totales (suma de `ejercicio_estados`) y cuota restante. Si no alcanza, avisa hasta qué entrega llega.

Con el interruptor prendido:

1. Al llegar a una entrega se encolan sus ejercicios.
2. Cuando la entrega en pantalla no tiene ejercicios esperando para salir, se encolan los de la siguiente.
3. Nunca hay trabajos encolados de más de dos entregas a la vez.
4. Si un pedido responde 429 (cuota agotada), el interruptor se apaga y se avisa. Lo que ya estaba en vuelo sigue.

En el lote no se pide la vista previa de cada entrega: la decisión de gastar es la del interruptor, con el costo total a la vista. Los ejercicios que el servidor rechaza (422) o que ya están corregidos (el servidor devuelve la existente, sin pagar) se muestran igual en el resumen de cada entrega.

**Alternativa descartada:** lanzar la cola entera. Con 20 entregas de 5 ejercicios son 100 correcciones: se va la cuota del día y la mayoría falla esperando lugar (D3).

### D6 — Lo que la IA no hace

Sigue sin escribir la nota. "Usar como base" y "Completar criterios" no cambian. El docente califica como siempre.

## Risks / Trade-offs

- **Saltar entregas en el lote:** si el docente pasa rápido, quedan correcciones en vuelo de entregas que ya dejó atrás. Se pagan igual y quedan guardadas, así que al volver a esa entrega están listas.
- **Cerrar la pestaña:** las correcciones que todavía no salieron se pierden. Las que salieron siguen en el servidor. No hay persistencia del lado del cliente, a propósito.
- **Costo:** prender el interruptor del lote gasta sin una vista previa por entrega. La vista previa de la cola muestra el total antes de prenderlo.

## Migration Plan

No lleva migración ni orden de deploy: es sólo el web-teacher.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-01)
- Mockups: `mockups/corregir-todo-ia.html`
- Approval: approved (2026-12-01, by user)
- Preview: rendered (2026-12-01, mockups/previews/)
- Visual verify: differences (2026-12-01; `mockups/verify/`). Solo quedan diferencias menores.

### Verificación visual (2026-12-01)

Se probó contra la app real en local (gateway, academic-service, evaluation-service y web-teacher sobre Postgres), a 1440 y 390. **Las respuestas de `/correccion-ia` se simularon en el navegador** con `page.route`: en local la corrección con IA está apagada (503) y no hay motor. Todo lo demás es el backend real.

Capturas en `mockups/verify/`: `entrega`, `previa`, `progreso`, `listo`, `lote-previa`, `lote` y `pedir-aprobada`, cada una en `-1440` y `-390`.

- **Vista previa:** el 1 y el 2 se corrigen y el 3 "No se puede", con el motivo del servidor. Gasta 2, quedan 86, y no salió ningún pedido confirmado antes de Confirmar.
- **Al confirmar:** salen exactamente `1` y `2`. Los dos llegan a "Listo" sin desplegar nada, el 3 conserva su motivo y el resumen de Active-IA aparece solo.
- **Lote:** la vista previa dice 15 ejercicios y 86 de cuota. Al prenderlo hay pedidos sólo de las entregas 1 y 2 (3 pedidos, el tope).
- **Consola:** este cambio no agrega errores. Los que aparecen ya estaban:
  - 404 de `/calificacion` en entregas sin nota;
  - 500 de `/analytics/.../episodes`, porque analytics no está levantado en local;
  - el 422 simulado a propósito.
- **Corregido durante la verificación:** el ejercicio que la vista previa marca "No se puede" volvía a "Sin corregir" al confirmar y perdía el motivo. Ahora lo conserva, y hay un test que lo cubre.
- **Diferencias que quedan, todas menores:**
  - En el mockup, el estado por ejercicio y la nota sugerida viven en una sola tarjeta. En la app son dos: "Corrección con IA" arriba y la "Sugerencia de Active-IA" de siempre debajo, que no se tocó.
  - Las filas de los ejercicios desplegables no llevan la etiqueta "IA 9/10".
  - La tarjeta no repite la cuota restante, que sí aparece en la vista previa.
- **Fuera de este cambio:** a 390 px el marco del panel desborda, igual que en el #187.

