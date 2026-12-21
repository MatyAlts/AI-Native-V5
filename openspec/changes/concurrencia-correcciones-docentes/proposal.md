# Proposal

## Why

Hoy, si dos docentes corrigen la misma entrega a la vez, **queda la nota del último que guarda y nadie se entera**. El back responde 409 al segundo `POST /calificar`, pero `CorreccionesView.tsx` atrapa ese 409 y reintenta con `PATCH /calificacion`, que pisa la nota sin comparar contra lo que el docente vio. La única huella es una línea `tp_recalificada` en el log del servidor. Con varias comisiones con más de un docente, es cuestión de tiempo que una nota se pierda sin que nadie lo sepa.

## What Changes

- **Aviso de choque al guardar (concurrencia optimista).** La calificación lleva un número de versión. El `PATCH /calificacion` acepta `expected_version`: si no coincide con la versión actual, responde 409 con la nota vigente, quién la puso y cuándo. El front muestra *"<email> ya la corrigió con un 7 hace 2 min. ¿La reemplazás?"* en vez de sobrescribir.
- **Se elimina el reintento mudo 409→PATCH** del front. El 409 del `POST /calificar` trae la calificación existente. Si es anterior a la última entrega del alumno (re-entrega con sondeo fallido) se actualiza como hoy. Si es posterior, otro docente ya corrigió esta entrega y se muestra el aviso de choque.
- **Se registra el email de quien califica** (`graded_by_email`) en el POST y el PATCH, para poder nombrarlo en el aviso. Las filas viejas quedan sin email y el aviso dice "otro docente".
- **Cartel "<email> la está corrigiendo".** Mientras un docente tiene abierta una entrega para corregir, su navegador avisa al servidor cada 30 s. Los demás docentes que abren esa entrega ven el cartel. Se guarda en una tabla de la base del servicio (no Redis: el servicio no lo tiene cableado). Es solo un aviso: no bloquea nada, y vence solo a los 90 s sin noticias.
- Compatibilidad: `expected_version` es opcional. Un cliente que no lo manda conserva el comportamiento actual (no **BREAKING**).

## Capabilities

### New Capabilities
- `correccion-presencia`: indicador blando de qué docentes tienen abierta una entrega para corregir (heartbeat, vencimiento, visibilidad por comisión).

### Modified Capabilities
- `correccion-grading`: la re-calificación pasa a tener control de concurrencia optimista (versión, 409 con la calificación vigente), el 409 del alta devuelve la calificación existente, y se registra el email de quien califica.

## Impact

- **Back (`apps/evaluation-service`)**: `routes/entregas.py` (`calificar_entrega`, `recalificar_entrega`), `schemas/entrega.py` (`CalificacionUpdate`, `CalificacionOut`), `models/entregas.py` (`Calificacion` + nuevo modelo de presencia), ruta nueva de presencia.
- **Migración Alembic de evaluation-service**: columnas `version` y `graded_by_email` en `calificaciones`, y tabla nueva `presencias_correccion` con RLS por tenant. **El deploy necesita correr la migración.**
- **Front (`apps/web-teacher`)**: `views/CorreccionesView.tsx` (quitar el fallback, diálogo de choque, cartel), `lib/api.ts` (tipos y llamadas nuevas).
- **Visual**: dos piezas nuevas (cartel y diálogo de choque). La política del proyecto es `system-and-mockups`, así que hace falta mockup aprobado antes del apply.
- Sin variables de entorno nuevas ni cambios en EasyPanel más allá del deploy de evaluation-service y del front.
