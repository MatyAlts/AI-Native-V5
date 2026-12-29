# Checklist pre-flight del piloto

Verificaciones antes de que el primer alumno use la plataforma. Un ítem sin
verificar cuenta como no aprobado: se marca `[x]` solo con la evidencia a mano.
Está ordenado por dependencia.

Responsables: `TEC` = equipo técnico, `INV` = investigador responsable,
`DOC` = docentes participantes.

El despliegue se describe en [`../EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md);
el mapa de servicios en [`../MAPA-DEPLOY.md`](../MAPA-DEPLOY.md).

---

## Fase 1 — Infraestructura (T-4 semanas)

- [ ] **Proyecto en EasyPanel con todos los componentes de la tabla de §2 del
  runbook de deploy** (`TEC`). Incluye `execution-service` y
  `execution-runner` si se va a ejecutar Java o corregir con IA.
- [ ] **Dominio con TLS para `frontends`** (`TEC`). Si los frontends usan
  `VITE_API_URL`, también para el api-gateway.
- [ ] **Ningún otro servicio con dominio público**; el `execution-runner`
  nunca (`TEC`).
- [ ] **Postgres con las 4 bases** `academic_main`, `ctr_store`,
  `classifier_db`, `content_db` y un usuario por plano (`TEC`). Las crea
  `infrastructure/postgres/init-dbs.sql`, que exige `ACADEMIC_DB_PASSWORD`,
  `CTR_DB_PASSWORD`, `CLASSIFIER_DB_PASSWORD` y `CONTENT_DB_PASSWORD`. En un
  volumen ya creado, verificar con `scripts/check-default-db-passwords.sh <host>`.
  Si `init-dbs.sql` falla en el primer arranque, **borrar el volumen** antes de
  reintentar: con solo reiniciar, Postgres levanta sano pero sin usuarios ni
  bases.
- [ ] **RLS activo** (`TEC`). En cada base:
  `SELECT tablename FROM pg_tables WHERE schemaname='public' AND NOT rowsecurity;`
  y revisar que ninguna tabla con `tenant_id` aparezca. `make check-rls`
  hace la verificación estática sobre el código.
- [ ] **Migraciones al día** en las 4 bases (`TEC`):
  `SELECT version_num FROM alembic_version;` coincide con la última migración
  de cada servicio (`apps/<svc>/alembic/versions/`). El evaluation-service
  usa su propia tabla `alembic_version_evaluation` en `academic_main`.
- [ ] **Redis con AOF** (`redis-cli CONFIG GET appendonly` → `yes`) y
  `maxmemory-policy noeviction` (`TEC`).
- [ ] **Backup automatizado corriendo y restore probado** (`TEC`). Ver la
  `docs/runbooks/backups-y-restauracion.md`: el usuario `backup_user` hay que
  crearlo con `BYPASSRLS`, el backup se cifra con `age` y el ensayo de
  restauración tiene que estar anotado en el registro.
- [ ] **Copia fuera del host** (`REMOTE_BACKUP_URL` con `aws` o `rclone`
  instalados) (`TEC`).

## Fase 2 — Identidad (T-3 semanas)

- [ ] **Clerk configurado** (`TEC`): `VITE_CLERK_PUBLISHABLE_KEY` como Build
  Arg de `frontends`; en el api-gateway `AUTH_PROVIDER=clerk`, `JWT_ISSUER`,
  `JWT_JWKS_URI`.
- [ ] **`DEV_TRUST_HEADERS=false` en el api-gateway** (`TEC`).
- [ ] **`/health/ready` del api-gateway en 200** (su check crítico es el JWKS).
- [ ] **`DEMO_TENANT_ID` del gateway = tenant del piloto** (`TEC`). Con Clerk
  es el tenant que se asigna a todo usuario.
- [ ] **`CLERK_ADMIN_EMAILS`** con las cuentas que administran (`TEC` + `INV`).
- [ ] **Docentes con fila en `usuarios_comision`** para su comisión (`INV`).
  Con Clerk toda cuenta trae `estudiante,docente`: el permiso real es la
  membresía, no el rol.
- [ ] **`ACADEMIC_DB_URL` cargada en ctr-service y classifier-service** (`TEC`).
  Sin ella los docentes reciben 503 en auditoría y revisión.

## Fase 3 — Servicios y secretos (T-2 semanas)

### Secretos

- [ ] **Credenciales del proveedor LLM** en el ai-gateway (`LLM_PROVIDER` y la
  clave correspondiente) (`TEC` + `INV`).
- [ ] **`DEFAULT_MONTHLY_BUDGET_USD`** acordado con el investigador (`INV`).
- [ ] **`BYOK_MASTER_KEY`** generada y guardada en el gestor de secretos (`TEC`).
- [ ] **`EXPORT_WORKER_SALT`** generado con `openssl rand -hex 32` y guardado en
  el gestor del grupo de investigación (`INV`). Es el salt que realmente
  anonimiza los exports: sin él no se pueden cruzar exports entre cortes.
- [ ] **Contraseñas de Postgres, Redis y MinIO** distintas de las de desarrollo
  (`TEC`).
- [ ] Si se corrige con Active-IA: **`ACTIVEIA_MASTER_KEY`** generada (`TEC`).

### Servicios

- [ ] **`ENVIRONMENT=production` en todos** (`TEC`).
- [ ] **URL internas cargadas** en cada servicio (§5.3 del runbook de deploy).
  Una URL faltante apunta al propio contenedor y falla recién en la primera
  llamada.
- [ ] **CTR en un solo esquema de workers**: `ctr-service` en `server` con una
  réplica, o en `http` con `ctr-worker-0..7` de una réplica cada uno. Nunca
  los dos (`TEC`).
- [ ] **governance-service sirve el prompt del tutor** de la versión
  `DEFAULT_PROMPT_VERSION` y, si se corrige con motor `nativa`, el de
  corrección (`TEC`).
- [ ] **content-service con `EMBEDDER=gemini` y `GEMINI_API_KEY`** (`TEC`).
- [ ] **`/health/ready` en 200** en cada servicio (`TEC`).
- [ ] **Features en sombra apagadas**: `SOCRATIC_COMPLIANCE_ENABLED`,
  `LEXICAL_ANOTACION_OVERRIDE_ENABLED`, `GUARDRAIL_MODIFIER_ENABLED` en `false`
  (`TEC`).
- [ ] **Ejecución**: runner arrancado con `JAVA_IMAGE`/`PYTHON_IMAGE` por
  digest, `scripts/verificar-despliegue-ejecucion.sh` sin fallas en el host,
  `INTERNAL_SERVICE_TOKEN` igual en execution-service y tutor-service, y
  `EXECUTION_ENABLED` decidido explícitamente (`TEC`).
- [ ] **Corrección con IA**: `CORRECCION_MOTOR` decidido (`nativa` o
  `activeia`) (`TEC` + `INV`).
- [ ] **Frontends construidos** y accesibles en `/`, `/teacher/` y `/admin/`
  (`TEC`).

## Fase 4 — Observabilidad (T-2 semanas)

No hay Prometheus ni Grafana en este despliegue.

- [ ] **Sentry** con DSN en los servicios y Build Arg `VITE_SENTRY_DSN` en los
  frontends, o decisión explícita de no usarlo (`TEC`).
- [ ] **Acceso a los logs** de cada servicio en EasyPanel para quien esté de
  guardia (`TEC`).
- [ ] **Consultas del README del piloto** («Qué mirar durante el piloto»)
  probadas una vez contra la base real (`TEC`).

## Fase 5 — Verificación funcional (T-1 semana)

Con una cuenta de prueba, antes de que entre un alumno real:

- [ ] **Login** como alumno y como docente (`TEC` + `INV`).
- [ ] **Abrir un episodio** y recibir respuesta del tutor por streaming (`INV`).
- [ ] **Ejecutar código** en el editor (Python en el navegador; Java por el
  servidor si está habilitado) (`INV`).
- [ ] **Los eventos llegan a `ctr_store`** (`SELECT count(*) FROM events WHERE
  episode_id = '<id>';`) (`TEC`).
- [ ] **Cerrar el episodio** y que quede clasificado (`GET
  /api/v1/classifications/...` o la vista del docente); si no, revisar
  `clasificaciones_pendientes` (`INV`).
- [ ] **Verificar la cadena** del episodio desde la auditoría del web-admin
  (`POST /api/v1/audit/episodes/{id}/verify`) (`TEC`).
- [ ] **El hash del classifier** que reporta el servicio coincide con el
  vigente: `GET /api/v1/classifier/config-hash` del classifier-service, desde
  la red interna, devuelve `tree_version` y `classifier_config_hash` (`TEC`).
- [ ] **Backup del día** presente después de la primera noche (`TEC`).

## Fase 6 — Preparación pedagógica (T-1 semana)

- [ ] **Docentes capacitados** (`INV`). Guía en `guia-capacitacion-docente.docx`.
- [ ] **Cada docente ve su comisión** en el panel (`DOC`).
- [ ] **Unidades, campus y trabajos prácticos cargados** y publicados (`DOC`).
- [ ] **Materiales de cátedra subidos** si se usa RAG, y una pregunta de prueba
  al tutor que los recupere (`DOC`).

## Fase 7 — Ética y consentimiento (T-1 semana)

- [ ] **Protocolo aprobado por el comité de ética**, con el dictamen por
  escrito (`INV`).
- [ ] **Consentimiento informado** listo para cada alumno (`INV`).
- [ ] **Procedimiento de retiro documentado**: si un alumno pide el borrado,
  runbook I06 (`scripts/olvidar-alumno.py`). Quien lo va a correr tiene las
  credenciales `OLVIDO_ACADEMIC_DB_URL` y `OLVIDO_CTR_DB_URL`, y el
  consentimiento declara los límites de la anonimización (`INV`).
- [ ] **Política de datos comunicada** a los docentes: dónde están los datos y
  qué no pueden hacer con los exports (`INV`).

## Fase 8 — Día 1

- [ ] **Reunión de arranque** con docentes e investigador (`INV` + `DOC`).
- [ ] **Guardia técnica** las primeras horas mirando logs y errores 5xx (`TEC`).
- [ ] **Canal de soporte** para docentes. Los alumnos reportan problemas de la
  plataforma con «Errores de la plataforma» del panel del alumno (`TEC`).

---

## Criterios de go / no-go

**Go** si las fases 1 a 7 están completas o con excepciones justificadas por
escrito.

**No-go** si falta cualquiera de estos:

- Backup automático sin restore probado.
- `DEV_TRUST_HEADERS=true` en el api-gateway.
- Protocolo sin aprobación del comité de ética.
- Algún servicio sin `/health/ready` en 200.
- Proveedor LLM sin credenciales o sin presupuesto.
- `ACADEMIC_DB_URL` faltante en ctr-service o classifier-service.

## Después del piloto

- [ ] Exportar el dataset final con el `EXPORT_WORKER_SALT` del grupo.
- [ ] Backup completo del período, guardado fuera del host.
- [ ] Retención según la política aprobada por el comité de ética.
- [ ] Publicar el `salt_hash` (nunca el salt) si el análisis lo requiere.
- [ ] Si la cohorte no continúa: `EXECUTION_ENABLED=false` y apagar la
  corrección con IA.
