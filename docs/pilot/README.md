# Piloto UTN — guía de operación

Este directorio reúne los documentos operativos del piloto y los artefactos que
lo acompañan.

## Contenido

| Archivo | Qué es |
|---|---|
| [`runbook.md`](runbook.md) | Qué hacer ante cada incidente durante el piloto. |
| [`PRE_FLIGHT_CHECKLIST.md`](PRE_FLIGHT_CHECKLIST.md) | Verificaciones antes de abrir la plataforma a los alumnos. |
| [`kappa-workflow.md`](kappa-workflow.md) | Procedimiento de etiquetado intercoder y cálculo de κ. |
| [`auditabilidad-externa.md`](auditabilidad-externa.md) | Cómo un auditor verifica las attestations Ed25519 del CTR (ADR-021). |
| [`attestation-deploy-checklist.md`](attestation-deploy-checklist.md) | Despliegue del `integrity-attestation-service` en infraestructura institucional. |
| `attestation-pubkey.pem.PLACEHOLDER` | Lugar reservado para la clave pública institucional. Todavía no hay clave real. |
| `protocolo-piloto-utn.docx` / `generate_protocol.js` | Protocolo formal del piloto y el script que lo genera. |
| `guia-capacitacion-docente.docx` / `generate_teacher_guide.js` | Guía de capacitación docente y su generador. |
| `analisis_piloto.ipynb`, `analysis-template.ipynb` | Notebooks de análisis. |
| `kappa-tuning/` | Plantillas JSON del gold standard (`gold-standard-template.json`, `gold-standard-example.json`). |

El despliegue de la plataforma está en
[`../EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md) y el mapa de servicios en
[`../MAPA-DEPLOY.md`](../MAPA-DEPLOY.md).

## Cronograma operativo de referencia

| Semana | Fase | Responsable | Producto |
|---|---|---|---|
| −4 a −1 | Preparación | Investigador + equipo técnico | Tenant configurado, checklist pre-flight cerrada |
| 1 | Línea base | Docentes de cada cátedra | Primeras clasificaciones |
| 2–15 | Intervención | Todos | Episodios del cuatrimestre |
| 8 | Check intermedio | Investigador | Primer cómputo de κ |
| 16 | Cierre | Docentes + investigador | Dataset anonimizado y κ final |
| 17–20 | Entrevistas y análisis | Investigador | Capítulo empírico |

## Qué mirar durante el piloto

En el despliegue de EasyPanel no hay Prometheus ni Grafana: los servicios
emiten métricas por OTLP, pero sin collector no llegan a ningún lado. Los
dashboards de `infrastructure/grafana/` funcionan solo en el stack de
desarrollo (`make dev-bootstrap`). En producción, la información sale de:

| Qué | Dónde |
|---|---|
| Uso diario, alumnos activos | Panel docente: «Cómo avanza la clase» (`/teacher/progression`) y «Cómo va cada alumno». |
| Integridad del CTR | `SELECT count(*) FROM episodes WHERE integrity_compromised` en `ctr_store`; verificación por episodio desde la auditoría del web-admin (`POST /api/v1/audit/episodes/{id}/verify`). |
| Clasificaciones pendientes | `SELECT estado, count(*) FROM clasificaciones_pendientes GROUP BY 1` en `classifier_db` y el log `barrido_pasada` del classifier-service. |
| Cola de revisión humana | Panel docente: «Para revisar». |
| Presupuesto de LLM | `GET /api/v1/budget?feature=<feature>` del ai-gateway desde la red interna (headers `X-Tenant-Id` y `X-Caller`), o las claves `aigw:budget:*` en Redis. |
| Errores | Logs JSON de cada servicio en EasyPanel y Sentry si hay DSN cargado. |

## Operaciones comunes

### Calcular κ

Desde el panel docente: `/teacher/kappa?comisionId=<uuid>` trae una muestra de
episodios reales de la comisión con la etiqueta del clasificador y permite
cargar la etiqueta humana. La ruta no figura en el menú. El procedimiento
completo de dos docentes está en [`kappa-workflow.md`](kappa-workflow.md).

Por API, a través del gateway:

```bash
curl -X POST https://<dominio-frontend>/api/v1/analytics/kappa \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d @ratings.json
```

`ratings.json` tiene la forma `{"ratings": [{"episode_id": "...", "rater_a":
"...", "rater_b": "..."}], "cohort_id": null}`.

### Exportar el dataset anonimizado

Desde el panel docente: menú Investigación → «Exportar datos» (`/teacher/export`).
Por API:

```bash
curl -X POST https://<dominio-frontend>/api/v1/analytics/cohort/export \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"comision_id": "<uuid>", "period_days": 120, "include_prompts": false,
       "salt": "<salt de 16+ caracteres>", "cohort_alias": "<alias>"}'
# Devuelve job_id. Después:
#   GET /api/v1/analytics/cohort/export/<job_id>/status
#   GET /api/v1/analytics/cohort/export/<job_id>/download
```

Dos cosas que conviene saber:

- La anonimización la hace el worker con `EXPORT_WORKER_SALT` del
  analytics-service. Del `salt` del pedido solo se guarda un hash en el job:
  para que dos exports sean cruzables tiene que coincidir la variable del
  servicio, no el campo del pedido.
- Los jobs viven en memoria del analytics-service: un reinicio pierde los jobs
  en curso y los resultados no descargados.

Solo puede exportar un docente asignado a esa comisión.

### A/B de perfiles del clasificador

`POST /api/v1/analytics/ab-test-profiles` recibe episodios con eventos y
etiqueta humana más uno o más perfiles, y devuelve el κ de cada uno. Es
solo-API (sin UI). Detalle en el runbook, I04.

### Targets de `make` para análisis

`make kappa`, `make progression` y `make export-academic` le pegan directo al
analytics-service en `localhost:8005` con solo un header `Authorization`. Los
endpoints exigen `X-Tenant-Id` y `X-User-Id` y responden 401 sin ellos, así
que esos targets no funcionan tal como están. Usar el gateway (como arriba) o
agregar los headers a mano en desarrollo.

### Regenerar los DOCX

```bash
pnpm install              # trae la dependencia docx del root
make generate-protocol    # docs/pilot/protocolo-piloto-utn.docx
make generate-teacher-guide
```

Si se edita [`auditabilidad-externa.md`](auditabilidad-externa.md), su
contenido hay que pasarlo a mano a `generate_protocol.js` antes de regenerar.
