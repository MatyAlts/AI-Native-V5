"""Modelo de `presencias_correccion`: que docente tiene abierta una entrega para corregir.

Es un aviso, no un bloqueo (change `concurrencia-correcciones-docentes`). El
navegador del docente refresca `ultimo_aviso` cada 30 s; una fila cuenta como
presente solo mientras ese aviso tenga 90 s o menos, y vence sola sin que nadie
la libere. `desde` marca el comienzo del tramo actual: se reinicia si la fila
anterior ya habia vencido.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from evaluation_service.models.base import Base, TenantMixin

# Ventana en la que un aviso cuenta como "esta corrigiendo". Es 90 s y no 60 porque
# con la pestana en segundo plano el navegador espacia los timers a uno por minuto.
VENTANA_PRESENCIA_SEGUNDOS = 90
# Las filas de una entrega con un aviso mas viejo que esto se borran en cada PUT.
LIMPIEZA_PRESENCIA_SEGUNDOS = 600


class PresenciaCorreccion(Base, TenantMixin):
    __tablename__ = "presencias_correccion"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    entrega_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("entregas.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    desde: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )
    ultimo_aviso: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
    )

    __table_args__ = (
        UniqueConstraint("entrega_id", "user_id", name="uq_presencias_correccion_entrega_user"),
    )
