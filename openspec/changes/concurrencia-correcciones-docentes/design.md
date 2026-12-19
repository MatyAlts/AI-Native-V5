# Design

## Context

Ver `proposal.md` (Why). Estado relevante del código (origin/main `f09c91bc`):

- `calificaciones` vive en `academic_main` y su schema se extiende desde `apps/evaluation-service/alembic/` (precedente: `20260711_0001_calificacion_updated_at.py`). Última revisión: `20261028_0001`.
- Hay dos escritores de calificaciones: `calificar_entrega` (POST, `routes/entregas.py`) y `recalificar_entrega` (PATCH). Ninguno bloquea la fila ni compara versión.
- El front tiene dos caminos de guardado en `CorreccionesView.tsx`: `handleCalificar` (con el reintento 409→PATCH) y `handleRecalificar` (re-edición de una nota puesta).
- La identidad que llega al servicio es `User(id, tenant_id, email, roles)`. No hay nombres.
- evaluation-service **no** usa Redis: no hay cliente ni `REDIS_URL` en prod.
- `_assert_comision_visible` deja pasar al dueño de la entrega y a los roles de supervisión. Con Clerk, toda cuenta trae `docente`, así que el permiso Casbin solo no distingue alumno de docente.

## Goals / Non-Goals

**Goals:**
- Que ninguna nota se pise sin que el docente lo decida.
- Un aviso de quién está corrigiendo, sin infraestructura nueva.

**Non-Goals:**
- Bloqueo duro o "tomar" una entrega.
- Mostrar la presencia en la lista de entregas (solo dentro del formulario de corrección).
- Edición colaborativa o fusión de notas.
- Resolver nombres de docentes. Se muestra el email.
- Proteger el flujo "Corregir todo con IA" más allá de lo que da el POST. Ese flujo usa el mismo `POST /calificar`, así que hereda el 409 con datos, pero su UI masiva no se rediseña acá.

## Decisions

### D1. Versión entera, no `updated_at`, como token de concurrencia
Se agrega `calificaciones.version INTEGER NOT NULL DEFAULT 1`. El PATCH hace `UPDATE ... SET version = version + 1 WHERE entrega_id = :id AND version = :expected` y, si no afectó filas, responde 409. Así la comparación y la escritura son atómicas sin `SELECT ... FOR UPDATE`.
- *Alternativa:* comparar `updated_at`. Es NULL hasta la primera re-calificación (habría que caer a `graded_at`) y depende de que el timestamp viaje exacto por JSON. El entero es más simple de razonar y de testear.
- *Alternativa:* `SELECT ... FOR UPDATE`. Serializa las escrituras, pero no detecta que el docente B decidió sobre una nota que ya no existe, que es el problema real.

### D2. `expected_version` opcional
Sin `expected_version` el PATCH se comporta como hoy (último gana) e igual incrementa la versión. Hay clientes fuera del web-teacher que podrían llamarlo (sin verificar: el MCP de Moodle). Hacerlo obligatorio los rompería. El web-teacher lo manda siempre.

### D3. El 409 trae la calificación vigente
Los dos 409 (`calificacion_existente` del POST y `calificacion_modificada` del PATCH) devuelven `detail = {code, message, calificacion: {nota_final, version, graded_by_email, graded_at, updated_at}}`. `message` conserva un texto legible para clientes que mostraban el `detail` como string.

**Hallazgo del apply (14/12):** en el choque más común (los dos docentes califican una entrega `submitted` por primera vez), el segundo `POST /calificar` no recibía el 409 sino un **422** "Solo se puede calificar entregas en 'submitted' (estado actual: 'graded')": el chequeo de estado iba antes que el de calificación existente. El front lo mostraba como error crudo. El reintento mudo 409→PATCH pisaba la nota solo en la re-entrega y en la re-edición. Por eso el POST ahora mira primero si ya hay calificación (409 con datos) y después el estado. Además, si dos POST pasan el chequeo a la vez, el `UNIQUE(entrega_id)` frena al segundo y se responde el mismo 409 con la ganadora.

### D4. Re-entrega vs choque: se decide en el front por fechas
Ante el 409 del POST, el front compara la fecha de la calificación existente (`updated_at ?? graded_at`) con `entrega.submitted_at`:
- **Anterior a la última entrega** → es la nota vieja de una re-entrega (el caso para el que existía el fallback). Se hace PATCH con `expected_version` de la respuesta, sin preguntar.
- **Posterior** → otro docente ya corrigió esta entrega. Se muestra el diálogo de choque.

Se decide en el front porque es ahí donde se sabe qué vio el docente. El back sigue siendo el que garantiza que no se pise a ciegas: aun en el camino silencioso, el PATCH lleva versión.

### D5. Diálogo de choque
Texto: *"<email | Otro docente> ya la corrigió con un <nota> <hace X min>."* Dos acciones:
- **"Reemplazar con mi nota"** → PATCH con la `version` que trajo el 409. Si en el medio cambió otra vez, vuelve a aparecer el diálogo con los datos nuevos.
- **"Dejar su nota"** → descarta lo que cargó el docente y recarga la entrega para mostrar la nota vigente.

Usa el `Modal` de `@platform/ui` (regla del repo). El texto final y la disposición salen del mockup aprobado.

### D6. `graded_by_email`
Columna `TEXT NULL` en `calificaciones`, escrita con `user.email` en POST y PATCH. Las filas viejas quedan NULL y el front dice "Otro docente". No se rellenan desde otra fuente: no hay fuente confiable dentro del servicio.

### D7. Presencia en una tabla de Postgres
Tabla `presencias_correccion` en `academic_main`:
`tenant_id`, `entrega_id` (FK a entregas, `ON DELETE CASCADE`), `user_id`, `email`, `desde`, `ultimo_aviso`, con `UNIQUE (entrega_id, user_id)` y RLS `ENABLE` + `FORCE` + policy por tenant, misma receta que `pedidos_ayuda`.
- `PUT /presencia`: `INSERT ... ON CONFLICT (entrega_id, user_id) DO UPDATE SET ultimo_aviso = now()`. `desde` se reinicia si el registro anterior ya había vencido. Después lee los otros con `ultimo_aviso > now() - interval '90 seconds'`. Usa la hora del servidor de base, no la del cliente.
- `DELETE /presencia`: borra la fila propia y responde 204 siempre.
- Limpieza: cada `PUT` borra las filas de **esa entrega** con `ultimo_aviso` de más de 10 minutos. La tabla no crece con el tiempo y no hace falta un worker.
- *Alternativa descartada:* Redis con TTL, que es lo natural para datos que vencen solos, pero obliga a cablear Redis en el servicio y a cargar `REDIS_URL` con contraseña en EasyPanel (Neyén eligió la base el 14/12).
- Carga: un `UPSERT` y un `SELECT` por docente con una entrega abierta cada 30 s. Con las comisiones del piloto es despreciable.

### D8. Quién puede anunciar presencia
`require_permission("calificacion", "create")` + `_assert_comision_visible`, como calificar. Además se rechaza con 404 al **dueño** de la entrega, que `_assert_comision_visible` deja pasar: un alumno no tiene nada que anunciar y su email no debe aparecerle a un docente como "corrigiendo".

### D9. Front: latido de 30 s y vencimiento de 90 s
Un hook `usePresenciaCorreccion(entregaId)` en el formulario de corrección:
- `PUT` al montar y cada 30 s; con la respuesta actualiza la lista de otros.
- `DELETE` al desmontar o cambiar de entrega, y con `fetch(..., { keepalive: true })` en `pagehide`.
- Con la pestaña oculta el navegador puede espaciar los timers a 1 por minuto. Por eso el vencimiento es de 90 s y no de 60: un docente con la pestaña en segundo plano sigue contando.
- Errores del latido: se ignoran en silencio. La presencia es un aviso; si falla, no se muestra el cartel y nada más.
- El `fetchFn` va memoizado con `useCallback` (gotcha del repo: closures inline en deps de `useEffect` generan loops de requests).

## Risks / Trade-offs

- [El 409 cambia de `detail` string a objeto] → Un cliente que mostraba el `detail` crudo va a mostrar un objeto. Mitigación: `message` legible dentro del objeto. Se revisan los usos de ese `detail` en web-teacher (`grep`) en las tasks.
- [Los relojes de cliente y servidor difieren] → D4 compara dos fechas del servidor (`graded_at`/`updated_at` y `submitted_at`), no la hora local. El "hace X min" del diálogo es solo texto.
- [El cartel llega tarde] → Hasta 30 s para aparecer y hasta 90 s para irse. Aceptado: el aviso de choque al guardar cubre lo que el cartel no alcance.
- [El email expone quién corrige a otros docentes de la comisión] → Solo lo ven docentes que ya pueden ver y calificar esa entrega (D8). Es el mismo círculo que ve la nota.
- [`ON DELETE CASCADE` sobre entregas] → Las entregas usan borrado lógico, así que en la práctica el cascade no se dispara. Las filas de presencia de una entrega borrada vencen solas.

## Migration Plan

1. Migración Alembic de evaluation-service `20261214_0001`: `version` (default 1, las filas existentes quedan en 1), `graded_by_email` NULL, y la tabla `presencias_correccion` con RLS. Downgrade: borra las dos columnas y la tabla.
2. Deploy: migración → evaluation-service → web-teacher. El orden importa: un front nuevo contra un back viejo recibiría el 409 viejo (string) y no podría decidir entre re-entrega y choque. Por eso el front trata un 409 sin `calificacion` como antes: recarga la calificación y pregunta.
3. Rollback: volver a la imagen anterior de los dos servicios. Las columnas nuevas son compatibles hacia atrás (el código viejo las ignora), así que no hace falta bajar la migración.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-14). Dos piezas nuevas: cartel de presencia y diálogo de choque.
- Mockups: `openspec/changes/concurrencia-correcciones-docentes/mockups/`
- Approval: approved (2026-12-14, by user)
- Preview: rendered (2026-12-14, `mockups/previews/`, 4 estados × 390x844 y 1440x900, Chrome headless)
- Visual verify: passed (2026-12-14, escritorio 1568x713; `mockups/verify/`). Dos docentes reales (docente01 y docente02) sobre la misma entrega, con academic, evaluation y api-gateway locales contra Postgres:
  - Presencia: cada uno ve el email del otro en el cartel (`presencia-docente0*.png`).
  - Choque al publicar: 02 publica 7, 01 publica 4 y ve el aviso con Su nota 7 / Tu nota 4; la base sigue en 7 v1 hasta que 01 elige "Reemplazar" (queda 4 v2, firmada por docente01) (`choque-al-publicar.jpg`).
  - Choque al re-calificar: 02, con su 7 en pantalla, guarda 9 y ve el aviso con la nota 4 de 01; "Dejar su nota" no escribe nada (sigue 4 v2) (`choque-al-recalificar.jpg`).
  - Re-entrega: tras re-entregar, publicar 6 se guarda sin aviso (6 v3).
  - Sin diferencias con los mockups aprobados. No revisado: 390x844 (el panel de corrección ya no es responsive en celular, deuda previa) ni la carga inicial en consola (se empezó a registrar después de cargar).
