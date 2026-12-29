# Design

## Context

Medido en Chromium con una página de prueba que viola la política:

| Campo del aviso | Qué trae |
|---|---|
| `document-uri` | Dirección completa, con `?studentId=<uuid>` |
| `blocked-uri` | Dirección completa del recurso, con su query |
| `source-file` | Dirección sin query, pero con la ruta |
| Encabezados | Cookie del sitio y `Referer` completo, si el destino es el mismo sitio |
| Recuadro del docente (`srcdoc`) | `document-uri` = `about`; hereda la política y también avisa |

Pasa igual en modo reporte y en modo bloqueante. Firefox y WebKit se probaron con la solución: Firefox manda los mismos avisos; WebKit no manda el del recuadro del docente.

Dos controles actuales rechazarían un aviso mandado a `/api/`:
- nginx pide Basic Auth a todo pedido sin Bearer, y el navegador no agrega Bearer a los avisos.
- El gateway exige sesión y tiene dos límites que, sin usuario, cuentan por la IP de la conexión (30 y 100 por minuto). Detrás de nginx esa IP es la misma para todos.

## Goals / Non-Goals

**Goals:** que ningún aviso saque de la plataforma datos del alumno y que los avisos sigan sirviendo para revisar la política antes de U4.

**Non-Goals:**
- Pasar la política a bloqueante o agregar HSTS (U4).
- Cambiar las imágenes permitidas en el recuadro del docente (U2).
- Sacar los identificadores de las direcciones del panel.
- Borrar los avisos que Sentry ya guardó.

## Decisions

### 1. Ruta propia que limpia y reenvía

```mermaid
flowchart LR
  N[Navegador] -->|aviso completo| X[nginx]
  X -->|sin Basic Auth, solo esta ruta| G[api-gateway]
  G -->|campos permitidos, sin ids| S[Sentry]
```

Alternativas descartadas:
- **Sacar los identificadores de las direcciones.** Rompe enlaces, recarga y vuelta atrás en muchas pantallas, y la próxima pantalla con un id reabre el problema.
- **Escuchar las violaciones en JavaScript y mandarlas con el SDK.** Pierde las que ocurren antes de que cargue el script y las del recuadro del docente.
- **Limpiar en nginx.** Obliga a procesar JSON con un módulo extra, sin las pruebas que ya tiene el gateway.

### 2. Lista de campos permitidos
El aviso se arma desde cero. Pasan `document-uri`, `blocked-uri` y `source-file` limpios; `effective-directive`, `violated-directive` y `disposition` si tienen la forma esperada; `line-number`, `column-number` y `status-code` si son enteros. De las directivas pasa solo la primera palabra. Los valores sin dirección (`inline`, `eval`, `data`, `blob`, `about`) pasan tal cual; de una dirección que no es http(s) queda el esquema, y lo que no se puede interpretar se omite. Un campo nuevo del navegador queda afuera hasta que alguien lo agregue.

La regla de direcciones propias es la de `limpiarUrl` en `packages/ui/src/sentry.ts`. De las externas queda solo el origen, porque el HTML del docente puede poner datos en la ruta. «Propia» es la que tiene el mismo host, sin puerto, que recibió el pedido.

El código de Relay, el receptor de Sentry (`security_report.rs`), solo exige una directiva conocida: los demás campos son opcionales. El reenvío va con `Content-Type: application/csp-report`.

### 3. Destino por variable del gateway
`CSP_AVISOS_SENTRY_DSN` lleva el mismo valor que `VITE_SENTRY_DSN`. No se reusa `SENTRY_DSN`, que es la de los errores del gateway. Vacía: se responde 204 y no se reenvía. El destino sale solo de esa variable, nunca del pedido. Se reenvía el `User-Agent`, que Sentry ya recibe hoy y ayuda a separar falsos positivos por navegador.

### 4. Límites propios
- Cuerpo de hasta 16 KiB.
- Un aviso igual a otro (misma directiva, recurso y página, ya limpios) se reenvía una vez por hora. Sin esto, el recuadro del docente gastaría el cupo: su script de alto automático genera el mismo aviso en cada visita al campus.
- Hasta `CSP_AVISOS_MAX_POR_MINUTO` reenvíos por minuto en toda la plataforma (60 por defecto), con el Redis que ya usa el gateway. Si Redis falla se descarta: perder un aviso no afecta a nadie.
- La ruta queda fuera de esos dos límites y dentro del límite por IP que corre antes de la sesión.

### 5. Excepción de sesión exacta
La excepción es para `POST` a la ruta exacta. La lista actual de rutas exentas no mira el método, así que no se usa: otro método podría llegar al proxy sin identidad validada. El handler no usa identidad, no llama a servicios internos y no devuelve datos.

### 6. nginx
`location = /api/v1/avisos-csp` propia, sin Basic Auth, sin log de accesos ni de errores (guardarían el `Referer` con el `studentId`), con cuerpo de hasta 16 KiB, los mismos encabezados de identidad vaciados que `/api/`, y también `Cookie` y `Referer`.

### 7. Errores del propio gateway
El gateway manda sus errores a Sentry. La ruta atrapa los fallos de lectura y de reenvío y anota una advertencia fija, sin el error original ni el contenido.

## Risks / Trade-offs

- **Cualquiera puede mandar avisos falsos.** Ya es así hoy, porque la clave de Sentry es pública. Ahora hay un tope.
- **Con el tope alcanzado se pierden avisos.** Para revisar la política importa qué se bloquea, no cuántas veces. Por la misma razón, la cantidad de eventos en Sentry deja de medir la frecuencia. El tope es configurable.
- **Sentry puede tratar distinto un aviso con menos campos.** Relay 25.6.0, su receptor, los acepta y arma el evento con el título, la página y el sitio bloqueado (probado en local con Chromium, Firefox y WebKit). Queda por mirar cómo se ve en la pantalla de Sentry, después de desplegar.
- **Una pestaña abierta conserva la política vieja** hasta que se recarga.

## Para U4

En modo bloqueante, el script del recuadro del docente no corrió en la medición, porque el recuadro hereda la política de la página y esta no permite scripts en línea. Con la política actual, U4 rompería el JavaScript de los docentes y el alto automático. Hay que resolverlo antes de activarla.

## UI Mockups

Decision: no (no UI), 2026-12-29.

## Migration Plan

1. Matías carga `CSP_AVISOS_SENTRY_DSN` y despliega `api-gateway`.
2. Matías despliega `frontends`. Al revés, los avisos se pierden hasta que esté el gateway, sin afectar a los usuarios.
3. Se fuerza una violación en una página con `studentId` y se mira en Sentry que no lo traiga.

Para volver atrás alcanza con la imagen anterior de `frontends`, que vuelve a mandar los avisos sin limpiar.
