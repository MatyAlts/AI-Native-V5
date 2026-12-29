# Activar el email verificado y apagar la firma vieja del gateway

Para quien despliega (EasyPanel). Son dos activaciones independientes. El código
no cambia ningún default: todo se prende cargando variables. Detalle del
mecanismo en [`../servicios/api-gateway.md`](../servicios/api-gateway.md).

En EasyPanel cada app tiene sus propias variables: donde dice "en cada servicio"
hay que cargarla en cada app y redesplegarla. En horario sin alumnos (ver
[`../EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md) §8).

## A. Email verificado

Con `EMAIL_VERIFIED_REQUIRED=true`, **un token sin `email_verified`
verdadero no entra** (401). Si se prende antes de configurar Clerk, **nadie
puede usar la plataforma**, tampoco los admins.

1. Desplegar el api-gateway con esta versión, sin variables nuevas.
2. En el [Dashboard de Clerk](https://dashboard.clerk.com/~/sessions), en la
   instancia que usa producción: **Sessions** → **Customize session token** →
   editor **Claims**. Sumar, sin quitar lo que ya está (el claim `email` es
   obligatorio), y **Save**:

   ```json
   {
     "email": "{{user.primary_email_address}}",
     "email_verified": "{{user.email_verified}}"
   }
   ```

   `{{user.email_verified}}` es un booleano ("Whether the user has a verified
   email address"); va sin `||` ni texto alrededor. Fuente:
   [Customize session tokens](https://clerk.com/docs/guides/sessions/customize-session-tokens)
   y la lista de shortcodes de
   [JWT templates](https://clerk.com/docs/guides/sessions/jwt-templates),
   que valen también para el session token. Si la línea `email` actual usa otro
   shortcode, dejarla como está.
3. Comprobar antes de prender. El session token se renueva cada 60 segundos:
   esperar un par de minutos, entrar a la plataforma y en la consola del
   navegador mirar el claim (no copiar el token a ningún lado):

   ```js
   JSON.parse(atob((await window.Clerk.session.getToken()).split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))).email_verified
   ```

   Tiene que dar `true` (booleano). Probar con un alumno, un docente y un admin.
   Además, reiniciar el api-gateway y usar la app: en su log no tiene que
   aparecer `El token no trae el claim 'email_verified'`.
4. En el api-gateway: `EMAIL_VERIFIED_REQUIRED=true` y redesplegar. (Si el claim
   se llama distinto, además `JWT_EMAIL_VERIFIED_CLAIM=<nombre>`.)
5. Verificar: se puede entrar y abrir un episodio. En el log, cada rechazo
   aparece como `JWT rechazado: EMAIL_VERIFIED_REQUIRED prendido`.

Vuelta atrás: `EMAIL_VERIFIED_REQUIRED=false` y redesplegar el api-gateway.

## B. Apagar la firma vieja

Servicios que verifican la firma: academic, ai-gateway, analytics, classifier,
content, ctr (la app HTTP), evaluation, execution, governance, tutor y, en su
host aparte, integrity-attestation.

1. **Antes.** Todos desplegados con una versión que verifica la firma 2
   (ANV5-AUTH-002), y el mismo `GATEWAY_SHARED_SECRET` en el api-gateway y en
   cada servicio. Si el secreto todavía no está cargado, seguir primero el plan
   de [identidad entre servicios](../servicios/api-gateway.md#identidad-entre-servicios-anv5-auth-003):
   al cargarlo, el servicio pasa a exigir la firma y necesita
   `INTERNAL_SERVICE_TOKEN` (o los tokens por servicio) para las llamadas
   directas. El api-gateway no debe tener `GATEWAY_EMIT_LEGACY_SIGNATURE=false`
   todavía.
2. `GATEWAY_SIGNATURE_ACCEPT_LEGACY=false` **en cada servicio**, de a uno,
   redesplegando y entrando a la plataforma entre uno y otro.
3. Recorrido: los tres frontends, abrir un episodio, mandar un mensaje al tutor,
   cerrarlo, y abrir una entrega como docente. No tiene que haber 401
   `Firma del gateway ausente o invalida`.
4. Recién entonces, `GATEWAY_EMIT_LEGACY_SIGNATURE=false` en el api-gateway.

Vuelta atrás, en orden inverso: primero `GATEWAY_EMIT_LEGACY_SIGNATURE=true` en
el gateway; después `GATEWAY_SIGNATURE_ACCEPT_LEGACY=true` donde haga falta.

## Con el compose de referencia

`infrastructure/docker-compose.prod.yml` pasa estas variables desde
`.env.prod` (plantilla: `infrastructure/env.prod.example`). No incluye
execution ni integrity-attestation. Si `.env.prod` define
`GATEWAY_SHARED_SECRET`, los servicios del compose ahora lo reciben y exigen la
firma: cargar también `INTERNAL_SERVICE_TOKEN`.
