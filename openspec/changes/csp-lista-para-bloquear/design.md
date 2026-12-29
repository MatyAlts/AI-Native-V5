# Design

## Context

`scripts/generar-csp.sh` escribe la política durante el build y nginx la incluye en todas las páginas. Dos recuadros usan `<iframe srcdoc sandbox="allow-scripts">`:

- `HtmlAislado`: la bienvenida y las introducciones del campus, que pueden traer JavaScript, más el script que avisa el alto.
- `interpreteAislado`: Pyodide, que ejecuta el Python del alumno y del docente.

Un documento `srcdoc` hereda la política de la página, que no permite scripts escritos en el HTML. En modo reporte solo genera avisos; en modo bloqueante no corre nada.

Medido el 29/12/2026 en Chromium, Firefox y WebKit, con los componentes de `main` y la política que genera el script sin Clerk ni Sentry, servida por un servidor de prueba. Los tres dieron lo mismo:

| Política | Recuadros | Python | JavaScript del docente |
|---|---|---|---|
| Reporte | `srcdoc` (hoy) | Anda | Anda |
| Bloqueante | `srcdoc` (hoy) | **No carga** (20 s de espera) | **No corre**, sin alto automático |
| Reporte | Marco | Anda | Anda |
| Bloqueante | Marco | Anda | Anda |

Además, con `srcdoc` los propios recuadros generan avisos en Chromium y en Firefox (`script-src-elem inline`; en Firefox también `connect-src` a Pyodide). Con el marco no generan ninguno.

## Goals / Non-Goals

**Goals:**
- Pasar a bloqueante, y volver, cambiando un solo valor.
- Que las dos funciones de los recuadros anden en los dos modos.
- Que los avisos de las dos semanas sean útiles, sin ruido de la propia plataforma.
- HSTS.

**Non-Goals:**
- Activar el bloqueo: lo hace Matías.
- Agregar `'unsafe-inline'` a los scripts de la página.
- Cambiar lo que cada recuadro tiene permitido.

## UI Mockups

Decision: no (no UI), 29/12/2026.

## Decisions

### 1. Los recuadros cargan un marco servido por nginx

```mermaid
flowchart LR
  P[Página<br/>política general] -->|iframe sandbox| M["/aislado/marco.html<br/>política propia"]
  P -->|postMessage: documento| M
  M -->|escribe el documento| D[HTML del docente<br/>o intérprete de Python<br/>con su CSP de hoy]
```

Un documento que llega por la red usa sus propios encabezados y no hereda los de la página. El marco es un archivo fijo que espera un solo mensaje de su página, escribe el documento que recibe y deja de escuchar. El documento es el mismo de hoy, con su propia CSP adentro: `documentoAislado` y `documentoInterprete` no cambian.

El marco lleva `Content-Security-Policy: sandbox allow-scripts; frame-ancestors 'self'`. Abierto directamente, queda en un origen opaco y no acepta contenido. Solo lo puede incluir el propio sitio, y desde adentro no se llega a las cookies, al almacenamiento ni a la página. Todo eso se probó en los tres navegadores. No lleva `X-Frame-Options: DENY`, que impediría mostrarlo.

Alternativas descartadas:
- **`'unsafe-inline'` en la página:** quita la principal protección de la política.
- **Permitir cada script por su hash:** sirve para el intérprete, que es fijo, pero no para el HTML de cada docente.
- **Un archivo por recuadro:** duplica documentos que hoy se arman en el código.

### 2. En desarrollo siguen con `srcdoc`

El servidor de Vite no manda la política ni sirve `/aislado/`. Se usa el criterio que ya existe para Pyodide (`urlPyodide(servidaPorLaApp)`): la app construida usa el marco y desarrollo usa `srcdoc`. Las pruebas cubren los dos caminos.

### 3. El modo se elige al arrancar, con `CSP_MODO`

El build genera las dos variantes con la misma política; solo cambia el nombre del encabezado. Un script de arranque de la imagen de nginx (`/docker-entrypoint.d/`) deja activa una. La de reporte queda activa desde el build: nginx saltea los scripts sin permiso de ejecución y solo lo anota en el log. Por eso el permiso se da en el Dockerfile y no depende de git ni de Windows.

- Sin valor: `reporte`.
- `bloqueo`: bloquea. Los avisos se siguen mandando.
- Otro valor: queda en `reporte` y el log lo marca como error. No se frena el arranque porque `frontends` es la única entrada: un error de tipeo dejaría a todos sin sitio. Por eso la activación termina mirando el encabezado.

Alternativa descartada: una variable de build. Volver atrás exigiría reconstruir los cuatro frontends con los alumnos afectados.

### 4. HSTS por 30 días, sin subdominios

`Strict-Transport-Security: max-age=2592000`. nginx no lo manda; antes de desplegar se comprueba con `curl -I` que el proxy tampoco. Sin `includeSubDomains` ni `preload`, porque otros subdominios pueden no tener HTTPS. El plazo es moderado porque los navegadores lo recuerdan aunque después se quite; con todo estable se puede subir a un año.

nginx no hereda los encabezados del `server` cuando una `location` define los suyos: hay que repetirlo en `/pyodide/` y en `/aislado/`.

## Risks / Trade-offs

- **Algo no previsto se bloquea.** → Dos semanas en reporte, y volver es cambiar `CSP_MODO` y volver a desplegar.
- **Las dos semanas empiezan antes de tiempo.** Los avisos anteriores a este cambio traen los de los propios recuadros. → Se cuentan desde que se despliega esta versión.
- **El bloqueo también corta cosas a propósito.** Dentro del contenido del docente dejan de abrirse los enlaces a otros sitios, y en los enunciados dejan de verse las imágenes externas. Sus avisos son esperados, no falsos positivos. → La guía lo dice, y si aparecen en contenido real se avisa al docente antes de activar.
- **`VITE_API_URL` con otro dominio.** La política no lo incluye y el bloqueo cortaría toda la API. → `generar-csp.sh` agrega ese origen a `connect-src`.
- **WebKit no avisa lo que pasa dentro de `srcdoc`.** → Con el marco ya no hay `srcdoc` en producción. Lo demás se prueba a mano en los tres navegadores.
- **Clerk y el editor de código no están medidos en modo bloqueante.** → Tienen su tarea. El inicio de sesión necesita una clave de Clerk de prueba.
- **HSTS no permite saltear un certificado vencido.** → EasyPanel lo renueva solo; hay que vigilar el vencimiento.
- **`document.write` está desaconsejado.** → Se usa solo en el marco, en un documento vacío, y anda en los tres navegadores.

## Migration Plan

1. Mergear y desplegar la change `avisos-csp-sin-datos-del-alumno`.
2. Desplegar `frontends` con esta versión, sin `CSP_MODO`. Comprobar «Probar» en Python y una bienvenida del campus.
3. Durante dos semanas, revisar los avisos en Sentry. Un falso positivo se corrige en `generar-csp.sh` y las dos semanas vuelven a empezar.
4. Matías carga `CSP_MODO=bloqueo` en `frontends` y lo vuelve a desplegar, sin alumnos conectados. Comprobar el encabezado, el inicio de sesión, «Probar» y el campus.

**Volver atrás:** `CSP_MODO=reporte` y volver a desplegar.

## Open Questions

- `docker restart` conserva la variable anterior (probado): el contenedor se tiene que crear de nuevo. Falta que Matías confirme que en EasyPanel alcanza con desplegar.
