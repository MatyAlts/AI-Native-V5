# Proposal

## Why

La verificación de la cadena de un episodio devuelve tres estados (`estado_cadena`): íntegra, con huecos registrados e inválida. Las dos pantallas que la muestran solo conocen dos y deciden por `valid`. Un episodio al que le falta un evento que la ingesta descartó y dejó registrado aparece como «Cadena rota», igual que una adulteración. Eso se lee como una acusación sobre el alumno y no es lo que pasó.

## What Changes

- Auditoría (panel de administración): la tarjeta de resultado suma el estado «Cadena con huecos registrados», en ámbar, con la lista de huecos (seq, causa, fecha, registro) y una aclaración. Se agrega la fila «Estado de la cadena» en los tres estados.
- Línea de tiempo del episodio (panel docente): la línea de «Verificar cadena criptográfica» suma el mismo estado, con una aclaración corta.
- Sin cambios de backend: los campos ya vienen en la respuesta de `/verify`.

## Capabilities

### New Capabilities
- `estado-de-la-cadena-en-pantalla`: cómo muestran los paneles el resultado de verificar la cadena de un episodio.

### Modified Capabilities
<!-- Ninguna. -->

## Impact

- `apps/web-admin`: `pages/AuditoriaPage.tsx`, `lib/api.ts` (tipos), ayuda de la página, tests.
- `apps/web-teacher`: `views/EpisodeTimelineView.tsx`, `lib/api.ts` (tipos), tests.
- Sin migración, sin cambios en ctr-service.
