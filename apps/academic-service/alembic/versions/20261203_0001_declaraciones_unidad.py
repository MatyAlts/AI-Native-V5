"""HU-085: declaracion "¿Estás listo para el TP?" por unidad

Revision ID: 20261203_0001
Revises: 20261125_0001
Create Date: 2026-12-03

- `unidades.declaraciones` (JSONB, nullable): lista de textos que escribe el
  docente ("Sé declarar variables con Definir", ...). Null o vacia = sin
  declaracion, los TP se habilitan como antes.
- Tabla `declaraciones_unidad`: una fila por (unidad, alumno) cuando el alumno
  marco todas. UNIQUE (unidad_id, student_pseudonym). `declaraciones` guarda
  los textos que marco.

RLS: ENABLE + FORCE ROW LEVEL SECURITY y policy de tenant, mismo patron que la
migracion anterior (20261125_0001, ADR-001).

Aditiva: no toca filas existentes. El downgrade borra las declaraciones de los
alumnos y los textos del docente; hacer dump antes en produccion.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261203_0001"
down_revision: str | None = "20261125_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("unidades", sa.Column("declaraciones", postgresql.JSONB(), nullable=True))

    op.create_table(
        "declaraciones_unidad",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "unidad_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("unidades.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("student_pseudonym", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("declaraciones", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.UniqueConstraint("unidad_id", "student_pseudonym", name="uq_declaracion_unidad_alumno"),
    )
    op.create_index("ix_declaraciones_unidad_tenant_id", "declaraciones_unidad", ["tenant_id"])
    op.create_index("ix_declaraciones_unidad_unidad_id", "declaraciones_unidad", ["unidad_id"])

    op.execute("ALTER TABLE declaraciones_unidad ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE declaraciones_unidad FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY declaraciones_unidad_tenant_isolation ON declaraciones_unidad "
        "USING (tenant_id = current_setting('app.current_tenant')::uuid)"
    )


def downgrade() -> None:
    """Borra las declaraciones de los alumnos y la columna del docente. Dump antes."""
    op.execute(
        "DROP POLICY IF EXISTS declaraciones_unidad_tenant_isolation ON declaraciones_unidad"
    )
    op.execute("ALTER TABLE declaraciones_unidad DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_declaraciones_unidad_unidad_id", table_name="declaraciones_unidad")
    op.drop_index("ix_declaraciones_unidad_tenant_id", table_name="declaraciones_unidad")
    op.drop_table("declaraciones_unidad")
    op.drop_column("unidades", "declaraciones")
