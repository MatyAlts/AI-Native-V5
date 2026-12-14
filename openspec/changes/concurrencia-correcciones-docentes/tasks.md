# Tasks

## 0. Mockups (gate de diseño, antes de cualquier código)

- [x] 0.1 Crear `mockups/` con HTML local (importa `design-system/tokens.css` y `brand.js`) para: cartel "X la está corrigiendo" dentro del formulario de corrección, y diálogo de choque (variantes con email y "Otro docente"); README con `Approval: pending`. Verificar: los archivos abren en el navegador.
- [x] 0.2 Renderizar cada mockup a 390x844 y 1440x900, guardar las capturas en `mockups/previews/` y registrar `Preview: rendered` en `design.md`. Verificar: capturas inspeccionadas sin defectos obvios.
- [x] 0.3 Presentar los mockups a Neyén y registrar `Approval: approved (<fecha>, by user)` en `design.md` y en el README. Verificar: aprobación explícita en la conversación. **No avanzar a 1 sin esto.**

## 1. Base de datos

- [x] 1.1 Migración `apps/evaluation-service/alembic/versions/20261214_0001_concurrencia_correcciones.py` (down_revision `20261028_0001`): `calificaciones.version` (NOT NULL default 1), `calificaciones.graded_by_email` (TEXT NULL), tabla `presencias_correccion` con UNIQUE `(entrega_id, user_id)` y RLS ENABLE + FORCE + policy por tenant. Verificar: `upgrade` y `downgrade` limpios contra Postgres local, y `make check-rls` en verde.
- [x] 1.2 Modelos: `version` y `graded_by_email` en `Calificacion`; modelo `PresenciaCorreccion` en `models/`. Verificar: los tests unitarios existentes de evaluation-service siguen verdes.

## 2. Back: concurrencia optimista (spec correccion-grading)

- [x] 2.1 Test primero: PATCH con `expected_version` viejo → 409 `calificacion_modificada` con la calificación vigente y sin cambios en la base; PATCH con la versión correcta → aplica y sube la versión; PATCH sin `expected_version` → aplica como antes. Verificar: tests en rojo antes de 2.2.
- [x] 2.2 `CalificacionUpdate.expected_version` opcional y `recalificar_entrega` con UPDATE condicional por versión (D1), escribiendo `graded_by_email`. Verificar: tests de 2.1 en verde.
- [x] 2.3 Test + implementación: POST sobre entrega ya calificada → 409 `calificacion_existente` con la calificación existente; POST nuevo → `version=1` y `graded_by_email` del caller. `CalificacionOut` expone `version` y `graded_by_email`. Verificar: tests en verde y los tests previos del POST/PATCH sin regresiones.
- [x] 2.4 Test de carrera real contra Postgres (dos PATCH concurrentes con la misma `expected_version`: uno aplica, el otro 409). Verificar: test de integración en verde.

## 3. Back: presencia (spec correccion-presencia)

- [x] 3.1 Tests primero: PUT registra y devuelve a los otros presentes sin incluir al caller; un aviso de hace más de 90 s no se lista; PUT repetido no duplica; DELETE responde 204 aunque no haya fila; docente de otra comisión → 404; dueño de la entrega → 404; aislamiento por tenant. Verificar: tests en rojo.
- [x] 3.2 Rutas `PUT`/`DELETE /api/v1/entregas/{id}/presencia` según D7 y D8, con limpieza de filas de más de 10 min de esa entrega. Verificar: tests de 3.1 en verde; la ruta cae bajo el prefijo `/api/v1/entregas` ya presente en el ROUTE_MAP.
- [x] 3.3 Documentar los endpoints nuevos y el 409 con objeto en `docs/servicios/evaluation-service.md`. Verificar: el doc nombra los dos códigos de 409 y la ventana de 90 s.

## 4. Front: aviso de choque

- [x] 4.1 `lib/api.ts`: tipos `version`/`graded_by_email` en `Calificacion`, `expected_version` en el PATCH, error tipado que expone el `detail` del 409. Mover `recalificarEntrega` de `CorreccionesView.tsx` a `entregasDocenteApi.recalificar` (FOLLOW-UP ya anotado en el código). Verificar: `pnpm typecheck` en web-teacher.
- [x] 4.2 Test primero (vitest): 409 del POST con calificación posterior a `submitted_at` → muestra el diálogo y no guarda; anterior → PATCH silencioso con `expected_version`; 409 del PATCH en re-edición → diálogo; "Reemplazar" → PATCH con la versión del 409; "Dejar su nota" → recarga. Verificar: tests en rojo.
- [x] 4.3 Implementar D4 y D5 en `handleCalificar` y `handleRecalificar`, sacando el fallback mudo, con el `Modal` de `@platform/ui` según el mockup aprobado. Un 409 sin `calificacion` (back viejo) recarga y pregunta. Verificar: tests de 4.2 en verde, y `grep` de otros usos del `detail` de 409 de calificar sin regresiones.

## 5. Front: cartel de presencia

- [x] 5.1 Test primero: el hook hace PUT al montar y cada 30 s (timers falsos), DELETE al desmontar, y el cartel aparece con los emails de la respuesta y desaparece cuando la lista llega vacía; un error del PUT no muestra nada ni rompe el formulario. Verificar: tests en rojo.
- [x] 5.2 `usePresenciaCorreccion` + cartel en el formulario de corrección según el mockup aprobado (D9: `useCallback`, `keepalive` en `pagehide`). Verificar: tests de 5.1 en verde.
- [x] 5.3 Actualizar `helpContent.correcciones` con una línea sobre el cartel y el aviso de choque. Verificar: la ayuda de Correcciones lo menciona.

## 6. Verificación integrada

- [x] 6.1 Suite de evaluation-service y vitest de web-teacher completas, comparando los rojos contra `origin/main` (rojos ambientales conocidos). Verificar: cero regresiones nuevas.
- [x] 6.2 Prueba local con dos sesiones de docente sobre la misma entrega: cartel en las dos, choque al guardar con diálogo, re-entrega sin diálogo. Capturas a 390x844 y 1440x900 en `mockups/verify/` comparadas con los mockups aprobados; registrar `Visual verify` en `design.md`. Verificar: capturas y lista de diferencias por prioridad.
- [x] 6.3 `openspec validate concurrencia-correcciones-docentes --strict`. Verificar: sin errores.

## Workflow follow-up

- Commit y push de `feat/concurrencia-correcciones`, PR a `main` (lo mergea Neyén).
- Deploy en orden: migración → evaluation-service → web-teacher (design.md, Migration Plan).
- Después del deploy, probar con dos cuentas docentes reales en prod.
- Archivar el change.
