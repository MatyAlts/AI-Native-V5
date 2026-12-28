# Runbook: trigger append-only sobre `events` (ctr_store)

Migracion: `apps/ctr-service/alembic/versions/20261221_0003_events_append_only.py`.

## Que hace

Dos triggers sobre `events` rechazan `UPDATE`, `DELETE` y `TRUNCATE` con
`insufficient_privilege`, sin excepcion y para cualquier rol (incluidos el
dueño y el superusuario). `events` queda append-only tambien en la base
(ADR-010). La marca `integrity_compromised` y el resto del estado mutable
viven en `episodes`, que no lleva trigger bloqueante. No cambia ningun
formato de hash ni el payload de los eventos.

## Despliegue en produccion (lo aplica quien opera la base)

1. Backup verificado (`scripts/backup.sh`).
2. Aplicar la migracion como hasta ahora (`alembic -c apps/ctr-service/alembic.ini upgrade head`
   con la URL de migracion de `ctr_store`). Es instantanea: crea una funcion y dos triggers, no toca filas.
3. Verificar:

```sql
SELECT tgname, tgenabled FROM pg_trigger
WHERE tgrelid = 'events'::regclass AND NOT tgisinternal;
-- esperado: trg_events_no_update_delete y trg_events_no_truncate, tgenabled = 'O'
```

4. Prueba de rechazo (la transaccion se descarta; el trigger la corta antes de tocar filas):

```sql
BEGIN;
TRUNCATE events;   -- esperado: ERROR events es append-only (ADR-010): TRUNCATE no permitido
ROLLBACK;
```

5. Cerrar un episodio real y comprobar que se persiste (el worker solo hace INSERT en `events`).

Rollback: `alembic downgrade 20260721_0002` elimina los triggers y la funcion.

## Impacto en scripts

- `scripts/reset-to-seed.sh` y los seeds (`seed-3-comisiones.py`, `seed-demo-data.py`,
  `seed-utn-prog1-cohorte-30.py`) borran eventos: ahora lo hacen con
  `session_replication_role = replica` en su propia sesion/transaccion. Son solo de desarrollo y
  exigen superusuario; no correrlos contra produccion.
- `scripts/restore.sh`: hace `DROP DATABASE` + `CREATE DATABASE` + `pg_restore` como `PG_ADMIN_USER`.
  Los triggers viajan en el dump y `pg_restore` los crea despues de cargar los datos, asi que la
  restauracion no se ve afectada. Al terminar, el script verifica que los dos triggers esten
  activos y termina con error si falta alguno; el ensayo trimestral
  (`docs/runbooks/backups-y-restauracion.md`) ademas comprueba que rechacen un `TRUNCATE`.
- `scripts/olvidar-alumno.py` actualiza `episodes.student_pseudonym` y sobre `events` solo lee: no cambia. El evento `episodio_abierto` conserva el pseudonimo original en su payload; es un limite declarado del olvido (runbook del piloto, I06).
