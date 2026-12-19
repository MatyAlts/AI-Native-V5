"""Modelos SQLAlchemy del evaluation-service."""

from evaluation_service.models.base import Base, TenantMixin, TimestampMixin, fk_uuid, uuid_pk
from evaluation_service.models.entregas import Calificacion, Entrega
from evaluation_service.models.pedidos_ayuda import PedidoAyuda
from evaluation_service.models.presencias import PresenciaCorreccion

__all__ = [
    "Base",
    "Calificacion",
    "Entrega",
    "PedidoAyuda",
    "PresenciaCorreccion",
    "TenantMixin",
    "TimestampMixin",
    "fk_uuid",
    "uuid_pk",
]
