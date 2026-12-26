"""Autenticación y autorización del content-service."""

from content_service.auth.dependencies import (
    CONTENT_OVERSIGHT_ROLES,
    MATERIAL_UPLOAD_ROLES,
    RETRIEVAL_ROLES,
    User,
    assert_lee_material,
    assert_material_owner,
    assert_staff_de_materia,
    get_current_user,
    get_db,
    materias_como_staff,
    require_role,
)

__all__ = [
    "CONTENT_OVERSIGHT_ROLES",
    "MATERIAL_UPLOAD_ROLES",
    "RETRIEVAL_ROLES",
    "User",
    "assert_lee_material",
    "assert_material_owner",
    "assert_staff_de_materia",
    "get_current_user",
    "get_db",
    "materias_como_staff",
    "require_role",
]
