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
CTR (el `chain_hash` del evento de cierre) y en un registro externo firmado que
la plataforma no controla. Sin el segundo, alguien con acceso total a la base
podría modificar eventos, recalcular la cadena entera y la manipulación no se
podría detectar desde adentro. Con el registro externo, esa manipulación deja
de coincidir con una firma hecha en el momento del cierre.

## Diseño

| Componente | Rol |
|---|---|
| `ctr-service` (workers de partición) | Al persistir un `episodio_cerrado`, después del commit, publica en el stream Redis `attestation.requests`. Si falla, lo loguea y sigue: el cierre no se revierte. |
| `integrity-attestation-service` (8012) | Consume el stream con un único consumidor (grupo `attestation_workers`), firma con una clave Ed25519 institucional y agrega una línea a `attestations-AAAA-MM-DD.jsonl`. |
| `scripts/verify-attestations.py` | Herramienta independiente para el auditor: verifica las firmas con la clave pública, detecta duplicados y cruza el journal con los cierres de la base. |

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

El journal vive en el host institucional y la base del CTR en la plataforma, y
ninguno de los dos llega al otro. Por eso el procedimiento tiene dos lados: en
la plataforma se **exportan** los cierres de la base (paso 4) y donde está el
journal se **cruzan** con las attestations (paso 5). Todo es de solo lectura.

### 1. Clave pública institucional y su huella

La clave se obtiene de dos fuentes independientes y tienen que coincidir:

1. `GET <url-del-servicio>/api/v1/attestations/pubkey` (PEM; el header
   `X-Signer-Pubkey-Id` trae su identificador).
2. El responsable de infraestructura de la institución, por un canal aparte
   (no el mismo servidor): entrega el PEM o, como mínimo, su huella SHA-256.

Además, cuando la institución genere la clave, queda una copia en este
repositorio como `docs/pilot/attestation-pubkey.pem` (hoy hay solo un marcador,
`attestation-pubkey.pem.PLACEHOLDER`, con los pasos para reemplazarlo). La
copia del repositorio sirve para reproducir una auditoría, no para confiar en
la clave: la confianza sale de la huella confirmada por el canal aparte.

La huella es el SHA-256 de los 32 bytes de la clave. Sus primeros 12
caracteres son el `signer_pubkey_id` de cada línea del journal. Se calcula sin
la plataforma:

```bash
grep -v '^-----' pubkey.pem | base64 -d | tail -c 32 | sha256sum     # en macOS: shasum -a 256
```

El verificador imprime la misma huella al cargar cada clave. Con
`--huella-sha256 <hex>` (repetible) exige que toda clave del llavero tenga una
de las huellas indicadas y, si no, sale con 2. El auditor pasa ahí la huella
que recibió por el canal aparte.

La clave de ejemplo del repositorio (`dev-keys/dev-public.pem`) no sirve para
auditar: su privada es pública. El verificador la rechaza con salida 2, salvo
con `--modo-desarrollo`, que es solo para entornos locales.

### 2. Journal del período

```bash
# Un archivo por día del período auditado
curl -o attestations-AAAA-MM-DD.jsonl \
    <url-del-servicio>/api/v1/attestations/AAAA-MM-DD
```

O acceso directo al almacenamiento institucional, coordinado con la
institución. Los archivos tienen que cubrir todos los días del período: un día
que falta aparece en el paso 5 como episodios cerrados sin attestation.

### 3. Verificar firmas y duplicados

```bash
uv run python scripts/verify-attestations.py \
    --jsonl-dir ./attestations/ \
    --pubkey-pem ./pubkey.pem \
    --huella-sha256 <huella recibida por el canal aparte> \
    --verbose
```

Códigos de salida:

| Código | Significado |
|---|---|
| 0 | La verificación pasó. |
| 1 | La verificación falló: firma inválida, firmante fuera del llavero, registro malformado, duplicados en conflicto, duplicados idénticos con `--estricto`, o diferencias en el cruce con la base (paso 5). |
| 2 | Error de entrada: directorio o PEM inexistente o ilegible, ningún archivo `attestations-*.jsonl` (con `--permitir-vacio` este caso sale con 0), clave de ejemplo sin `--modo-desarrollo`, huella que no coincide, exportación ilegible o base inaccesible. |

El llavero se arma repitiendo `--pubkey-pem` o con `--keyring-dir` (todos los
`*.pem` del directorio, que tienen que ser claves públicas). Si hubo rotación
de clave, hay que incluir también las anteriores.

Duplicados (el mismo `episode_id` en más de una línea):

| Caso | Qué hace el verificador |
|---|---|
| **En conflicto**: las líneas difieren en hash final, total de eventos, tenant o `ts` de cierre. | Falla (salida 1) y lista los episodios. Un episodio tiene un solo cierre firmado; dos versiones distintas no pueden ser ciertas a la vez. |
| **Idénticos**: la misma attestation escrita dos veces. | Advierte y no falla. Pasa en journals anteriores al control de duplicados del servicio, cuando el consumidor reentregaba un mensaje. Con `--estricto` también falla. |

### 4. Exportar los cierres de la base del CTR (en la plataforma)

Lo corre un responsable del piloto, desde una máquina que llega a la base:

```bash
# La URL va en una variable de entorno de la sesión, nunca en un archivo.
export CTR_AUDIT_DB_URL='postgresql://<rol-de-solo-lectura>@<host>/ctr_store'
uv run python scripts/verify-attestations.py \
    --exportar-cierres cierres-ctr.csv \
    --ctr-db-url-env CTR_AUDIT_DB_URL \
    --tenant-id <uuid-del-tenant>
```

- El nombre de la variable es libre: se pasa con `--ctr-db-url-env`. También
  existe `--ctr-db-url`, pero un parámetro queda a la vista en la lista de
  procesos.
- El comando abre una transacción `READ ONLY` y hace dos `SELECT` (sobre
  `episodes` y `events`). Conviene además un rol de base sin permisos de
  escritura.
- `--tenant-id` es necesario si el rol está sujeto a RLS (sin él no ve filas) y
  recomendable siempre: limita la exportación a la universidad auditada.
- La extensión elige el formato: `.csv` o `.json`.

Formato de la exportación (`cierres_ctr_v1`): una fila por evento
`episodio_cerrado`.

| Columna | Contenido |
|---|---|
| `episode_id` | UUID del episodio. |
| `tenant_id` | UUID del tenant. |
| `estado` | Estado actual del episodio (`closed`, `open`, `paused`, ...). Solo a los `closed` se les exige attestation. |
| `total_events` | `seq` del evento de cierre + 1. |
| `final_chain_hash` | `chain_hash` del evento `seq = total_events - 1`, que es el evento de cierre. |
| `ts_episode_closed` | `ts` del evento de cierre (ISO-8601 UTC con `Z`). |
| `closed_at` | Momento en que el worker persistió el cierre. Se usa para la tolerancia y el período. |
| `cadena_completa` | `true` si la cadena entera del episodio verifica con la misma función que `POST /api/v1/audit/episodes/{id}/verify`: hashes recomputados, `seq` contiguo desde 0, cantidad igual a `events_count` y último `chain_hash` igual a `last_chain_hash`. |

En CSV la primera línea es el encabezado con esas columnas. En JSON es
`{"formato": "cierres_ctr_v1", "generado_en": ..., "tenant_id": ..., "cierres": [...]}`.

El hash firmado **no** se compara con `episodes.last_chain_hash`: ese valor
cambia legítimamente cuando llega un `reflexion_completada` después del
cierre. Se compara con el `chain_hash` del evento de cierre.

El archivo no trae contenido de los eventos ni datos de estudiantes; se le
entrega al auditor junto con la fecha y hora en que se generó.

### 5. Cruzar el journal con la exportación (donde está el journal)

```bash
uv run python scripts/verify-attestations.py \
    --jsonl-dir ./attestations/ \
    --pubkey-pem ./pubkey.pem \
    --huella-sha256 <huella> \
    --cruce-export cierres-ctr.csv \
    --tenant-id <uuid-del-tenant> \
    --desde 2026-08-01T00:00:00Z --hasta 2026-12-01T00:00:00Z
```

Quien tenga a la vez el journal y acceso a la base puede saltear el archivo:
`--ctr-db-url-env CTR_AUDIT_DB_URL` en lugar de `--cruce-export`.

Solo cuentan las attestations con firma válida. El cruce informa, y salvo el
último caso todos hacen fallar (salida 1):

| Caso | Qué significa |
|---|---|
| Attestation sin episodio | El journal tiene una firma de un episodio que la base no cerró. |
| Attestation que no coincide | El evento `seq = total_events - 1` de la base no es un cierre, o su `chain_hash`, el tenant o el `ts` no son los firmados: la base cambió después del cierre. |
| Cadena incompleta | La attestation coincide, pero la cadena del episodio en la base no verifica entera. |
| Cerrado sin attestation | Un episodio `closed` sin firma externa, cerrado hace más que la tolerancia. |
| Cerrado sin evento de cierre | Un episodio `closed` cuya cadena no tiene `episodio_cerrado`. |
| Cierre reciente pendiente | Sin attestation, pero cerrado hace menos de `--tolerancia-horas` (default 24, el SLO del ADR-021). Se informa y no falla. |

Opciones del cruce:

- `--tolerancia-horas N`: ventana de los cierres recientes. Con `0` todo
  cierre sin attestation falla.
- `--desde` / `--hasta`: solo se exige attestation a los cierres con
  `closed_at` en ese período (por ejemplo, desde que el servicio de attestation
  está en marcha). Una attestation de un episodio fuera del período se coteja
  igual.
- `--tenant-id`: limita los dos lados a un tenant. Si la exportación es de un
  solo tenant y el journal tiene varios, hay que indicarlo o las attestations
  de los otros tenants salen como «sin episodio».

### 6. Qué informar

El reporte de auditoría lleva: la huella de la clave usada y por qué canal se
confirmó, los días del journal, la fecha de la exportación, la salida completa
del verificador y su código de salida. Un episodio puntual se puede revisar
además con `POST /api/v1/audit/episodes/{id}/verify` (lo hace la pantalla de
auditoría del web-admin).

## Limitaciones declaradas

1. **Attestations perdidas**: si Redis no estuvo disponible al cerrar, o si el
   servicio de attestation estuvo detenido tanto tiempo que el stream recortó
   entradas (`MAXLEN` aproximado de 100.000), hay episodios cerrados sin
   registro externo. La base del CTR sigue íntegra; falta la prueba externa de
   esos episodios. El cruce del paso 5 los lista; el job que los vuelve a
   pedir es agenda del ADR-021.
2. **Pérdida del journal**: si la institución pierde los JSONL se pierde la
   evidencia externa. Replicarlos es responsabilidad institucional.
3. **Confianza en la institución**: el modelo supone que la institución
   custodia la clave privada y el journal de buena fe. La separación de roles
   (clave generada por la institución, journal en su infraestructura, código
   del equipo de investigación) lo dificulta pero no lo impide. Anclar en
   OpenTimestamps o un log de transparencia queda como agenda del ADR-021.
4. **Líneas del journal sin encadenar**: las líneas no llevan número ni el
   hash de la anterior, así que quien controle el archivo puede quitar una
   línea sin que el journal solo lo delate. Lo detecta el cruce del paso 5
   (episodio cerrado sin attestation). Encadenar las líneas con un campo nuevo
   que no entre al buffer firmado queda como mejora opcional: cambia el formato
   del journal en el host institucional y no se hizo.
5. **Alcance de `cadena_completa`**: la exportación la calcula quien tiene
   acceso a la base. Prueba que la base es coherente consigo misma; lo que la
   ata al momento del cierre es la firma externa.
6. **Reimplementaciones**: una verificación escrita en otro lenguaje tiene que
   respetar el buffer canónico bit a bit; el caso golden sirve para probarla.

## Prueba de humo del servicio

```bash
# En otra terminal, desde la raíz del repo
ENVIRONMENT=development uv run uvicorn integrity_attestation_service.main:app --port 8012

bash scripts/smoke-test-attestation.sh            # default http://127.0.0.1:8012
bash scripts/smoke-test-attestation.sh <url>
```

Recorre health, clave pública, un POST válido, un POST inválido (422), el
JSONL del día y la verificación con `verify-attestations.py` (contra un
servicio local agrega `--modo-desarrollo`, porque firma con la clave de
ejemplo).
