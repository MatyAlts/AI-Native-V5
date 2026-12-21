# Despliegue del `integrity-attestation-service` en infraestructura institucional

Para: el responsable de infraestructura de la institución.

Referencias: ADR-021
([`../adr/021-external-integrity-attestation.md`](../adr/021-external-integrity-attestation.md)),
RN-128 ([`../specs/reglas.md`](../specs/reglas.md)),
[`auditabilidad-externa.md`](auditabilidad-externa.md).

Este servicio **no** forma parte del despliegue de la plataforma en
EasyPanel: no tiene Dockerfile ni está en ningún compose. Se instala aparte,
bajo control de la institución.

## Condición del rol

El equipo de investigación **no debe tener acceso a la clave privada**, en
ningún momento. Esa separación es la que sostiene la propiedad de «registro
externo independiente». El equipo recibe solo la clave pública. Si la privada
pasa alguna vez por sus manos, hay que regenerarla o declararlo como
limitación.

## Cómo se conecta con la plataforma

Hay que entender esto antes de elegir dónde instalarlo:

- Los workers del `ctr-service` publican cada pedido de attestation con
  `XADD` en el stream `attestation.requests` **del mismo Redis que usan para
  el CTR** (su `REDIS_URL`). No hay una variable para mandarlos a otro Redis
  ni una vía HTTP: el `ctr-service` no llama al `POST /api/v1/attestations`.
- El consumidor del servicio de attestation lee ese stream con su propia
  `REDIS_URL`. Por lo tanto, **tiene que poder conectarse al Redis de la
  plataforma**, con su contraseña, por una red privada o un túnel. Exponer
  ese Redis a internet no es una opción.
- El stream se recorta en unas 100.000 entradas (`MAXLEN` aproximado). Si el
  consumidor está detenido mucho tiempo con tráfico, las más viejas se pierden
  sin firmar.

Si la institución necesita un Redis propio, hace falta un cambio de código en
el `ctr-service` (por ejemplo, un cliente Redis aparte para attestation). Hoy
no existe.

## Requisitos del host

- [ ] Linux con Python 3.12 o superior, `uv` y Git.
- [ ] Copia del repositorio (solo lectura).
- [ ] Conectividad privada al Redis de la plataforma (ver arriba).
- [ ] Un nombre de host institucional para los GET públicos (opcional pero
  recomendado para los auditores): `<dominio-attestation>`.

## Paso 1. Generar el par de claves Ed25519

En el host institucional, nunca en una máquina del equipo de investigación:

```bash
sudo mkdir -p /etc/attestation && sudo chmod 0700 /etc/attestation

sudo python3 <<'PYEOF'
import hashlib
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

priv = Ed25519PrivateKey.generate()
pub = priv.public_key()
open("/etc/attestation/private.pem", "wb").write(priv.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption()))
open("/etc/attestation/public.pem", "wb").write(pub.public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
print("pubkey_id:", hashlib.sha256(raw).hexdigest()[:12])
PYEOF

sudo useradd -r -s /bin/false attestation-svc 2>/dev/null || true
sudo chown attestation-svc:attestation-svc /etc/attestation/private.pem
sudo chmod 0600 /etc/attestation/private.pem
sudo chmod 0644 /etc/attestation/public.pem
```

El `pubkey_id` se calcula igual que en el servicio (`compute_signer_pubkey_id`:
los primeros 12 caracteres del SHA-256 de la clave pública en bytes crudos).

- [ ] Claves generadas, privada con permisos `0600` y dueño `attestation-svc`.
- [ ] `pubkey_id` anotado.

## Paso 2. Entregar la clave pública

- [ ] Enviar `public.pem` al equipo de investigación por un canal institucional.
- [ ] El equipo la publica en el repositorio como
  `docs/pilot/attestation-pubkey.pem` (hoy hay solo
  `attestation-pubkey.pem.PLACEHOLDER`).
- [ ] Nunca enviar la privada. Si se envió por error, volver al paso 1.

## Paso 3. Instalar el código

```bash
sudo mkdir -p /opt/attestation && sudo chown attestation-svc:attestation-svc /opt/attestation
sudo -u attestation-svc git clone --depth 1 <url-del-repositorio> /opt/attestation/src
cd /opt/attestation/src
sudo -u attestation-svc uv sync --all-packages --no-dev
```

## Paso 4. Variables de entorno

`/etc/attestation/env` (`0600`, dueño `attestation-svc`):

```bash
ENVIRONMENT=production
ATTESTATION_PRIVATE_KEY_PATH=/etc/attestation/private.pem
ATTESTATION_PUBLIC_KEY_PATH=/etc/attestation/public.pem
ATTESTATION_LOG_DIR=/var/lib/attestation/logs
REDIS_URL=redis://:<password>@<host-redis-de-la-plataforma>:6379/0
LOG_LEVEL=info
LOG_FORMAT=json
# Opcionales
SENTRY_DSN=
OTEL_ENDPOINT=
REQUIRE_GATEWAY_SIGNATURE=false
GATEWAY_SHARED_SECRET=
INTERNAL_SERVICE_TOKEN=
```

Dos cuidados:

- `ATTESTATION_PRIVATE_KEY_PATH` y `ATTESTATION_PUBLIC_KEY_PATH` tienen como
  default las claves de desarrollo que vienen en el repo
  (`apps/integrity-attestation-service/dev-keys/`). Cargarlas siempre.
- La protección que impide arrancar con la clave de desarrollo
  (`DevKeyInProductionError`) se activa solo con `ENVIRONMENT=production`
  escrito así. Con `prod` u otro valor, el servicio arranca con la clave de
  juguete sin quejarse.

```bash
sudo mkdir -p /var/lib/attestation/logs
sudo chown -R attestation-svc:attestation-svc /var/lib/attestation
```

## Paso 5. Servicios systemd

Dos procesos: la API HTTP (lectura de clave pública y journal) y el
consumidor que firma. El consumidor carga la clave privada por su cuenta, con
la misma protección de arranque.

**Un solo consumidor.** El journal no tiene lock: dos consumidores en paralelo
generan duplicados. Nada de réplicas ni de `--workers` mayor que 1.

`/etc/systemd/system/attestation-api.service`:

```ini
[Unit]
Description=Integrity Attestation Service - API (ADR-021)
After=network-online.target

[Service]
Type=simple
User=attestation-svc
Group=attestation-svc
WorkingDirectory=/opt/attestation/src
EnvironmentFile=/etc/attestation/env
ExecStart=/opt/attestation/src/.venv/bin/uvicorn integrity_attestation_service.main:app --host 127.0.0.1 --port 8012 --workers 1
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/attestation-consumer.service`:

```ini
[Unit]
Description=Integrity Attestation Service - consumidor (ADR-021)
After=network-online.target

[Service]
Type=simple
User=attestation-svc
Group=attestation-svc
WorkingDirectory=/opt/attestation/src
EnvironmentFile=/etc/attestation/env
ExecStart=/opt/attestation/src/.venv/bin/python -m integrity_attestation_service.workers.attestation_consumer
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now attestation-api.service attestation-consumer.service
```

- [ ] Los dos activos.
- [ ] El log muestra `attestation_keys_loaded environment=production
  pubkey_id=<el del paso 1>`.

## Paso 6. Exposición

Para los auditores alcanza con publicar los GET:

- `GET /api/v1/attestations/pubkey` (PEM, header `X-Signer-Pubkey-Id`)
- `GET /api/v1/attestations/AAAA-MM-DD` (JSONL del día)
- `GET /health`, `/health/ready`, `/health/live`

`POST /api/v1/attestations` firma lo que recibe y escribe en el journal. La
plataforma no lo usa (publica por Redis); existe para pruebas. No exponerlo
fuera del host, o exigir `REQUIRE_GATEWAY_SIGNATURE=true` con
`INTERNAL_SERVICE_TOKEN`. Ejemplo de proxy (nginx) que publica solo los GET:

```nginx
server {
    listen 443 ssl;
    server_name <dominio-attestation>;
    # certificados institucionales

    location = /api/v1/attestations/pubkey { limit_except GET { deny all; } proxy_pass http://127.0.0.1:8012; }
    location ~ ^/api/v1/attestations/[0-9]{4}-[0-9]{2}-[0-9]{2}$ { limit_except GET { deny all; } proxy_pass http://127.0.0.1:8012; }
    location /health { proxy_pass http://127.0.0.1:8012; }
    location / { return 404; }
}
```

- [ ] Solo los GET accesibles desde afuera.

## Paso 7. Pruebas

```bash
curl -s http://127.0.0.1:8012/health
curl -si http://127.0.0.1:8012/api/v1/attestations/pubkey   # PEM + X-Signer-Pubkey-Id
bash /opt/attestation/src/scripts/smoke-test-attestation.sh  # recorrido completo contra :8012
```

La prueba de humo hace un POST real: escribe una attestation de prueba en el
journal del día. Correrla antes de conectar el consumidor al Redis de la
plataforma, o anotar el `episode_id` de prueba para el auditor.

Prueba de punta a punta: cerrar un episodio en la plataforma y verificar que
aparece una línea nueva en `/var/lib/attestation/logs/attestations-AAAA-MM-DD.jsonl`
en pocos segundos.

- [ ] Las tres pruebas pasan.

## Paso 8. Monitoreo y copia del journal

- [ ] **Copia diaria** de `/var/lib/attestation/logs/` a otro almacenamiento
  institucional. Si se pierde el journal, se pierde la evidencia externa.
- [ ] **Atraso del consumidor**: el servicio no expone una métrica de
  pendientes. Controlarlo con
  `redis-cli -a <password> XINFO GROUPS attestation.requests` (`pending` y
  `lag` deberían volver a 0). SLO de ADR-021: 24 horas.
- [ ] Logs del consumidor a un sistema que la institución conserve.

## Paso 9. Verificación conjunta

Con el equipo de investigación, sobre el primer día con attestations:

```bash
curl -o attestations-AAAA-MM-DD.jsonl https://<dominio-attestation>/api/v1/attestations/AAAA-MM-DD
uv run python scripts/verify-attestations.py \
    --jsonl-dir ./ --pubkey-pem docs/pilot/attestation-pubkey.pem --verbose
```

- [ ] Código de salida 0 y el `pubkey_id` del reporte coincide con el del paso 1.
- [ ] La clave del repositorio es idéntica a la del endpoint.

## Problemas frecuentes

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| No arranca, `DevKeyInProductionError` | Las rutas de las claves apuntan a las de desarrollo | Corregir `ATTESTATION_*_KEY_PATH` (paso 4). |
| `/api/v1/attestations/pubkey` responde 503 | La API no cargó las claves | Permisos de `/etc/attestation/private.pem` para `attestation-svc`. |
| Se cierran episodios y no aparecen líneas | Consumidor detenido, o conectado a otro Redis | `systemctl status attestation-consumer`; comprobar que su `REDIS_URL` es el Redis del CTR; `XINFO GROUPS attestation.requests`. |
| El auditor obtiene firmas inválidas | La clave pública del repositorio no es la activa | Volver a entregar la pública (paso 2) o documentar la rotación. |
| Líneas duplicadas | Más de un consumidor, o reentrega tras un corte | Dejar uno solo. Los duplicados con firma válida no invalidan la auditoría. |
