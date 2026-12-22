# Auditabilidad externa del CTR

Referencias: ADR-021
([`../adr/021-external-integrity-attestation.md`](../adr/021-external-integrity-attestation.md)),
RN-128 ([`../specs/reglas.md`](../specs/reglas.md)).

Este documento es la fuente editable de la sección «Auditabilidad externa» del
protocolo del piloto (`protocolo-piloto-utn.docx`). Si se cambia, pasar el
contenido a `generate_protocol.js` antes de regenerar con
`make generate-protocol`.

## Por qué un registro externo

El hash final de cada episodio cerrado queda en dos lugares: en la base del
CTR (`episodes.last_chain_hash`) y en un registro externo firmado que la
plataforma no controla. Sin el segundo, alguien con acceso total a la base
podría modificar eventos, recalcular la cadena entera y la manipulación no se
podría detectar desde adentro. Con el registro externo, esa manipulación deja
de coincidir con una firma hecha en el momento del cierre.

## Diseño

| Componente | Rol |
|---|---|
| `ctr-service` (workers de partición) | Al persistir un `episodio_cerrado`, después del commit, publica en el stream Redis `attestation.requests`. Si falla, lo loguea y sigue: el cierre no se revierte. |
| `integrity-attestation-service` (8012) | Consume el stream con un único consumidor (grupo `attestation_workers`), firma con una clave Ed25519 institucional y agrega una línea a `attestations-AAAA-MM-DD.jsonl`. |
| `scripts/verify-attestations.py` | Herramienta independiente para el auditor: verifica las firmas con la clave pública. |

El servicio de attestation no forma parte del despliegue de la plataforma: se
instala en infraestructura institucional
([`attestation-deploy-checklist.md`](attestation-deploy-checklist.md)). El
flujo es asíncrono y eventualmente consistente; su ausencia no bloquea ningún
cierre.

Solo se firman los episodios **cerrados**. Un `episodio_abandonado` deja el
episodio en pausa (se puede retomar) y no genera attestation.

```mermaid
sequenceDiagram
    participant T as tutor-service
    participant C as ctr-service
    participant W as worker de partición
    participant R as Redis
    participant A as integrity-attestation-service
    participant J as journal JSONL
    T->>C: evento episodio_cerrado
    C->>R: XADD ctr.pN
    W->>R: XREADGROUP ctr.pN
    W->>W: persiste en ctr_store (COMMIT)
    W->>R: XADD attestation.requests (post-commit, falla soft)
    A->>R: XREADGROUP attestation.requests
    A->>A: buffer canónico + firma Ed25519
    A->>J: agrega línea del día
    A->>R: XACK
```

## Buffer canónico (bit a bit)

```text
{episode_id}|{tenant_id}|{final_chain_hash}|{total_events}|{ts_episode_closed}|{schema_version}
```

codificado en UTF-8. Reglas
(`apps/integrity-attestation-service/src/integrity_attestation_service/services/signing.py`):

- Separador `|`, sin espacios, en ese orden fijo.
- `episode_id` y `tenant_id`: UUID en minúsculas con guiones.
- `final_chain_hash`: 64 caracteres hexadecimales en minúsculas.
- `total_events`: entero decimal, 1 o más.
- `ts_episode_closed`: ISO-8601 UTC terminado en `Z` (no `+00:00`).
- `schema_version`: `1.0.0`.
- `ts_attested` no entra en la firma.

Firma Ed25519 (RFC 8032), guardada como 128 caracteres hexadecimales. El caso
golden está fijado en
`apps/integrity-attestation-service/tests/unit/test_signing.py`: un auditor que
reimplemente la verificación en otro lenguaje puede usarlo para comprobar que
arma el mismo buffer.

## Procedimiento de auditoría

### 1. Clave pública institucional

Fuentes, en orden de preferencia:

1. `GET <url-del-servicio>/api/v1/attestations/pubkey` (PEM; el header
   `X-Signer-Pubkey-Id` trae su identificador).
2. La copia publicada en este repositorio para el período del piloto. Hoy hay
   solo un marcador (`attestation-pubkey.pem.PLACEHOLDER`): la clave real se
   agrega cuando la institución la genere.
3. El responsable de infraestructura de la institución, por un canal aparte.

Tienen que coincidir. Una diferencia indica rotación de clave o manipulación.

### 2. Journal del período

```bash
# Un archivo por día del período auditado
curl -o attestations-AAAA-MM-DD.jsonl \
    <url-del-servicio>/api/v1/attestations/AAAA-MM-DD
```

O acceso directo al almacenamiento institucional, coordinado con la
institución.

### 3. Verificar firmas

```bash
python scripts/verify-attestations.py \
    --jsonl-dir ./attestations/ \
    --pubkey-pem ./pubkey.pem \
    --verbose
```

Códigos de salida:

| Código | Significado |
|---|---|
| 0 | Todas las firmas validan con claves del llavero. |
| 1 | Al menos una línea no se pudo verificar: firma inválida, firmante fuera del llavero o registro malformado. |
| 2 | Error de entrada: directorio o PEM inexistente o ilegible, o ningún archivo `attestations-*.jsonl` en el directorio (con `--permitir-vacio` este caso sale con 0). |

El llavero se arma repitiendo `--pubkey-pem` o con `--keyring-dir` (todos los
`*.pem` del directorio, que tienen que ser claves públicas). Si hubo rotación
de clave, hay que incluir también las anteriores.

El reporte lista además los `episode_id` firmados más de una vez. Los
duplicados se informan pero **no** cambian el código de salida: el consumidor
entrega al menos una vez, así que un duplicado con firma válida no es por sí
solo manipulación.

### 4. Cotejo contra la base del CTR

Para cada attestation auditada se pide a los responsables del piloto:

```sql
SELECT id, last_chain_hash, events_count, closed_at
FROM episodes
WHERE id = '<episode_id>';
```

| Base | Attestation | Debe |
|---|---|---|
| `last_chain_hash` | `final_chain_hash` | Coincidir exactamente. |
| `events_count` | `total_events` | Coincidir exactamente. |
| `closed_at` | `ts_episode_closed` | Estar muy cerca, no ser idéntico: `ts_episode_closed` es el `ts` del evento de cierre y `closed_at` es el momento en que el worker lo persistió. |

Una diferencia en el hash o en la cantidad de eventos indica que la base se
modificó después del cierre.

## Limitaciones declaradas

1. **Attestations perdidas**: si Redis no estuvo disponible al cerrar, o si el
   servicio de attestation estuvo detenido tanto tiempo que el stream recortó
   entradas (`MAXLEN` aproximado de 100.000), hay episodios cerrados sin
   registro externo. La base del CTR sigue íntegra; falta la prueba externa de
   esos episodios. El job de reconciliación es agenda del ADR-021.
2. **Pérdida del journal**: si la institución pierde los JSONL se pierde la
   evidencia externa. Replicarlos es responsabilidad institucional.
3. **Confianza en la institución**: el modelo supone que la institución
   custodia la clave privada y el journal de buena fe. La separación de roles
   (clave generada por la institución, journal en su infraestructura, código
   del equipo de investigación) lo dificulta pero no lo impide. Anclar en
   OpenTimestamps o un log de transparencia queda como agenda del ADR-021.
4. **Reimplementaciones**: una verificación escrita en otro lenguaje tiene que
   respetar el buffer canónico bit a bit; el caso golden sirve para probarla.

## Prueba de humo del servicio

```bash
# En otra terminal, desde la raíz del repo
uv run uvicorn integrity_attestation_service.main:app --port 8012

bash scripts/smoke-test-attestation.sh            # default http://127.0.0.1:8012
bash scripts/smoke-test-attestation.sh <url>
```

Recorre health, clave pública, un POST válido, un POST inválido (422), el
JSONL del día y la verificación con `verify-attestations.py`.
