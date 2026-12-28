# Runbook del piloto

Qué hacer cuando algo falla durante el piloto. Cada incidente se registra en
el registro de incidentes del equipo para el análisis posterior; los que
afectan la validez de los datos (I01, I04, I06) llevan además un informe
escrito en `docs/pilot/incidents/INNN-AAAA-MM-DD.md` (crear la carpeta la
primera vez).

## Entorno que asume

La plataforma corre en EasyPanel según
[`../EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md). No hay Kubernetes, ni
canary, ni Prometheus/Grafana en producción: el diagnóstico se hace con los
logs de cada servicio en el panel, Sentry (si hay DSN), SQL directo contra
Postgres y `redis-cli`.

Equivalencias de operaciones:

| Acción | En EasyPanel |
|---|---|
| Ver logs de un servicio | Pestaña de logs del servicio (salen en JSON). |
| Reiniciar / detener un servicio | Acciones del servicio en el panel. |
| Ejecutar un comando dentro | Consola del servicio (por ejemplo `python -m ...` en el contenedor del ctr-service). |
| SQL | `psql` contra la base correspondiente con un usuario con permisos (ADR-003: `academic_main`, `ctr_store`, `classifier_db`, `content_db`). |
| Redis | `redis-cli -a <password>` contra el Redis del proyecto. |

## Índice

| Código | Síntoma | Severidad |
|---|---|---|
| [I01](#i01) | Integridad del CTR comprometida | Crítica |
| [I02](#i02) | El tutor no responde o tarda mucho | Alta |
| [I03](#i03) | Los episodios no se persisten o no se clasifican | Alta |
| [I04](#i04) | κ por debajo del umbral | Media |
| [I05](#i05) | Una cátedra muestra progresión negativa | Media |
| [I06](#i06) | Un alumno pide el borrado de sus datos | Normal |
| [I07](#i07) | Falla el export académico | Normal |
| [I08](#i08) | Un usuario no puede entrar o no ve su comisión | Normal |
| [I09](#i09) | Presupuesto de LLM agotado | Media |
| [I10](#i10) | El backup diario falló | Alta |
| [I11](#i11) | Corrección con IA: apagado de emergencia | Alta |
| [I12](#i12) | Correcciones colgadas en `running` | Media |
| [I13](#i13) | Rotación de `ACTIVEIA_MASTER_KEY` | Normal / Crítica |
| [I14](#i14) | La ejecución de código no anda | Alta |

---

## I01. Integridad del CTR comprometida <a id="i01"></a>

**Síntomas**: episodios con `integrity_compromised = true`; filas nuevas en
`dead_letters`; la auditoría del web-admin informa cadena inválida; logs del
ctr-service o de los workers con errores de `seq` o de `chain_hash`.

**Severidad**: crítica. Afecta la validez de los datos del estudio.

**Acción inmediata**:

1. Detener el `tutor-service` mientras se diagnostica, para que no entren más
   eventos.

2. Ver qué episodios están afectados (`ctr_store`):

   ```sql
   SELECT id, comision_id, estado, opened_at, events_count
   FROM episodes
   WHERE integrity_compromised = true
   ORDER BY opened_at DESC
   LIMIT 20;
   ```

3. Ver los eventos que fueron a la cola de descarte:

   ```sql
   SELECT event_uuid, episode_id, seq, error_reason, failed_attempts, moved_to_dlq_at
   FROM dead_letters
   ORDER BY moved_to_dlq_at DESC
   LIMIT 50;
   ```

4. Verificar la cadena de un episodio. Desde el web-admin (Auditoría) o por
   API:

   ```bash
   curl -X POST https://<dominio-frontend>/api/v1/audit/episodes/<episode_id>/verify \
     -H "Authorization: Bearer $TOKEN"
   ```

   Este endpoint solo lee y recalcula. Para recorrer en lote los episodios
   cerrados, dentro del contenedor del ctr-service:

   ```bash
   python -m ctr_service.workers.integrity_checker --since-hours 24
   ```

   Ojo: el checker **sí escribe**: marca `integrity_compromised = true` en los
   episodios cuya cadena no valida.

5. Revisar que no haya dos procesos consumiendo la misma partición (ver
   [`../EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md), §5.4). Es la causa
   conocida de este incidente. `XINFO CONSUMERS` no alcanza para detectarlo:
   dos procesos de la misma partición usan el mismo nombre de consumidor
   (`worker-N`) y aparecen como uno. Lo que hay que mirar es la configuración:
   `CTR_MODE` del ctr-service, cuántos `ctr-worker-N` existen y cuántas
   réplicas tiene cada uno.

**Recuperación**:

- Daño acotado a pocos episodios: quedan marcados y se excluyen del análisis
  (RN-039/RN-040). Documentarlo.
- Daño sistémico: detener el piloto en la cátedra afectada y restaurar
  `ctr_store` desde el último backup verificado
  (`scripts/restore.sh --sobre-datos <dir> ctr_store`; ver
  `docs/runbooks/backups-y-restauracion.md`).

Análisis posterior obligatorio antes de retomar.

---

## I02. El tutor no responde o tarda mucho <a id="i02"></a>

**Síntomas**: alumnos reportan que el tutor no contesta; 504 en los logs del
api-gateway; errores en el stream SSE.

**Diagnóstico**:

1. **Proveedor LLM**: logs del ai-gateway (errores 429/503 del proveedor,
   reintentos). El ai-gateway reintenta `LLM_STREAM_MAX_ATTEMPTS` veces y, si
   `LLM_FALLBACK_MODEL` está cargada, prueba ese modelo.
2. **Presupuesto**: si el ai-gateway responde 429 por presupuesto, ver I09.
3. **Prompt**: si abrir un episodio da 500, revisar que el governance-service
   tenga el prompt de la versión que pide el tutor (`DEFAULT_PROMPT_VERSION`).
4. **RAG**: logs del content-service. El índice vectorial de `chunks` es
   IVFFlat; verificarlo con
   `SELECT indexname FROM pg_indexes WHERE tablename = 'chunks';` en
   `content_db`. Si el RAG es el problema, `RAG_ENABLED=false` en el tutor lo
   saltea.
5. **Redis**: `redis-cli -a "$REDIS_PASSWORD" INFO stats` y `INFO memory`. Con
   `maxmemory-policy noeviction`, un Redis lleno rechaza escrituras.

**Acción**: según la causa. Si se cambia el modelo o el proveedor, avisar a
los docentes: el estilo del tutor puede variar.

---

## I03. Los episodios no se persisten o no se clasifican <a id="i03"></a>

El CTR y la clasificación son asíncronos:

1. El tutor manda cada evento al ctr-service, que lo encola en `ctr.p0..p7`
   y responde 202.
2. Los workers de partición escriben en `ctr_store`.
3. Al cerrar, la web del alumno pide `POST /api/v1/classify_episode/{id}`. Si
   el CTR todavía no tiene el cierre, el classifier responde 202, anota el
   episodio en `clasificaciones_pendientes` y el barrido lo reintenta.

**Síntomas**: `GET /api/v1/audit/episodes/{id}` da 404 para episodios recién
abiertos; episodios cerrados sin clasificación; la cola de pendientes crece.

**Diagnóstico**:

1. ¿Los workers están vivos y consumiendo?

   ```bash
   redis-cli -a "$REDIS_PASSWORD" XINFO GROUPS ctr.p0
   redis-cli -a "$REDIS_PASSWORD" XLEN ctr.p0
   # repetir para ctr.p1 .. ctr.p7; `pending` y `lag` deberían bajar
   ```

   Si no hay consumidores, revisar los logs del ctr-service (modo `server`) o
   de los `ctr-worker-N`. Un Redis que recién arranca responde `LOADING` un
   rato; el entrypoint lo espera, pero un worker que murió por eso necesita
   reinicio si corre en contenedor separado.

2. ¿El barrido del classifier está trabajando? En `classifier_db`, como
   superusuario o con `app.current_tenant` seteado:

   ```sql
   SELECT estado, count(*) FROM clasificaciones_pendientes GROUP BY 1;
   ```

   Y en los logs del classifier: `barrido_pasada` (contadores) o
   `barrido_pasada_fallo`. Si la tabla no existe, falta la migración
   (`SELECT version_num FROM alembic_version;`).

3. ¿El classifier puede leer el CTR? Necesita `CTR_SERVICE_URL` y
   `ACADEMIC_DB_URL`; sin la segunda responde 503 a los docentes.

**Acción**: reiniciar el worker o el servicio caído. Los eventos que quedaron
en el stream se drenan al volver. No reiniciar el ctr-service en caliente con
alumnos activos salvo que esté caído.

---

## I04. κ por debajo del umbral <a id="i04"></a>

El procedimiento previo al piloto está en
[`kappa-workflow.md`](kappa-workflow.md). Este incidente cubre una caída de κ
**durante** el piloto. El objetivo es κ ≥ 0,70 (ADR-046); por debajo de 0,40
se revisa el árbol de decisión antes de seguir.

**Procedimiento**:

1. Identificar las clases problemáticas con `per_class_agreement` y
   `confusion_matrix` de la respuesta de `/api/v1/analytics/kappa`.

2. Armar perfiles candidatos. Un perfil tiene la forma de
   `DEFAULT_REFERENCE_PROFILE`
   (`apps/classifier-service/src/classifier_service/services/tree.py`):
   `name`, `version` y `thresholds` con `ct_low`, `ct_high`,
   `ccd_orphan_high`, `ccd_mean_low`, `cii_stability_low` y
   `cii_evolution_low`. Los umbrales de delegación extrema
   (`EXTREME_ORPHAN_THRESHOLD`, `EXTREME_CT_THRESHOLD`) son constantes del
   árbol, no del perfil: cambiarlos es un cambio de código.

3. Correr el A/B contra el gold standard humano:

   ```bash
   curl -X POST https://<dominio-frontend>/api/v1/analytics/ab-test-profiles \
     -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" \
     -d @ab-request.json | jq .
   ```

   `ab-request.json`: `{"episodes": [{"episode_id", "events": [...],
   "human_label"}], "profiles": [{"name", "version", "thresholds"}]}`, con al
   menos 2 episodios. El resultado se registra en el log
   `ab_test_profiles_completed`; no se persiste en una tabla.

4. Si se adopta un perfil nuevo: cambia el `classifier_config_hash`. Eso
   exige bumpear `tree_version` a propósito (en los dos sitios que indica
   `CLAUDE.md`), actualizar el test golden del hash y reclasificar. Las
   clasificaciones anteriores quedan con `is_current = false`, auditables. No
   hace falta migración de base.

5. Documentar en `docs/pilot/kappa-tuning/`: κ antes y después, hash viejo y
   nuevo, justificación pedagógica.

---

## I05. Una cátedra muestra progresión negativa <a id="i05"></a>

**Criterio del protocolo**: reunión con el docente responsable.

**Preparación**:

1. Revisar «Cómo avanza la clase» y «Cómo va cada alumno» de esa comisión
   (`GET /api/v1/analytics/cohort/{comision_id}/progression`).
2. Si hace falta el detalle, exportar el dataset de la comisión. Con
   `include_prompts = true` solo si el análisis diagnóstico lo justifica.
3. Buscar patrones en las trayectorias que empeoran: más ejecuciones que
   consultas, cambio de ejercicio antes de resolver, concentración en un
   mismo grupo.
4. Discutir con el docente factores de contexto (cambio en el tipo de
   ejercicios, un parcial cerca).

**Posibles acciones**: no intervenir y documentarlo como hallazgo, ajustar el
onboarding de los alumnos, o pausar la cátedra si el daño es claro. En todos
los casos, documentar.

---

## I06. Un alumno pide el borrado de sus datos <a id="i06"></a>

Derecho garantizado en el consentimiento. El procedimiento es
`scripts/olvidar-alumno.py`. Trabaja con una conexión por base, porque los
datos del alumno están repartidos y entre bases no hay joins ni transacción
común. Sin `--confirmar` no escribe nada.

### Antes de correrlo

1. Verificar la identidad del solicitante contra el consentimiento archivado.
   El script no lo puede hacer.

2. Conseguir el `student_pseudonym` y el `tenant_id`. Con el email del alumno,
   en `academic_main`:

   ```sql
   SELECT tenant_id, student_pseudonym, full_name
   FROM student_profiles WHERE email = '<email del alumno>';
   ```

   Con la credencial administrativa (un rol sujeto a RLS no ve filas sin
   fijar antes el tenant). Anotarlos en el acta del pedido: después de la
   corrida esa fila ya no existe.

3. Esperar a que el alumno no tenga un episodio abierto (45 minutos sin
   actividad lo dan por abandonado). Un episodio en curso sigue emitiendo
   eventos mientras su sesión viva.

4. Cargar las credenciales. Son variables **propias del script**, una por base
   (no usa las URLs de los servicios):

   | Variable | Base | Permiso que necesita |
   |---|---|---|
   | `OLVIDO_ACADEMIC_DB_URL` | `academic_main` | Obligatoria. `SELECT`, `UPDATE` y `DELETE` sobre las tablas del inventario de abajo |
   | `OLVIDO_CTR_DB_URL` | `ctr_store` | Obligatoria. `SELECT` y `UPDATE` sobre `episodes`; `SELECT` sobre `events` y `dead_letters` |
   | `OLVIDO_CLASSIFIER_DB_URL` | `classifier_db` | Opcional. `SELECT` sobre `classifications` |
   | `OLVIDO_CONTENT_DB_URL` | `content_db` | Opcional. `SELECT` sobre `materiales` |

   Es una operación administrativa: se corre con la credencial de quien opera
   cada base (la misma que migra, ver
   [roles de base por servicio](../runbooks/roles-de-base-por-servicio.md)), no
   con la de un servicio, y a los roles `svc_*` no se les agrega ningún permiso
   para esto. El script fija `app.current_tenant` y además filtra por tenant en
   cada sentencia: funciona igual con un rol sujeto a RLS que con uno que lo
   saltea. Sobre `events` solo lee.

   Las dos opcionales son de solo lectura. Si faltan, el informe marca esa
   base como `SIN_VERIFICAR` y el olvido sigue siendo válido.

   Para borrar los PDF de devolución hace falta además el entorno de storage
   del evaluation-service (`STORAGE` y las variables del bucket
   `S3_BUCKET_CORRECCIONES`).

### Correrlo

5. En seco. Cuenta qué tocaría en cada base y no escribe:

   ```bash
   uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id>
   ```

   Si el informe dice que no encontró nada, el pseudónimo o el tenant están mal
   escritos: no seguir.

6. De verdad:

   ```bash
   uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id> --confirmar
   ```

   Antes de escribir prueba la conexión a todas las bases cargadas; si una no
   responde, sale con código 3 sin tocar nada. Después va en este orden, con
   una transacción por base: `academic_main`, `ctr_store`, `classifier_db`,
   `content_db`.

7. Leer el informe, base por base, y **guardar el pseudónimo nuevo** que
   imprime en el acta del pedido.

   | Código de salida | Significa |
   |---|---|
   | 0 | Completo (o corrida en seco sin errores) |
   | 1 | Incompleto: una base falló o queda algo por cerrar a mano |
   | 2 | Argumentos incorrectos |
   | 3 | Falta una variable obligatoria o no se pudo entrar a una base |

### Si una base falla

No hay transacción entre bases. Cada base queda hecha entera o intacta (su
transacción se descarta), y el informe dice cuál falló. Para retomar, volver a
correr con el **mismo** pseudónimo nuevo que imprimió la corrida anterior:

```bash
uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id> \
    --confirmar --nuevo-seudonimo <pseudónimo nuevo>
```

Las bases ya hechas no encuentran nada para el pseudónimo original y la que
falló se completa. Correrlo de más no cambia nada. Si se retoma **sin**
`--nuevo-seudonimo`, las bases quedan con pseudónimos nuevos distintos: el
olvido se cumple igual, pero los registros de una base ya no se pueden cruzar
con los de la otra.

### Cerrar lo que el script no alcanza

8. Lo que el informe marca `[PENDIENTE]`: PDF que el storage no pudo borrar
   (los lista por clave) y, si se usó Active-IA, la copia del lado de ellos,
   que no expone borrado por alumno (lista los id de entrega para buscarla en
   su panel).

9. **Borrar la cuenta del alumno en el proveedor de identidad (Clerk).** Sin
   esto, al volver a entrar recibe el mismo pseudónimo (ver "Límites").

10. Lo que el informe marca `[AVISO]` y dice "revisar a mano": la cuenta
    también actuó como docente (asignaciones, materiales subidos) o hay dead
    letters que la nombran. El olvido de alumno no toca esos registros.

11. Los backups conservan los datos hasta que vence su retención. Dejar
    asentada en el acta la fecha en que vence el último backup anterior a la
    corrida. Si se restaura un backup anterior, hay que volver a correr el
    olvido.

12. Comunicar al alumno por escrito la fecha, la confirmación, los límites de
    abajo y que los datos agregados ya publicados no se retiran porque no son
    atribuibles.

### Qué hace con cada tabla

La fuente de verdad es `INVENTARIO_OLVIDO` y `PASOS_OLVIDO` en
`packages/platform-ops/src/platform_ops/privacy.py`. El test
`packages/platform-ops/tests/test_inventario_olvido.py` falla si aparece una
tabla con `student_pseudonym` (o con otra columna que identifica a una persona)
que el inventario no conoce.

| Base | Tabla | Qué se hace |
|---|---|---|
| `academic_main` | `student_profiles` | Se **borra** la fila (nombre real y email) |
| `academic_main` | `inscripciones` | Se rota el pseudónimo y queda dada de baja (`deleted_at`) |
| `academic_main` | `declaraciones_unidad` | Se rota el pseudónimo |
| `academic_main` | `respuestas_cuestionario_ia`, `respuestas_pretest_autoeficacia`, `respuestas_test_transferencia` | Se rota el pseudónimo; las respuestas quedan, disociadas |
| `academic_main` | `pedidos_ayuda` | Se rota el pseudónimo y se vacían `mensaje` y `contexto` |
| `academic_main` | `entregas` | Se rota el pseudónimo y se borra `artefacto_sha256` |
| `academic_main` | `entrega_artefactos` | Se **borra** el código entregado |
| `academic_main` | `correcciones_ia` | Se vacían `tests_snapshot`, `desglose`, `artefacto_sha256` y `pdf_storage_key`; se borra el PDF del storage |
| `academic_main` | `calificaciones` | Se vacían `feedback_general` y `detalle_criterios`; la nota queda, disociada |
| `academic_main` | `audit_log` | Se rota el pseudónimo en `user_id`, `resource_id` y dentro de `changes`; se borra la IP de sus acciones |
| `ctr_store` | `episodes` | Se rota el pseudónimo |
| `ctr_store` | `events` | **No se toca** (append-only, ADR-010). El informe cuenta los eventos y cuántos conservan el pseudónimo original |
| `ctr_store` | `dead_letters` | No se toca; el informe cuenta los que nombran al alumno |
| `classifier_db` | `classifications` y el resto | No llevan pseudónimo: se llega por `episode_id`, que queda disociado al rotar `episodes` |
| `content_db` | `materiales` | No es dato de alumno; el informe avisa si la cuenta subió materiales |

Fuera de alcance, con el motivo en el inventario: las tablas que identifican a
quien actúa como docente o administrador (`usuarios_comision`,
`presencias_correccion`, `activeia_credenciales`, `byok_keys`, autoría de TPs,
ejercicios, unidades y plantillas, y las del estudio de codificación).

El pseudónimo nuevo es el mismo en todas las bases: los registros conservados
siguen ligados entre sí (sirven al estudio), y ya no con la persona.

### Límites

Lo que el olvido **no** logra, y hay que decirlo al comunicar:

- **El pseudónimo se deriva del identificador de la cuenta.** Es un `uuid5` con
  un espacio de nombres fijo, así que quien tenga ese identificador puede
  recalcular el pseudónimo original. Dos consecuencias:
  - Si la cuenta sigue existiendo y el alumno vuelve a entrar, recibe el mismo
    pseudónimo de antes. Por eso el paso 9.
  - El evento `episodio_abierto` de cada episodio lleva el pseudónimo original
    en su payload, y los eventos son inmutables. Quien tenga a la vez el
    identificador de la cuenta (o el pseudónimo original) y acceso de lectura a
    `ctr_store` puede volver a encontrar esos episodios. El informe dice
    cuántos eventos están en ese caso.
- **El contenido de los eventos queda.** Lo que el alumno escribió al tutor y
  su código viven en payloads inmutables. Dejan de estar asociados a su nombre,
  no dejan de existir.
- **Backups, logs y sesiones en Redis** quedan hasta que vencen.
- **La copia en Active-IA**, mientras no expongan borrado por alumno.

Pasar a un mapeo con sal guardada cerraría el primer límite, y no está hecho.
Haría falta: una tabla de identidad con acceso restringido que guarde, por
cuenta, un pseudónimo al azar; que el api-gateway lo busque (o lo cree) al
validar la sesión en vez de derivarlo, y que el frontend del alumno deje de
calcularlo por su cuenta; una migración que cargue en esa tabla el pseudónimo
actual de cada alumno, para no romper el vínculo con sus datos; y que el
olvido borre esa fila, de modo que la cuenta reciba un pseudónimo nuevo. El
pseudónimo dentro de `episodio_abierto` es un tema aparte: sacarlo de los
eventos nuevos cambia el contrato del CTR y pide su propio ADR.

---

## I07. Falla el export académico <a id="i07"></a>

**Síntomas**: `GET /api/v1/analytics/cohort/export/{job_id}/status` devuelve
`failed`, o 404 para un job que existía.

**Diagnóstico**:

1. Leer el campo `error` del estado.
2. Logs del analytics-service: `export_starting`, `export_succeeded`,
   `export_failed`.

**Causas conocidas**:

- **404 de un job conocido**: los jobs viven en memoria; un reinicio del
  analytics-service los pierde. Volver a pedirlo.
- **Dataset vacío**: faltan `CTR_STORE_URL` o `CLASSIFIER_DB_URL` en el
  analytics-service y el worker usa un origen de datos vacío.
- **Salt de menos de 16 caracteres**: el endpoint responde 422 antes de
  encolar.
- **Dataset grande**: la descarga devuelve el JSON completo en la respuesta;
  reducir `period_days`.

Recordatorio: la anonimización usa `EXPORT_WORKER_SALT`, no el `salt` del
pedido (ver [`README.md`](README.md)).

---

## I08. Un usuario no puede entrar o no ve su comisión <a id="i08"></a>

El login es con Clerk; el api-gateway valida el token con el JWKS configurado
y asigna a todo usuario los roles de `CLERK_BASE_ROLES` y el tenant
`DEMO_TENANT_ID`. Lo que distingue a un docente de un alumno es la membresía
(`usuarios_comision` para staff, `inscripciones` para alumnos), no el rol.

**Diagnóstico**:

1. **401 en todo**: revisar `AUTH_PROVIDER`, `JWT_ISSUER` y `JWT_JWKS_URI`
   del gateway y su `/health/ready` (el check crítico es el JWKS).
2. **Entra pero no ve su comisión**: si es alumno, que esté inscripto (código
   de invitación o bulk import de `inscripciones`); si es docente, que tenga
   fila en `usuarios_comision` para esa comisión.
3. **No puede entrar al panel de administración**: su email tiene que estar en
   `CLERK_ADMIN_EMAILS` del gateway.
4. **El docente ve 503 en auditoría o revisión**: falta `ACADEMIC_DB_URL` en
   ctr-service o classifier-service.

---

## I09. Presupuesto de LLM agotado <a id="i09"></a>

**Síntomas**: el ai-gateway responde 429 por presupuesto; el tutor no
contesta para todo un tenant.

El presupuesto es mensual por tenant y por feature, acumulado en Redis en
`aigw:budget:{tenant_id}:{feature}:{AAAA-MM}`, con techo
`DEFAULT_MONTHLY_BUDGET_USD`.

**Acciones**:

- **Temporal**: subir `DEFAULT_MONTHLY_BUDGET_USD` en el ai-gateway y
  reiniciarlo. No hay endpoint para cambiarlo en caliente.
- **Estructural**: si se repite, una clave propia del tenant (BYOK,
  ADR-038/039) desde el panel de administración.

Consultar el estado: `GET /api/v1/budget?feature=<feature>` del ai-gateway
desde la red interna, o `redis-cli GET aigw:budget:...`.

---

## I10. El backup diario falló <a id="i10"></a>

Sin Prometheus no hay alerta automática: el control es revisar que el backup
del día exista.

**Si corre con systemd en el host**:

```bash
sudo systemctl list-timers platform-backup.timer
sudo journalctl -u platform-backup.service -n 200 --no-pager
ls -lh /var/backups/platform/$(date +%Y-%m-%d)/
```

**Si corre en un contenedor con cron**: logs de ese contenedor y el
directorio de destino.

**Causas típicas**:

- Disco lleno en el destino: ajustar la retención (el unit borra a 30 días).
- `PG_BACKUP_PASSWORD` no coincide con la del usuario `backup_user`, o el
  usuario no existe (no lo crea el init de Postgres) o no tiene `BYPASSRLS`.
- Falta `BACKUP_AGE_RECIPIENT` o el binario `age`: el script no hace el backup
  en claro, termina con exit 2.
- `ATTESTATIONS_DIR` no existe o no es legible (el script avisa y sigue).
- `pg_dump` tarda más que `TimeoutStartSec` (30 min).
- `REMOTE_BACKUP_URL` sin `aws` o `rclone` instalados (o con un protocolo no
  soportado): el script termina con exit 1 y el backup queda solo local.

**Acción inmediata**: correr el backup a mano
(`PG_BACKUP_PASSWORD=... BACKUP_AGE_RECIPIENT=... bash scripts/backup.sh`)
mientras se diagnostica.

---

## I11. Corrección con IA: apagado de emergencia <a id="i11"></a>

**Síntomas**: correcciones que no terminan, errores del proveedor, sospecha de
gasto excesivo.

**Interruptor**: depende del motor (`CORRECCION_MOTOR` del
evaluation-service).

- Motor `activeia`: `ACTIVEIA_ENABLED=false`.
- Motor `nativa`: cambiar a `CORRECCION_MOTOR=activeia` con
  `ACTIVEIA_ENABLED=false`.

En los dos casos los endpoints de corrección responden 503 y no se dispara
ninguna corrección nueva. Hace falta reiniciar el evaluation-service, y eso
corta las correcciones en curso (ver I12).

**Lo que el interruptor no hace**: no devuelve el costo ya consumido y no
frena la validación del body (un 422 por payload inválido sale igual).

**Bajar el gasto sin apagar**: con Active-IA,
`ACTIVEIA_CUOTA_DIARIA_POR_DOCENTE` (default 100). La ejecución de casos de la
corrección tiene su propio cupo en el execution-service,
`EXECUTION_QUOTA_CORRECCION_MAX_PER_WINDOW` (default 150 por docente y
ventana). Las cuotas fallan cerradas: si Redis no responde, se rechaza.

---

## I12. Correcciones colgadas en `running` <a id="i12"></a>

**Qué pasó, casi seguro**: el evaluation-service se reinició con correcciones
en curso. El trabajo corre en `BackgroundTasks` del proceso; no hay cola
durable, y la fila queda en `running`.

**Diagnóstico** (`academic_main`):

```sql
SELECT id, estado, motor, started_at, error_code
FROM correcciones_ia
WHERE estado IN ('running', 'pending')
  AND COALESCE(started_at, created_at) < now() - interval '10 minutes';
```

`COALESCE` porque una fila en `pending` no tiene `started_at`.

**Acción**: el reconciliador las cierra solo, pero **solo corre con
`ACTIVEIA_ENABLED=true`**. Con el motor `nativa` y Active-IA apagado, cerrarlas
a mano:

```sql
UPDATE correcciones_ia
SET estado = 'error', error_code = 'TIMEOUT', finished_at = now()
WHERE estado IN ('running', 'pending')
  AND COALESCE(started_at, created_at) < now() - interval '1 hour';
```

Usar `TIMEOUT`: la UI decide si fue un problema de infraestructura a partir
del `error_code` (`mapear_error_activeia`), y un código desconocido se
muestra como rechazo. Nunca cerrarlas poniéndoles una nota: un CHECK de la
tabla lo impide fuera de `estado = 'done'`.

---

## I13. Rotación de `ACTIVEIA_MASTER_KEY` <a id="i13"></a>

**Qué cifra**: las credenciales de Active-IA de cada docente, en
`activeia_credenciales` (AES-256-GCM, 32 bytes en base64). Es distinta de
`BYOK_MASTER_KEY` a propósito: si se filtra una, la otra superficie sigue
cifrada.

**Si está vacía**: no se pueden guardar ni leer credenciales; el endpoint lo
dice explícitamente.

**Si se perdió**: las credenciales guardadas quedan inservibles y cada docente
vuelve a conectar su cuenta.

**Rotación planificada**:

1. Generar la nueva: `openssl rand -base64 32`.
2. Avisar a los docentes que van a tener que reconectar.
3. Apagar la corrección con Active-IA (I11).
4. `TRUNCATE activeia_credenciales` (con la clave vieja a mano se podría
   descifrar y volver a cifrar con un script; sin ella, no).
5. Cargar la nueva en el evaluation-service y reiniciar.
6. Prender y avisar.

Nunca en disco ni en logs.

---

## I14. La ejecución de código no anda <a id="i14"></a>

**Síntomas**: el «Probar» de Java o la corrección con IA devuelven 503 o
errores de sandbox.

**Diagnóstico**:

1. `EXECUTION_ENABLED` del execution-service: default `false`. Con
   `EXECUTION_ENABLED_COMISIONES` cargada, solo esas comisiones ejecutan
   (el staff no está limitado por esa lista).
2. ¿El runner arrancó? Si no, su log dice por qué
   (`ArranqueInseguroError`: falta el token, es corto, o una imagen va por tag
   o con el digest cortado).
3. `GET /health/live` del runner lista los lenguajes disponibles. Sin
   `pseint`, la corrección de PSeInt sale sin ejecutar (no es un error).
4. Cuotas: 429 es cupo agotado (30 por alumno y ventana; la corrección con
   IA tiene su propio cupo por docente); 503 con Redis caído, porque las
   cuotas fallan cerradas.
5. Ejercicios con casos ocultos sin `tests_ejecutados` en el CTR:
   `INTERNAL_SERVICE_TOKEN` distinto entre execution-service y tutor-service.

Un fallo de infraestructura del sandbox no emite evento al CTR, a propósito
(ADR-060).

En el host del runner: `bash scripts/verificar-despliegue-ejecucion.sh`.

---

## Escalamiento

| Severidad | Primer contacto | Tiempo máximo de respuesta |
|---|---|---|
| Crítica | Investigador responsable y equipo técnico, canal inmediato | 30 min |
| Alta | Canal del equipo técnico | 2 h |
| Media | Ticket del equipo | 24 h |
| Normal | Ticket del equipo | 72 h |

Los contactos concretos se mantienen fuera del repositorio.
