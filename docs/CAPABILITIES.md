# Capacidades de la plataforma

Catálogo de lo que la plataforma hace hoy, por tipo de usuario, con el servicio y el
código que lo implementa. Para el detalle técnico de cada servicio, ver
[`docs/servicios/`](servicios/README.md); para los invariantes, [`CLAUDE.md`](../CLAUDE.md);
para lo que la plataforma deliberadamente no hace, [`limitaciones-declaradas.md`](limitaciones-declaradas.md).

## Alumno (`web-student`)

| Capacidad | Dónde |
|---|---|
| Campus por materia: bienvenida, unidades con introducción y TPs (HU-035) | `routes/curso.$comisionId.tsx`, `routes/curso.$comisionId.unidad.$unidadId.tsx` |
| «¿Estás listo para el TP?»: declaración por unidad antes de empezar sus TPs, también controlada en el servidor (HU-085, HU-089) | `lib/declaracionUnidad.ts`; `academic-service`, `evaluation-service`, `tutor-service` |
| Resolver ejercicios en orden dentro de un TP; un episodio por ejercicio | `routes/materia.$id.tsx`, `routes/episodio.$id.tsx` |
| Editor con ejecución y pruebas en el navegador para Python (Pyodide) y PSeInt (intérprete propio, ADR-064/065) | `apps/web-student`, `packages/pseint` |
| Ejecución de Java en el servidor, en contenedores efímeros sin red ni privilegios (ADR-060) | `execution-service` |
| Tutor socrático por SSE, con guardarraíles y detección de intentos adversos (ADR-019, ADR-043) | `tutor-service` |
| Cierre del episodio con aviso si quedan pruebas sin pasar (HU-063) y reflexión metacognitiva posterior (ADR-035) | `pages/EpisodePage.tsx`, `routes/reflexiones.tsx` |
| Entregas de TP, notas y progreso | `routes/mis-notas.tsx`, `routes/progreso.tsx`; `evaluation-service` |
| «Errores de la plataforma»: reporte al docente (HU-076) | `POST /api/v1/pedidos-ayuda` |
| Instrumentos de investigación (cuestionario, pretest, test de transferencia) | `routes/instrumentos.tsx`; `academic-service` |
| Salir de una comisión conservando su trabajo (HU-096) | `DELETE /api/v1/comisiones/{id}/inscripcion` |

## Docente (`web-teacher`)

| Capacidad | Dónde |
|---|---|
| Armar el campus: bienvenida y unidades con HTML aislado en un iframe (HU-033) y plantillas de campus por materia (HU-036) | `routes/campus.tsx`; `packages/ui/src/components/HtmlAislado.tsx` |
| Unidades, trabajos prácticos versionados y templates por materia (ADR-016) | `routes/unidades.tsx`, `routes/tareas-practicas.tsx`, `routes/templates.tsx` |
| Banco de ejercicios: manual, desde YAML o generado con IA, con casos de prueba (ADR-047 a 049) | `routes/ejercicios.tsx` |
| Corrección de entregas, con corrección asistida por IA y cupo propio (HU-108) | `routes/correcciones.tsx`; `evaluation-service`, `execution-service` |
| Progresión de la cohorte y drill-down por alumno | `routes/progression.tsx`, `routes/student-longitudinal.tsx` |
| Niveles N1–N4 de un episodio y su línea de tiempo | `routes/episode-n-level.tsx`, `routes/episode-timeline.tsx` |
| Cuartiles y alertas por z-score contra la cohorte, con umbral de privacidad N ≥ 5 (ADR-022) | `routes/cohort-quartiles.tsx`; `analytics-service` |
| Intentos adversos de la cohorte (ADR-037) | `routes/cohort-adversarial.tsx` |
| Cola de revisión humana de clasificaciones (ADR-062) | `routes/revision-cola.tsx`; `classifier-service` |
| Estudio de codificación ciega y entrenamiento de codificadores (ADR-063) | `routes/interrater.tsx`, `routes/entrenamiento-recalibracion.tsx` |
| Acuerdo inter-jueces histórico y kappa | `routes/interrater-admin.tsx`, `routes/kappa.tsx` |
| Instrumentos agregados por cohorte | `routes/instrumentos-cohorte.tsx` |
| Export académico anonimizado y planilla para Moodle (HU-115) | `routes/export.tsx`; `analytics-service`, `evaluation-service` |
| Errores de la plataforma reportados por alumnos | `routes/pedidos-ayuda.tsx` |

## Administración (`web-admin`)

| Capacidad | Dónde |
|---|---|
| Jerarquía académica: universidades, facultades, carreras, planes, materias, períodos y comisiones (1 universidad = 1 tenant) | `src/pages/*Page.tsx`; `academic-service` |
| Importación masiva por CSV, incluidas inscripciones (ADR-029) | `src/pages/BulkImportPage.tsx` |
| Claves BYOK por materia o tenant, cifradas con AES-256-GCM (ADR-038 a 040) | `src/pages/ByokPage.tsx`; `ai-gateway` |
| Auditoría de la cadena del CTR de un episodio (ADR-031) | `src/pages/AuditoriaPage.tsx`; `ctr-service` |
| Eventos de gobernanza entre cohortes, clasificaciones y pedagogía | `src/pages/GovernanceEventsPage.tsx`, `ClasificacionesPage.tsx`, `PedagogiaPage.tsx` |

## Capacidades transversales

| Capacidad | Dónde |
|---|---|
| CTR: cadena SHA-256 append-only por episodio, 8 particiones en Redis Streams (ADR-010) | `ctr-service` |
| Attestation Ed25519 externa de cada episodio cerrado, eventualmente consistente (ADR-021) | `integrity-attestation-service` |
| Clasificación N4: etiquetador de eventos versionado, 3 coherencias en 5 métricas, árbol de apropiación con `classifier_config_hash` determinista | `classifier-service` |
| Juez semántico con regla trivaluada y abstención por traza insuficiente (ADR-062) | `classifier-service` |
| Clasificación diferida cuando la traza todavía no llegó (HU-050, HU-051) | `classifier-service/services/barrido.py` |
| RAG sobre pgvector para el tutor | `content-service` |
| Prompts versionados por hash | `governance-service`, `ai-native-prompts/` |
| Proxy de LLM con presupuesto por tenant, caché, fallback y BYOK | `ai-gateway` |
| Identidad: Clerk en producción, headers firmados por el gateway, Casbin por servicio | `api-gateway`, `academic-service/seeds/casbin_policies.py` |
| Multi-tenancy con RLS forzado (ADR-001) | todas las bases; `make check-rls` |
| Observabilidad: OpenTelemetry, structlog, health checks reales, Sentry | `packages/observability` |
| Export a estándares Caliper 1.2 y xAPI 1.0.3 | `analytics-service/routes/export_standards.py` |

## Capacidades implementadas y apagadas

Existen en el código, con tests, pero están desactivadas por feature flag hasta que se
cumpla su condición de validación. Ver [`limitaciones-declaradas.md`](limitaciones-declaradas.md).

| Capacidad | Flag | Condición para activarla |
|---|---|---|
| Override léxico de `anotacion_creada` (ADR-045) | `lexical_anotacion_override_enabled` | κ intercoder sobre anotaciones reales; obliga a `LABELER_VERSION` 2.0.0 |
| Cumplimiento socrático de las respuestas del tutor (ADR-044) | `socratic_compliance_enabled` | κ intercoder sobre respuestas etiquetadas |

## Instrumentos de investigación

Los tres instrumentos del diseño cuasi-experimental (cuestionario de experiencia previa con
IA, pretest de autoeficacia y test de transferencia) tienen el circuito técnico completo:
tablas con RLS, endpoints con umbral de k-anonimato para los resúmenes por cohorte y
pantallas para alumno y docente. Su **contenido** sigue marcado como provisorio
(`[PLACEHOLDER ...]` en
`apps/academic-service/src/academic_service/services/instrumentos_content.py`) hasta su
validación académica; el test `test_catalogo_tiene_marcadores_placeholder` impide que un
ítem provisorio pase por validado. Los protocolos están en [`research/`](research/).
