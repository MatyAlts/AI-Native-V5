# Spec Delta

## Purpose

Define los modos de la política de contenido de los frontends y qué tiene que seguir funcionando en cada uno.

## ADDED Requirements

### Requirement: El modo de la política se elige con un solo valor
El servicio `frontends` SHALL elegir al arrancar entre reportar y bloquear según `CSP_MODO`, sin reconstruir la imagen. Las dos variantes MUST tener las mismas reglas.

#### Scenario: Sin configurar
- **WHEN** el contenedor arranca sin `CSP_MODO` o con `CSP_MODO=reporte`
- **THEN** las páginas llevan `Content-Security-Policy-Report-Only` y no llevan `Content-Security-Policy`

#### Scenario: Bloqueo
- **WHEN** el contenedor arranca con `CSP_MODO=bloqueo`
- **THEN** las páginas llevan `Content-Security-Policy` con las mismas reglas y el mismo destino de avisos, y no llevan la variante de solo reporte

#### Scenario: Valor desconocido
- **WHEN** el contenedor arranca con otro valor
- **THEN** queda en modo reporte y el log muestra un error con los valores válidos

#### Scenario: API en otro dominio
- **WHEN** la imagen se construye con `VITE_API_URL` apuntando a otro dominio
- **THEN** la política permite conectarse a ese origen

### Requirement: Python funciona en los dos modos
El intérprete de Python del navegador SHALL cargar y ejecutar código con la política en reporte y en bloqueo.

#### Scenario: Probar un ejercicio con la política bloqueante
- **WHEN** un alumno prueba un ejercicio de Python con `CSP_MODO=bloqueo`
- **THEN** el intérprete carga y devuelve el resultado de cada caso

### Requirement: El contenido del docente funciona en los dos modos
El recuadro del HTML del docente SHALL ejecutar su JavaScript y ajustar su alto con la política en reporte y en bloqueo.

#### Scenario: Bienvenida con JavaScript y la política bloqueante
- **WHEN** se abre una bienvenida con JavaScript con `CSP_MODO=bloqueo`
- **THEN** el JavaScript corre y el recuadro toma el alto del contenido

### Requirement: Los recuadros conservan su aislamiento
Los recuadros MUST seguir en un origen opaco, sin acceso a la sesión ni a la página, y con las mismas restricciones de red de su contenido. El marco MUST aceptar un solo documento, y solo de la página que lo incluye.

#### Scenario: Acceso a la sesión
- **WHEN** un script del recuadro intenta leer las cookies, el almacenamiento o la página
- **THEN** el navegador lo impide

#### Scenario: Marco abierto directamente
- **WHEN** se abre `/aislado/marco.html` fuera de la plataforma
- **THEN** no acepta contenido y su origen es opaco

#### Scenario: Marco incluido por otro sitio
- **WHEN** otro sitio intenta incluir el marco
- **THEN** el navegador no lo muestra

### Requirement: Los recuadros no generan avisos por sí mismos
Cargar un recuadro con contenido permitido SHALL NOT generar avisos de la política.

#### Scenario: Uso normal en modo reporte
- **WHEN** se carga el intérprete de Python o una bienvenida sin recursos externos
- **THEN** no se manda ningún aviso

### Requirement: El sitio exige HTTPS en las visitas siguientes
nginx SHALL mandar `Strict-Transport-Security` en todas las respuestas de los frontends, sin incluir subdominios.

#### Scenario: Página, Pyodide y marco
- **WHEN** se pide una página, un archivo de `/pyodide/` o el marco
- **THEN** la respuesta trae `Strict-Transport-Security` una sola vez y sin `includeSubDomains`
