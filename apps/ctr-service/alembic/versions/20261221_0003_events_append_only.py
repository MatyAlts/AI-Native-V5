"""events_append_only

Revision ID: 20261221_0003
Revises: 20260721_0002
Create Date: 2026-12-21

Impone en la base el invariante de ADR-010: la tabla `events` del CTR es
append-only.

Un trigger BEFORE UPDATE OR DELETE (por fila) y otro BEFORE TRUNCATE (por
sentencia) rechazan toda modificacion de eventos persistidos, SIN excepcion.
La unica excepcion del invariante (`Episode.integrity_compromised`) vive en
`episodes`, no en `events`; esa tabla no lleva trigger bloqueante.

Los triggers aplican a todos los roles.

No cambia ningun formato de hash ni el payload de los eventos.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "20261221_0003"
down_revision: str | None = "20260721_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Se exponen como constantes para que el test de integracion ejecute
# exactamente este SQL.
CREATE_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'events es append-only (ADR-010): % no permitido', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$$
"""

CREATE_ROW_TRIGGER_SQL = """
CREATE TRIGGER trg_events_no_update_delete
    BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_append_only()
"""

CREATE_TRUNCATE_TRIGGER_SQL = """
CREATE TRIGGER trg_events_no_truncate
    BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION events_append_only()
"""


def upgrade() -> None:
    op.execute(CREATE_FUNCTION_SQL)
    op.execute("DROP TRIGGER IF EXISTS trg_events_no_update_delete ON events")
    op.execute(CREATE_ROW_TRIGGER_SQL)
    op.execute("DROP TRIGGER IF EXISTS trg_events_no_truncate ON events")
    op.execute(CREATE_TRUNCATE_TRIGGER_SQL)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_events_no_truncate ON events")
    op.execute("DROP TRIGGER IF EXISTS trg_events_no_update_delete ON events")
    op.execute("DROP FUNCTION IF EXISTS events_append_only()")
