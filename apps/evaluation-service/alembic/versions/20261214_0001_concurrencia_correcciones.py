"""concurrencia de correcciones entre docentes

Change `concurrencia-correcciones-docentes`. Tres piezas aditivas:

- `calificaciones.version` (INTEGER NOT NULL DEFAULT 1): token de concurrencia
  optimista. El PATCH de re-calificacion lo compara y lo incrementa en el mismo
  UPDATE, asi que comparar y escribir es atomico sin `SELECT ... FOR UPDATE`.
  Las filas existentes quedan en 1.
- `calificaciones.graded_by_email` (TEXT NULL): email de quien escribio la nota
  vigente, para nombrarlo en el aviso de choque. Las filas viejas quedan NULL
  ("otro docente"): no hay fuente confiable para rellenarlas.
- `presencias_correccion`: quien tiene abierta una entrega para corregir. Un
  aviso, no un bloqueo: la fila vence sola por `ultimo_aviso`. RLS `ENABLE` +
  `FORCE` + policy por tenant, misma receta que `pedidos_ayuda`.

La tabla `calificaciones` vive en `academic_main` y su schema se extiende desde
evaluation-service (ver `20260711_0001`). Idempotente, como las anteriores.

Revision ID: 20261214_0001
Revises: 20261028_0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261214_0001"
down_revision: str | None = "20261028_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    cols = {c["name"] for c in inspector.get_columns("calificaciones")}
    if "version" not in cols:
        op.add_column(
            "calificaciones",
            sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        )
    if "graded_by_email" not in cols:
        op.add_column(
            "calificaciones",
            sa.Column("graded_by_email", sa.Text(), nullable=True),
        )

    if "presencias_correccion" in set(inspector.get_table_names()):
        return

    op.create_table(
        "presencias_correccion",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entrega_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column(
            "desde", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        sa.Column(
            "ultimo_aviso",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.PrimaryKeyConstraint("id", name="pk_presencias_correccion"),
        sa.ForeignKeyConstraint(
            ["entrega_id"],
            ["entregas.id"],
            name="fk_presencias_correccion_entrega_id_entregas",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("entrega_id", "user_id", name="uq_presencias_correccion_entrega_user"),
    )

    op.execute("ALTER TABLE presencias_correccion ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE presencias_correccion FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY presencias_correccion_tenant_isolation ON presencias_correccion "
        "USING (tenant_id = current_setting('app.current_tenant', true)::uuid)"
    )


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if "presencias_correccion" in set(inspector.get_table_names()):
        op.execute(
            "DROP POLICY IF EXISTS presencias_correccion_tenant_isolation ON presencias_correccion"
        )
        op.drop_table("presencias_correccion")

    cols = {c["name"] for c in inspector.get_columns("calificaciones")}
    if "graded_by_email" in cols:
        op.drop_column("calificaciones", "graded_by_email")
    if "version" in cols:
        op.drop_column("calificaciones", "version")
