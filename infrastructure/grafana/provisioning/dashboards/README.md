# Dashboards de Grafana (provisioning)

## Estado

Se usan **solo en el stack de desarrollo**. `infrastructure/docker-compose.dev.yml`
monta esta carpeta y `../datasources/` en el contenedor de Grafana
(`make dev-bootstrap`). El despliegue de producción en EasyPanel no tiene
Grafana, Prometheus ni collector OTel: los servicios emiten métricas por OTLP y
allá no llegan a ningún lado (ver
[`docs/EASYPANEL-DEPLOY.md`](../../../../docs/EASYPANEL-DEPLOY.md)).

## Estructura

```text
infrastructure/grafana/provisioning/
├── datasources/datasources.yaml      Prometheus, Loki, Jaeger
└── dashboards/
    ├── dashboards.yaml               provider con foldersFromFilesStructure: true
    ├── plataforma/vision-general.json
    ├── ctr/integridad.json
    ├── ai-gateway/costos-y-latencia.json
    ├── tutor/engagement.json
    └── classifier/kappa-y-coherencias.json
```

Cada subcarpeta es una carpeta en Grafana.

## Cómo llegan los datos (en desarrollo)

Servicio → OTLP (`:4317`) → `otel-collector` → exportador Prometheus interno
(`otel-collector:8889`, no publicado en el host) → Prometheus (`:9090`) →
Grafana (`:3000`). La configuración está en `infrastructure/observability/`.

## Editar un dashboard

`dashboards.yaml` permite editar desde la interfaz, pero los cambios quedan
solo en el volumen de Grafana. Para conservarlos:

1. Abrir `http://localhost:3000` (usuario y contraseña de desarrollo del
   compose).
2. Editar y exportar el JSON (Share → Export → Save to file).
3. Reemplazar el archivo de esta carpeta y abrir un PR.

`docker compose -f infrastructure/docker-compose.dev.yml down -v` borra el
volumen y descarta lo que no se exportó.

## Métricas propias

Declaradas en `apps/<servicio>/src/<paquete>/metrics.py` (y en
`services/metrics.py` / `services/correccion_metrics.py` para execution y
evaluation). Con un uso (`add`/`record`) en el código, salvo donde se indica:

| Servicio | Métricas |
|---|---|
| ctr-service | `ctr_events_total`, `ctr_episodes_integrity_compromised_total`, `ctr_attestations_emitted_total`, `ctr_attestations_pending_count`, `ctr_self_hash_compute_seconds`, `ctr_worker_xpending_count`; `ctr_episode_duration_seconds` está declarada sin uso. |
| ai-gateway | `ai_gateway_requests_total`, `ai_gateway_tokens_total`, `ai_gateway_budget_remaining_usd`, `ai_gateway_request_duration_seconds`, `ai_gateway_fallback_total`, `ai_gateway_cache_hits_total`, `byok_key_usage_total`, `byok_key_resolution_total`, `byok_key_resolution_duration_seconds` |
| tutor-service | `tutor_response_duration_seconds`, `tutor_active_sessions_count` |
| classifier-service | `classifier_classifications_total`, `classifier_ccd_orphan_ratio`, `classifier_cii_evolution_slope` |
| analytics-service | `classifier_kappa_rolling`, `classifier_kappa_rolling_last_update_unix_seconds` (se actualizan solo si el pedido de κ trae `cohort_id`) |
| execution-service | `execution_requests_total`, `execution_duration_seconds`, `execution_in_flight`, `execution_quota_rejections_total`, `execution_ctr_emissions_failed_total` |
| evaluation-service | `activeia_correcciones_disparadas_total`, `activeia_correcciones_completadas_total`, `activeia_correcciones_infra_failure_total`, `activeia_correcciones_in_flight`, `activeia_correccion_duration_seconds`, `activeia_cuota_rechazos_total` |

Además, la instrumentación automática de FastAPI emite las métricas HTTP de
servidor.

Un panel cuya métrica no tiene datos queda vacío; no rompe el dashboard.

## Etiquetas

Lista cerrada para no explotar la cardinalidad ni exponer personas:

- Permitidas: `tenant_id`, `service_name`, `event_type`, `partition`,
  `provider`, `kind`, `n_level`, `cohort`, `prompt_kind`, `template_id`
  (acotada), y las HTTP de la instrumentación automática.
- Prohibidas: `student_pseudonym`, `episode_id`, `user_id`, y cualquier otro
  UUID por instancia. Lo que es por alumno vive en los endpoints de
  analytics, no en métricas.

Prefijo por servicio (`ctr_`, `ai_gateway_`, `tutor_`, `classifier_`,
`execution_`, `activeia_`), `_total` para contadores y `_seconds` para
duraciones.

## Comandos

```bash
# Arrancar limpio y forzar el provisioning
docker compose -f infrastructure/docker-compose.dev.yml down -v
make dev-bootstrap

# ¿Llega una métrica a Prometheus?
curl -s 'http://localhost:9090/api/v1/query?query=ctr_events_total' | jq '.data.result | length'

# Cantidad de series de una métrica
curl -s 'http://localhost:9090/api/v1/series?match[]=ctr_events_total' | jq '.data | length'
```

El exportador del collector usa por defecto el sufijo `_total` y puede
renombrar métricas al convertirlas de OTLP: si una consulta no devuelve nada,
buscar el nombre real en `http://localhost:9090/api/v1/label/__name__/values`.
