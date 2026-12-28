"""hueco_visible_por_evento_perdido

Revision ID: 20261228_0004
Revises: 20261221_0003
Create Date: 2026-12-28

ANV5-CTR-006: cuando un evento va a la DLQ despues de haber consumido un
`seq`, ese `seq` queda sin ocupar y el hueco queda registrado.

  - `episodes.seq_perdidos`: cuantos `seq` consumio el episodio sin que quedara
    un evento persistido. El proximo `seq` esperado pasa a ser
    `events_count + seq_perdidos`. Arranca en 0 para todas las filas: los
    episodios existentes no cambian de comportamiento.
  - `dead_letters.hueco_desde` / `hueco_hasta`: rango de `seq` que quedo sin
    ocupar por ese descarte. NULL en las filas anteriores (sus `seq` fueron
    ocupados por eventos posteriores, no hay hueco que explicar).

Solo agrega columnas. No toca `events` ni sus triggers, ni las policies de
RLS, ni ningun formato de hash.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261228_0004"
down_revision: str | None = "20261221_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "episodes",
        sa.Column("seq_perdidos", sa.Integer, nullable=False, server_default=sa.text("0")),
    )
    op.add_column("dead_letters", sa.Column("hueco_desde", sa.Integer, nullable=True))
    op.add_column("dead_letters", sa.Column("hueco_hasta", sa.Integer, nullable=True))


def downgrade() -> None:
    # Con episodios que ya tienen huecos, volver atras deja al worker viejo
    # esperando `seq == events_count`: revisar `seq_perdidos > 0` antes.
    op.drop_column("dead_letters", "hueco_hasta")
    op.drop_column("dead_letters", "hueco_desde")
    op.drop_column("episodes", "seq_perdidos")
