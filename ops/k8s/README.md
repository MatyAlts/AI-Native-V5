# ops/k8s — manifiestos de Kubernetes sin uso

## Estado

**No se usan.** Ningún workflow, target de `make`, script ni chart los
referencia. La plataforma se despliega en EasyPanel
([`docs/EASYPANEL-DEPLOY.md`](../../docs/EASYPANEL-DEPLOY.md)), sin Kubernetes.
Tampoco se usa el resto del camino Kubernetes del repositorio:

- `infrastructure/helm/platform/`: el chart solo tiene
  `templates/backend-services.yaml` y no incluye el execution-service, el
  runner ni los workers del CTR.
- `.github/workflows/deploy.yml`: solo se dispara a mano
  (`workflow_dispatch`) y despliega ese chart; no hay registro de que haya
  corrido.
- `infrastructure/terraform/`: esqueleto sin recursos.

Se conservan porque describen operaciones que no tienen otra implementación
automatizada en el repositorio.

| Archivo | Qué describe | Cómo se cubre hoy |
|---|---|---|
| `ctr-integrity-checker.yaml` | CronJob que corre `python -m ctr_service.workers.integrity_checker --since-hours 24 --tenant-ids <uuid> [<uuid> ...]` (con `--dry-run` solo informa; sale con código 3 si no ve ningún episodio cerrado) y marca `integrity_compromised` en los episodios cuya cadena no valida (ADR-010, RN-039/RN-040). | Nada programado. Se puede correr el mismo comando a mano en el contenedor del ctr-service, y verificar un episodio con `POST /api/v1/audit/episodes/{id}/verify` (ADR-031) desde el web-admin. |
| `backup-cronjob.yaml` | CronJob que corre `scripts/backup.sh`. | `scripts/backup.sh` con las units de [`infrastructure/systemd/`](../../infrastructure/systemd/README.md) o un contenedor con cron (sección de backups de `docs/EASYPANEL-DEPLOY.md`). |
| `canary-tutor-service.yaml` | Despliegue canary del tutor-service con Argo Rollouts y análisis de métricas (ADR-015). | Nada. EasyPanel reemplaza el contenedor directamente. |

## Antes de usarlos

No están probados contra un clúster. Las imágenes (`platform/<servicio>:latest`),
los secrets y los namespaces son supuestos. El canary depende de métricas en
Prometheus, que el despliegue actual no tiene.
