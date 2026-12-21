"""La codificacion inter-jueces exige ser staff de la comision, no solo un rol.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-CTR-007)
--------------------------------------------------------
`GET /api/v1/interrater/sample` y `POST /api/v1/interrater/ratings` autorizaban
con `require_role("docente", ...)`, y con Clerk TODA cuenta trae `docente`.
Cualquier cuenta podia listar episodios de cualquier comision y guardar
etiquetas en el conjunto con el que se calcula el acuerdo (kappa). Ademas el
guardado aceptaba `episode_id` y `comision_id` tal como llegaban.

EL ARREGLO
----------
- `sample`: `assert_docente_de_comision` por cada comision pedida.
- `ratings`: `assert_docente_de_comision` sobre la comision del cuerpo, y el
  episodio tiene que tener una clasificacion en esa comision (404 si no).
- La supervision (`superadmin`, `docente_admin`) pasa siempre.

Los usuarios llevan los roles que emite el gateway en produccion
(`estudiante,docente`). Son unitarios (la sesion es un doble y la membresia se
reemplaza por el seam de `auth.acceso`) y viven en `tests/unit/`, que es lo que
corre el CI.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from classifier_service.auth import User, acceso
from classifier_service.config import settings
from classifier_service.routes import interrater as ruta
from fastapi import HTTPException

TENANT = UUID("11111111-1111-1111-1111-111111111111")
COM_A = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COM_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
EPISODIO = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = {"estudiante", "docente"}


def _user(roles: set[str] | None = None) -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=frozenset(ROLES_DE_PRODUCCION if roles is None else roles),
        realm=str(TENANT),
    )


class _Resultado:
    def __init__(self, filas: list[Any]) -> None:
        self._filas = filas

    def first(self) -> Any:
        return self._filas[0] if self._filas else None

    def all(self) -> list[Any]:
        return self._filas


class _Sesion:
    """Doble de la sesion: toda consulta devuelve `filas` y queda anotada."""

    def __init__(self, filas: list[Any]) -> None:
        self.filas = filas
        self.sentencias: list[Any] = []
        self.commits = 0

    async def execute(self, stmt: Any, *_a: Any, **_k: Any) -> _Resultado:
        self.sentencias.append(stmt)
        return _Resultado(self.filas)

    async def commit(self) -> None:
        self.commits += 1

    @property
    def inserts(self) -> list[Any]:
        return [s for s in self.sentencias if getattr(s, "is_insert", False)]


@pytest.fixture
def sesion(monkeypatch: pytest.MonkeyPatch) -> _Sesion:
    """Sesion donde el episodio SI tiene una clasificacion en la comision."""
    s = _Sesion([(EPISODIO, COM_A)])

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID) -> Any:
        yield s

    monkeypatch.setattr(ruta, "tenant_session", _tenant_session)
    return s


def _produccion(monkeypatch: pytest.MonkeyPatch, *, miembro: set[UUID] | None) -> None:
    """Base academica cargada; `miembro` son las comisiones del usuario.

    `None` = la consulta de membresia no se tiene que hacer.
    """
    monkeypatch.setattr(settings, "enforce_comision_access", True)
    monkeypatch.setattr(settings, "academic_db_url", "postgresql://x")

    async def _membresia(tenant_id: UUID, user_id: UUID, comision_id: UUID) -> bool:
        if miembro is None:
            raise AssertionError("no debia consultar usuarios_comision")
        return comision_id in miembro

    monkeypatch.setattr(acceso, "es_miembro_de_comision", _membresia)


def _rating(comision_id: UUID = COM_A) -> ruta.RatingIn:
    return ruta.RatingIn(
        episode_id=EPISODIO,
        comision_id=comision_id,
        label="apropiacion_reflexiva",
        protocol="ejes",
    )


# ── POST /ratings ─────────────────────────────────────────────────────


async def test_guardar_una_etiqueta_sin_membresia_da_403_y_no_escribe(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro=set())

    with pytest.raises(HTTPException) as exc:
        await ruta.save_rating(_rating(), user=_user())

    assert exc.value.status_code == 403
    assert sesion.inserts == []
    assert sesion.commits == 0


async def test_ser_staff_de_otra_comision_no_alcanza(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro={COM_B})

    with pytest.raises(HTTPException) as exc:
        await ruta.save_rating(_rating(COM_A), user=_user())

    assert exc.value.status_code == 403
    assert sesion.inserts == []


async def test_el_staff_de_la_comision_guarda_su_etiqueta(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro={COM_A})

    await ruta.save_rating(_rating(), user=_user())

    assert len(sesion.inserts) == 1
    assert sesion.commits == 1


async def test_un_episodio_sin_clasificacion_en_la_comision_da_404(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    """El staff tampoco puede etiquetar un episodio inventado o de otra comision."""
    _produccion(monkeypatch, miembro={COM_A})
    sesion.filas = []

    with pytest.raises(HTTPException) as exc:
        await ruta.save_rating(_rating(), user=_user())

    assert exc.value.status_code == 404
    assert sesion.inserts == []
    assert sesion.commits == 0


async def test_la_supervision_guarda_sin_consultar_membresia(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro=None)

    await ruta.save_rating(_rating(), user=_user({"docente_admin"}))

    assert len(sesion.inserts) == 1


async def test_sin_base_academica_guardar_falla_cerrado(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro=None)
    monkeypatch.setattr(settings, "academic_db_url", "")

    with pytest.raises(HTTPException) as exc:
        await ruta.save_rating(_rating(), user=_user())

    assert exc.value.status_code == 503
    assert sesion.inserts == []


# ── GET /sample ───────────────────────────────────────────────────────


async def test_pedir_la_muestra_sin_membresia_da_403_y_no_consulta(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro=set())

    with pytest.raises(HTTPException) as exc:
        await ruta.get_sample(comision_id=[COM_A], per_eje=50, user=_user())

    assert exc.value.status_code == 403
    assert sesion.sentencias == []


async def test_la_muestra_exige_membresia_en_todas_las_comisiones_pedidas(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro={COM_A})

    with pytest.raises(HTTPException) as exc:
        await ruta.get_sample(comision_id=[COM_A, COM_B], per_eje=50, user=_user())

    assert exc.value.status_code == 403
    assert sesion.sentencias == []


async def test_el_staff_de_la_comision_recibe_la_muestra(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro={COM_A})

    out = await ruta.get_sample(comision_id=[COM_A], per_eje=50, user=_user())

    assert out.n == 1
    assert out.episodes[0].episode_id == str(EPISODIO)
    assert out.episodes[0].comision_id == str(COM_A)


async def test_sin_base_academica_la_muestra_falla_cerrado(
    monkeypatch: pytest.MonkeyPatch, sesion: _Sesion
) -> None:
    _produccion(monkeypatch, miembro=None)
    monkeypatch.setattr(settings, "academic_db_url", "")

    with pytest.raises(HTTPException) as exc:
        await ruta.get_sample(comision_id=[COM_A], per_eje=50, user=_user())

    assert exc.value.status_code == 503
    assert sesion.sentencias == []
