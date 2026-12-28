# analytics-service

## 1. Qué hace

Calcula los agregados analíticos que ven los paneles y que usa la investigación del piloto: progresión longitudinal por cohorte, distribución N1–N4 de un episodio, CII longitudinal, cuartiles y alertas por cohorte, eventos adversos y de integridad, acuerdo inter-jueces (Cohen κ), A/B testing de profiles del clasificador, el export académico anonimizado y los exports Caliper/xAPI. No escribe en ninguna base: solo lee y agrega.

Plano: **académico-operacional** (dashboards e investigación). Las funciones puras de cálculo viven en [`packages/platform-ops`](../../packages/platform-ops/src/platform_ops/); este servicio arma los datos y las expone por HTTP.

## 2. Puerto, base de datos y dependencias

| Ítem | Valor |
|---|---|
| Puerto | `8005` |
| Bases (solo lectura) | `ctr_store` (`CTR_STORE_URL`), `classifier_db` (`CLASSIFIER_DB_URL`) y `academic_main` (`ACADEMIC_DB_URL`, para membresía en `usuarios_comision`). Cada consulta entra con `set_tenant_rls`. |
| Modo stub | Sin `CTR_STORE_URL` **y** `CLASSIFIER_DB_URL` los endpoints devuelven estructuras vacías (`n_students=0`, listas vacías) y el readiness da 503. |
| Código importado | `classifier_service.services.pipeline` (in-process) para `/ab-test-profiles` y la distribución N1–N4; y los modelos de `ctr_service`, `classifier_service` y `academic_service` para leer sus bases. Los tres están declarados como dependencias en su `pyproject.toml` y su imagen copia el `src` de cada uno. |

Se expone por el [api-gateway](./api-gateway.md) bajo `/api/v1/analytics` y `/api/v1/export`. Lo consumen [web-teacher](./web-teacher.md), [web-admin](./web-admin.md) y [web-student](./web-student.md) (rutas `student/me/*`).

## 3. Endpoints

Todos los routers (salvo health) corren detrás de `require_gateway_auth` ([`auth.py`](../../apps/analytics-service/src/analytics_service/auth.py)), que actúa cuando la firma se exige (`REQUIRE_GATEWAY_SIGNATURE=true`, o sin declararla con `GATEWAY_SHARED_SECRET` cargado y fuera de desarrollo). Casi todos exigen `X-Tenant-Id` y `X-User-Id` (401 si faltan, 400 si no son UUID).

Control de acceso, en [`routes/analytics.py`](../../apps/analytics-service/src/analytics_service/routes/analytics.py):

- **Comisión** (`require_comision_access` / `assert_comision_member`): el `X-User-Id` tiene que estar en `usuarios_comision` de esa comisión; si no, 403. Es por membresía, no por rol. Se apaga con `ENFORCE_COMISION_ACCESS=false` o si `ACADEMIC_DB_URL` está vacío.
- **Progreso de un alumno** (`require_student_progress_access`): staff de la comisión, o el propio alumno si está inscripto en la comisión pedida (ANV5-AUTH-001).
- **Admin** (`require_admin`, en `pedagogia.py`): `X-User-Roles` con `superadmin` o `docente_admin`.

### `/api/v1/analytics`

| Método | Ruta | Acceso | Qué hace |
|---|---|---|---|
| `POST` | `/kappa?language=` | headers; `cohort_id` exige ser staff de esa comisión | Cohen κ (+ AC1, error estándar, IC 95 %) sobre un lote de pares de etiquetas. |
| `GET` | `/kappa/sample?comision_id=&limit=` | comisión | Episodios reales con su clasificación automática, para etiquetar. |
| `GET` | `/interrater/aggregate?materia_id=&protocol=` | staff de la materia o administración | κ entre codificadores humanos y máquina-humano sobre `interrater_ratings`. 403 a quien no es staff de ninguna comisión de esa materia. |
| `POST` | `/cohort/export` | comisión (del body) | Encola un export académico anonimizado. 202 con `job_id`. |
| `GET` | `/cohort/export/{job_id}/status` | quien pidió el export | Estado del job. 404 si el job no existe, es de otro tenant o lo pidió otro usuario. |
| `GET` | `/cohort/export/{job_id}/download` | quien pidió el export | Dataset (425 si no terminó, 500 con un texto fijo si falló; el detalle queda en el log). Mismo 404 que el estado. |
| `GET` | `/cohort/{comision_id}/progression?language=` | comisión | Trayectorias y resumen de progresión. |
| `GET` | `/episode/{episode_id}/n-level-distribution` | dueño del episodio o staff de su comisión | Tiempo y conteo por nivel N1–N4 (labeler derivado en lectura, [ADR-020](../adr/020-event-labeler-n-level.md)). Incluye `desanimo` solo para la membresía de la comisión (HU-072). |
| `GET` | `/student/me/cii-evolution-longitudinal?comision_id=` | headers | CII longitudinal propio ([ADR-018](../adr/018-cii-evolution-longitudinal.md)). |
| `GET` | `/student/{pseudonym}/cii-evolution-longitudinal?comision_id=` | progreso de alumno | Idem, de un alumno. |
| `GET` | `/student/me/episodes?comision_id=` | headers | Episodios propios (`desanimo` siempre vacío). |
| `GET` | `/student/{pseudonym}/episodes?comision_id=` | progreso de alumno | Episodios del alumno con veredicto, `pasiva_por_sobreuso`, `sin_veredicto`, `desanimo`. |
| `GET` | `/cohort/{comision_id}/episodes/resumen` | comisión | Alumno, ejercicio y TP por episodio (cola de revisión). |
| `GET` | `/cohort/{comision_id}/cii-quartiles` | comisión | Cuartiles del slope; `insufficient_data` con menos de 5 alumnos. |
| `GET` | `/student/me/alerts?comision_id=` | inscripto o staff de esa comisión | Alertas propias, con las estadísticas de la cohorte. 403 si `comision_id` es de una comisión ajena. |
| `GET` | `/student/{pseudonym}/alerts?comision_id=` | progreso de alumno | Alertas z-score vs cohorte (RN-131). |
| `GET` | `/cohort/{comision_id}/alerts-summary` | comisión | Resumen de alertas de la cohorte. |
| `GET` | `/cohort/{comision_id}/adversarial-events` | comisión | `intento_adverso_detectado` de la cohorte ([ADR-019](../adr/019-guardrails-fase-a.md)). |
| `GET` | `/cohort/{comision_id}/integrity-events` | comisión | Pestaña perdida, copia y pega intentadas (HU-090). |
| `POST` | `/ab-test-profiles` | `superadmin` o `docente_admin` | A/B testing de profiles del clasificador contra un gold standard (ver sección 4). Topes: 200 episodios, 10 profiles, 5000 eventos por episodio (422 si se pasa). |
| `GET` | `/governance/events` | headers + `superadmin`/`docente_admin` | Eventos adversos cross-cohorte con filtros y cursor. 403 sin rol de administración. |
| `GET` | `/student/me/reflections` | headers | Reflexiones propias. |

### `/api/v1/analytics/pedagogia` (`routes/pedagogia.py`)

| Método | Ruta | Acceso | Qué hace |
|---|---|---|---|
| `GET` | `/scopes` | admin | Árbol materia → comisiones con episodios. |
| `GET` | `?comision_id=` o `?materia_id=` | admin | Bundle pedagógico del scope. |

### `/api/v1/export` (`routes/export_standards.py`)

`GET /caliper/{episode_id}` y `GET /xapi/{episode_id}`: un episodio en formato inspirado en Caliper y en xAPI. Headers obligatorios.

### Health

`GET /health`, `/health/ready` (`ctr_store_db` y `classifier_db`, ambos críticos) y `/health/live`.

## 4. Uso desde la API (investigación)

Ejemplos verificados contra los esquemas Pydantic de `routes/analytics.py`. Llamando al servicio directo (`:8005`) hay que mandar los headers de identidad; por el api-gateway (`:8000`) los pone el gateway. `$TENANT` y `$USER` son UUIDs; para los endpoints con control de comisión, `$USER` tiene que ser docente de esa comisión en `usuarios_comision`.

### A/B testing de profiles (`POST /api/v1/analytics/ab-test-profiles`)

API-only por diseño (OBJ-12, RN-111, HU-118): no hay UI. Clasifica cada episodio con cada profile y calcula κ contra la etiqueta humana.

```bash
curl -s -X POST http://127.0.0.1:8005/api/v1/analytics/ab-test-profiles \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER" -H "X-User-Roles: superadmin" \
  -H 'Content-Type: application/json' \
  -d '{
    "episodes": [
      {"episode_id": "ep_1", "human_label": "delegacion_pasiva",
       "events": [
         {"seq": 0, "event_type": "episodio_abierto", "ts": "2026-09-01T10:00:00Z", "payload": {}},
         {"seq": 1, "event_type": "prompt_enviado", "ts": "2026-09-01T10:02:00Z",
          "payload": {"content": "dame la solución", "prompt_kind": "solicitud_directa"}},
         {"seq": 2, "event_type": "tutor_respondio", "ts": "2026-09-01T10:02:30Z", "payload": {"content": "..."}}
       ]},
      {"episode_id": "ep_2", "human_label": "apropiacion_reflexiva", "events": ["..."]}
    ],
    "profiles": [
      {"name": "default", "version": "v1.0.0",
       "thresholds": {"ct_low": 0.35, "ct_high": 0.65, "ccd_orphan_high": 0.5,
                      "ccd_mean_low": 0.35, "cii_stability_low": 0.2, "cii_evolution_low": 0.3}},
      {"name": "candidato", "version": "v1.1.0", "thresholds": {"ct_low": 0.30, "ct_high": 0.70,
                      "ccd_orphan_high": 0.5, "ccd_mean_low": 0.35, "cii_stability_low": 0.2, "cii_evolution_low": 0.3}}
    ]
  }'
```

- `episodes`: lista de `{episode_id, events, human_label}`, mínimo 2 (si no, 400). Cada evento es un dict con `seq`, `event_type`, `ts`, `payload`, como los del CTR. El valor `"..."` de `ep_2` es solo para abreviar: hay que mandar eventos reales.
- `profiles`: mínimo 1. Mismo formato que `DEFAULT_REFERENCE_PROFILE` ([`classifier_service/services/tree.py`](../../apps/classifier-service/src/classifier_service/services/tree.py)).
- Respuesta:

```json
{
  "n_episodes": 2,
  "winner_by_kappa": "default",
  "results": [
    {"profile_name": "default", "profile_version": "v1.0.0",
     "profile_hash": "<sha256 de {tree_version, profile}>",
     "kappa": 1.0, "interpretation": "...",
     "predictions": {"ep_1": "delegacion_pasiva", "ep_2": "apropiacion_reflexiva"}}
  ]
}
```

- Las predicciones salen del mismo árbol que en producción, así que valen los cinco valores de `appropriation`. No persiste nada: deja el log structlog `ab_test_profiles_completed` (HU-088).
- **Ojo**: desde `tree_version` v3.0.0 la etiqueta se deriva del subgrupo (`pipeline.py::classify_episode_from_events`), y los `thresholds` del profile ya no la deciden. Dos profiles que solo difieren en umbrales dan hoy las mismas predicciones y el mismo κ; lo único que cambia es `profile_hash`.

### Kappa (`POST /api/v1/analytics/kappa`)

```bash
curl -s -X POST http://127.0.0.1:8005/api/v1/analytics/kappa \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER" -H 'Content-Type: application/json' \
  -d '{"ratings": [
        {"episode_id": "<uuid>", "rater_a": "delegacion_pasiva", "rater_b": "delegacion_pasiva"},
        {"episode_id": "<uuid>", "rater_a": "apropiacion_superficial", "rater_b": "apropiacion_reflexiva"}
      ]}'
```

`ratings`: 1 a 2000 pares; las etiquetas tienen que estar en `VALID_APPROPRIATION_LABELS` (si no, 422). `cohort_id` opcional alimenta la métrica `classifier_kappa_rolling` y exige ser staff de esa comisión (403 si no). `?language=` filtra por lenguaje del episodio; quien no es administración solo obtiene el lenguaje real de los episodios de sus comisiones, y el resto cuenta con el lenguaje por defecto (`python`). Respuesta: `kappa`, `n_episodes`, `observed_agreement`, `expected_agreement`, `interpretation`, `per_class_agreement`, `confusion_matrix`, `ac1`, `ac1_interpretation`, `kappa_se`, `kappa_ci_95`, `languages_present` (siempre) e `insufficient_data`. Deja el log `kappa_computed`.

### Progresión (`GET /api/v1/analytics/cohort/{comision_id}/progression`)

```bash
curl -s http://127.0.0.1:8005/api/v1/analytics/cohort/$COMISION/progression \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER"
```

Respuesta: `comision_id`, `n_students`, `n_students_with_enough_data`, `mejorando`, `estable`, `empeorando`, `insuficiente`, `net_progression_ratio`, `trajectories` (por alumno: `student_pseudonym`, `progression_label`, `tercile_means`, `points` con `appropriation`, `subgrupo_key`, `pasiva_por_sobreuso`) y `languages_present`.

### Export académico (`POST /api/v1/analytics/cohort/export`)

```bash
curl -s -X POST http://127.0.0.1:8005/api/v1/analytics/cohort/export \
  -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER" -H 'Content-Type: application/json' \
  -d '{"comision_id": "'$COMISION'", "salt": "un-salt-de-16-o-mas", "period_days": 90}'
# → 202 {"job_id": "...", "status": "pending", "message": "..."}
curl -s http://127.0.0.1:8005/api/v1/analytics/cohort/export/$JOB/status -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER"
curl -s http://127.0.0.1:8005/api/v1/analytics/cohort/export/$JOB/download -H "X-Tenant-Id: $TENANT" -H "X-User-Id: $USER"
```

Body: `comision_id`, `salt` (mínimo 16 caracteres, 422 si no), `period_days` (1–365, default 90), `include_prompts` (default `false`), `cohort_alias` (default `COHORT`). El dataset identifica a cada alumno con `student_alias` (hash con el salt) y guarda solo `salt_hash`. El estado y el dataset los ve solo quien pidió el export. El dataset queda en memoria del servicio y el worker lo borra un día después de terminado (revisa cada 10 minutos): pasado ese plazo, o tras un reinicio, hay que volver a pedirlo.

### Targets del `Makefile`

`make kappa FILE=...`, `make progression COMISION=...` y `make export-academic COMISION=... SALT=...` pegan por `curl` a `ANALYTICS_URL` (default `http://127.0.0.1:8005`) con `X-Tenant-Id: $(TENANT)` y `X-User-Id: $(USER_ID)`. Los defaults son el tenant y el docente de `scripts/seed-3-comisiones.py`; con otros datos se pasan en la línea (`make progression COMISION=<uuid> TENANT=<uuid> USER_ID=<uuid>`). Para `progression` y `export-academic`, `USER_ID` tiene que ser docente de la comisión. Si `INTERNAL_SERVICE_TOKEN` está exportada en el shell, mandan además `X-Internal-Service-Token` (el camino que acepta el servicio cuando exige la firma; deja de valer con `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true`).

## 5. Modelos y tablas

No tiene tablas propias ni migraciones. Lee `episodes`/`events` de `ctr_store`, `classifications`/`interrater_ratings` de `classifier_db` y `usuarios_comision`/`comisiones` de `academic_main`. Los jobs de export viven en memoria del proceso (`services/export.py`, worker arrancado en el `lifespan`): un reinicio los pierde.

## 6. Configuración

Variables de [`config.py`](../../apps/analytics-service/src/analytics_service/config.py).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8005` | Puerto. |
| `CORS_ORIGINS`, `OTEL_ENDPOINT`, `SENTRY_DSN` | vacío, `http://127.0.0.1:4317`, vacío | Varios. |
| `KEYCLOAK_URL`, `KEYCLOAK_REALM` | `http://127.0.0.1:8180`, `demo_uni` | Declaradas; la identidad llega por headers. |
| `CTR_STORE_URL` | vacío | Lectura del CTR. Vacío = modo stub. |
| `CLASSIFIER_DB_URL` | vacío | Lectura de clasificaciones. Vacío = modo stub. |
| `ACADEMIC_DB_URL` | vacío | Membresía por comisión. Vacío = el control de comisión no corre. |
| `ENFORCE_COMISION_ACCESS` | `true` | Control de membresía por comisión (los tests unit lo apagan). |
| `REQUIRE_GATEWAY_SIGNATURE`, `GATEWAY_SHARED_SECRET` | automático, vacío | Exigir la firma HMAC del api-gateway. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Camino alternativo (`X-Internal-Service-Token`) con la firma exigida. |
| `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | `false`, `false` | ANV5-AUTH-003. Ningún otro servicio lo llama por HTTP: un pedido con el token propio de un emisor da 403. `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

## 7. Invariantes y gotchas

- **Lo que queda en memoria lleva el tenant** (ADR-067): los jobs de export se comparan contra el tenant y el usuario de quien pide, y la clave de los caches de `progression` y `alerts-summary` empieza por el tenant. Lo fija `tests/unit/test_aislamiento_entre_tenants.py` con dos tenants. Un cache o un job nuevo sigue la misma regla.
- **Identidad por headers del gateway**: todos los endpoints de investigación leen `X-Tenant-Id`/`X-User-Id` vía `Depends`; sin ellos 401.
- **Con Clerk toda cuenta trae `docente`**: por eso el aislamiento por comisión es por membresía (`usuarios_comision`), no por rol.
- **Las 3 coherencias se mantienen separadas** en 5 métricas; ningún endpoint las colapsa en un score.
- **Privacidad de cuartiles**: con menos de `MIN_STUDENTS_FOR_QUARTILES = 5` alumnos, `insufficient_data: true` sin cuartiles ni estadísticos ([`cii_alerts.py`](../../packages/platform-ops/src/platform_ops/cii_alerts.py)).
- **Alertas**: estadística clásica (z-score vs cohorte), no ML. Son pedagógicas, no clínicas.
- **CII longitudinal**: por `template_id`, mínimo 3 episodios; TPs sin plantilla no entran.
- **`sin_clasificar`, `autonomo` y la pasiva por sobreuso no entran a la escala ordinal**: los consumidores usan `ordinal_progreso` con el booleano `pasiva_por_sobreuso` ya calculado.
- **Export académico**: `salt` ≥ 16 caracteres e `include_prompts=false` por default. No aflojar.
- **`student_pseudonym` vs `student_alias`**: los endpoints de UI devuelven `student_pseudonym` (UUID); solo el export usa `student_alias`.
- **`.env` y variables no declaradas**: las URLs de base están en `Settings`; si se agrega otra lectura por `os.environ`, tenerla en `.env` no alcanza.

## 8. Correr y testear

```bash
# Desde la raíz del repo. Sin las URLs de base corre en modo stub.
CTR_STORE_URL=... CLASSIFIER_DB_URL=... ACADEMIC_DB_URL=... \
  ENVIRONMENT=development uv run uvicorn analytics_service.main:app --host 127.0.0.1 --port 8005 --reload

uv run pytest apps/analytics-service/tests -v
```

Tests en [`tests/unit/`](../../apps/analytics-service/tests/unit/): endpoints F7 (progresión y A/B), κ, cuartiles y alertas, acceso por comisión y propio, contratos HU-068/HU-072, eventos de integridad HU-090, exports.

## 9. Archivos clave

- [`apps/analytics-service/src/analytics_service/routes/analytics.py`](../../apps/analytics-service/src/analytics_service/routes/analytics.py): casi todos los endpoints y los guards de acceso.
- [`apps/analytics-service/src/analytics_service/routes/pedagogia.py`](../../apps/analytics-service/src/analytics_service/routes/pedagogia.py): panel admin.
- [`apps/analytics-service/src/analytics_service/routes/export_standards.py`](../../apps/analytics-service/src/analytics_service/routes/export_standards.py) y [`services/caliper_xapi_exporter.py`](../../apps/analytics-service/src/analytics_service/services/caliper_xapi_exporter.py): Caliper/xAPI.
- [`apps/analytics-service/src/analytics_service/services/export.py`](../../apps/analytics-service/src/analytics_service/services/export.py): worker y store de exports.
- [`apps/analytics-service/src/analytics_service/auth.py`](../../apps/analytics-service/src/analytics_service/auth.py): procedencia.
- [`packages/platform-ops/src/platform_ops/ab_testing.py`](../../packages/platform-ops/src/platform_ops/ab_testing.py), [`longitudinal.py`](../../packages/platform-ops/src/platform_ops/longitudinal.py), [`cii_longitudinal.py`](../../packages/platform-ops/src/platform_ops/cii_longitudinal.py), [`academic_export.py`](../../packages/platform-ops/src/platform_ops/academic_export.py): cálculo.
