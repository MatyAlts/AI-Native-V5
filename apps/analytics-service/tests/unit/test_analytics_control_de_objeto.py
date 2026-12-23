"""Las rutas de analisis miran de quien es lo que devuelven.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-009)
----------------------------------------------------------
Cinco rutas del analytics-service pedian solo los headers de identidad. Con
Clerk toda cuenta trae `estudiante,docente`, asi que cualquiera:

- corria el A/B de perfiles, sin tope de tamano;
- pedia el kappa con el `cohort_id` de otra comision y consultaba el lenguaje
  de episodios ajenos;
- leia el acuerdo inter-jueces de cualquier materia;
- leia los tiempos por nivel de cualquier episodio;
- pedia sus alertas con el `comision_id` de otra comision y recibia las
  estadisticas de esa cohorte.

EL ARREGLO
----------
Cada ruta comprueba la pertenencia de lo que le piden antes de leerlo. El A/B
queda para administracion y con topes.

Se llama a los handlers directamente, con las consultas de membresia
reemplazadas. Viven en `tests/unit/`, que es lo que corre el CI.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from analytics_service.routes import analytics as ruta
from analytics_service.services import export as servicio_export
from fastapi import HTTPException
from pydantic import ValidationError

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USUARIO = UUID("11111111-1111-1111-1111-111111111111")
OTRO_ALUMNO = UUID("22222222-2222-2222-2222-222222222222")
COM_PROPIA = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
COM_AJENA = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
MATERIA = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = "estudiante,docente"


class _LecturaError(Exception):
    """Se llego a la lectura de datos: el control dejo pasar."""


def _prohibir_lectura(monkeypatch: pytest.MonkeyPatch) -> None:
    def _motor() -> Any:
        raise _LecturaError

    monkeypatch.setattr(ruta, "get_ctr_engine", _motor)
    monkeypatch.setattr(ruta, "get_classifier_engine", _motor)


@pytest.fixture
def produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Control prendido, datos reales, y staff solo de `COM_PROPIA`."""
    monkeypatch.setattr(ruta, "_control_activo", lambda: True)
    monkeypatch.setattr(servicio_export, "_real_data_source_enabled", lambda: True)

    async def _assert_member(user_id: UUID, comision_id: UUID, tenant_id: UUID) -> None:
        if comision_id != COM_PROPIA:
            raise HTTPException(status_code=403, detail="No tenes acceso.")

    async def _comisiones(user_id: UUID, tenant_id: UUID) -> set[UUID]:
        return {COM_PROPIA}

    monkeypatch.setattr(ruta, "assert_comision_member", _assert_member)
    monkeypatch.setattr(ruta, "_comisiones_del_usuario", _comisiones)


# ── A/B de perfiles: solo administracion, con topes ───────────────────


async def test_ab_de_perfiles_rechaza_a_quien_no_es_administracion() -> None:
    req = ruta.ABTestRequest(episodes=[], profiles=[])

    with pytest.raises(HTTPException) as exc:
        await ruta.ab_test_profiles(
            req, x_user_roles=ROLES_DE_PRODUCCION, tenant_id=TENANT, user_id=USUARIO
        )

    assert exc.value.status_code == 403


async def test_ab_de_perfiles_deja_pasar_a_administracion() -> None:
    req = ruta.ABTestRequest(episodes=[], profiles=[])

    with pytest.raises(HTTPException) as exc:
        await ruta.ab_test_profiles(
            req, x_user_roles="docente,docente_admin", tenant_id=TENANT, user_id=USUARIO
        )

    # Paso el control: lo frena la validacion de "al menos 2 episodios".
    assert exc.value.status_code == 400


def test_ab_de_perfiles_tiene_tope_de_episodios_perfiles_y_eventos() -> None:
    episodio = {"episode_id": "e", "events": [], "human_label": "autonomo"}
    perfil = {"name": "p", "version": "1", "thresholds": {}}

    with pytest.raises(ValidationError):
        ruta.ABTestRequest(episodes=[episodio] * 201, profiles=[perfil])
    with pytest.raises(ValidationError):
        ruta.ABTestRequest(episodes=[episodio], profiles=[perfil] * 11)
    with pytest.raises(ValidationError):
        ruta.ABTestRequest(episodes=[{**episodio, "events": [{}] * 5001}], profiles=[perfil])

    ruta.ABTestRequest(episodes=[episodio] * 200, profiles=[perfil] * 10)


# ── Kappa ─────────────────────────────────────────────────────────────


def _rating(episode_id: str) -> ruta.KappaRatingIn:
    return ruta.KappaRatingIn(
        episode_id=episode_id,
        rater_a="apropiacion_reflexiva",
        rater_b="apropiacion_reflexiva",
    )


def test_kappa_tiene_tope_de_ratings() -> None:
    with pytest.raises(ValidationError):
        ruta.KappaRequest(ratings=[_rating("ep")] * 2001)


async def test_kappa_rechaza_el_cohort_id_de_una_comision_ajena(produccion: None) -> None:
    req = ruta.KappaRequest(ratings=[_rating("ep1")], cohort_id=COM_AJENA)

    with pytest.raises(HTTPException) as exc:
        await ruta.compute_kappa(
            req,
            language=None,
            x_user_roles=ROLES_DE_PRODUCCION,
            tenant_id=TENANT,
            user_id=USUARIO,
        )

    assert exc.value.status_code == 403


async def test_kappa_no_consulta_el_lenguaje_de_episodios_ajenos(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    propio, ajeno = uuid4(), uuid4()
    consultados: list[set[UUID]] = []

    async def _de_mis_comisiones(
        episode_ids: list[UUID], comisiones: set[UUID], tenant_id: UUID
    ) -> set[UUID]:
        assert comisiones == {COM_PROPIA}
        return {propio}

    async def _lenguajes(tenant_id: UUID, episode_ids: list[UUID]) -> dict[UUID, str]:
        consultados.append(set(episode_ids))
        return dict.fromkeys(episode_ids, "java")

    monkeypatch.setattr(ruta, "_episodios_de_comisiones", _de_mis_comisiones)
    monkeypatch.setattr(ruta, "_lenguajes_de_episodios", _lenguajes)

    lenguajes = await ruta._resolve_kappa_languages(
        [_rating(str(propio)), _rating(str(ajeno))],
        TENANT,
        user_id=USUARIO,
        roles=frozenset({"estudiante", "docente"}),
    )

    assert consultados == [{propio}]
    assert lenguajes == {str(propio): "java", str(ajeno): "python"}


async def test_kappa_de_administracion_consulta_todos_los_episodios(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uno, otro = uuid4(), uuid4()

    async def _lenguajes(tenant_id: UUID, episode_ids: list[UUID]) -> dict[UUID, str]:
        return dict.fromkeys(episode_ids, "java")

    monkeypatch.setattr(ruta, "_lenguajes_de_episodios", _lenguajes)

    lenguajes = await ruta._resolve_kappa_languages(
        [_rating(str(uno)), _rating(str(otro))],
        TENANT,
        user_id=USUARIO,
        roles=frozenset({"superadmin"}),
    )

    assert lenguajes == {str(uno): "java", str(otro): "java"}


# ── Acuerdo inter-jueces por materia ──────────────────────────────────


async def test_acuerdo_por_materia_rechaza_a_quien_no_es_staff_de_la_materia(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _no_es_staff(user_id: UUID, materia_id: UUID, tenant_id: UUID) -> bool:
        return False

    monkeypatch.setattr(ruta, "_es_staff_de_materia", _no_es_staff)
    _prohibir_lectura(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await ruta.interrater_aggregate(
            MATERIA,
            protocol="ejes",
            x_user_roles=ROLES_DE_PRODUCCION,
            tenant_id=TENANT,
            user_id=USUARIO,
        )

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    ("roles", "es_staff"),
    [(ROLES_DE_PRODUCCION, True), ("docente_admin", False)],
)
async def test_acuerdo_por_materia_deja_pasar_al_staff_y_a_administracion(
    produccion: None, monkeypatch: pytest.MonkeyPatch, roles: str, es_staff: bool
) -> None:
    async def _staff(user_id: UUID, materia_id: UUID, tenant_id: UUID) -> bool:
        return es_staff

    monkeypatch.setattr(ruta, "_es_staff_de_materia", _staff)
    _prohibir_lectura(monkeypatch)

    # Paso el control: llega a la lectura.
    with pytest.raises(_LecturaError):
        await ruta.interrater_aggregate(
            MATERIA, protocol="ejes", x_user_roles=roles, tenant_id=TENANT, user_id=USUARIO
        )


# ── Tiempos por nivel de un episodio ──────────────────────────────────


def _episodio_de(monkeypatch: pytest.MonkeyPatch, contexto: tuple[UUID, UUID] | None) -> None:
    async def _buscar(episode_id: UUID, tenant_id: UUID) -> tuple[UUID, UUID] | None:
        return contexto

    monkeypatch.setattr(ruta, "_episodio_de", _buscar)


async def test_niveles_rechaza_el_episodio_de_una_comision_ajena(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _episodio_de(monkeypatch, (COM_AJENA, OTRO_ALUMNO))
    _prohibir_lectura(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await ruta.get_n_level_distribution(
            uuid4(), language=None, tenant_id=TENANT, user_id=USUARIO
        )

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    "contexto",
    [(COM_AJENA, USUARIO), (COM_PROPIA, OTRO_ALUMNO)],
    ids=["el_dueno", "staff_de_la_comision"],
)
async def test_niveles_deja_pasar_al_dueno_y_al_staff_de_la_comision(
    produccion: None, monkeypatch: pytest.MonkeyPatch, contexto: tuple[UUID, UUID]
) -> None:
    _episodio_de(monkeypatch, contexto)
    _prohibir_lectura(monkeypatch)

    with pytest.raises(_LecturaError):
        await ruta.get_n_level_distribution(
            uuid4(), language=None, tenant_id=TENANT, user_id=USUARIO
        )


async def test_niveles_de_un_episodio_inexistente_es_404(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _episodio_de(monkeypatch, None)
    _prohibir_lectura(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await ruta.get_n_level_distribution(
            uuid4(), language=None, tenant_id=TENANT, user_id=USUARIO
        )

    assert exc.value.status_code == 404


# ── Mis alertas ───────────────────────────────────────────────────────


def _inscripto(monkeypatch: pytest.MonkeyPatch, valor: bool) -> None:
    async def _esta(user_id: UUID, comision_id: UUID, tenant_id: UUID) -> bool:
        return valor

    monkeypatch.setattr(ruta, "_esta_inscripto", _esta)


async def test_mis_alertas_rechaza_una_comision_donde_no_estoy(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _inscripto(monkeypatch, False)

    async def _no_debia(**_k: Any) -> Any:
        raise _LecturaError

    monkeypatch.setattr(ruta, "get_student_alerts", _no_debia)

    with pytest.raises(HTTPException) as exc:
        await ruta.get_my_student_alerts(
            COM_AJENA, language=None, tenant_id=TENANT, user_id=USUARIO
        )

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    ("comision", "inscripto"),
    [(COM_AJENA, True), (COM_PROPIA, False)],
    ids=["alumno_inscripto", "staff_de_la_comision"],
)
async def test_mis_alertas_deja_pasar_al_inscripto_y_al_staff(
    produccion: None, monkeypatch: pytest.MonkeyPatch, comision: UUID, inscripto: bool
) -> None:
    _inscripto(monkeypatch, inscripto)
    pedidos: list[dict[str, Any]] = []

    async def _alertas(**kwargs: Any) -> str:
        pedidos.append(kwargs)
        return "alertas"

    monkeypatch.setattr(ruta, "get_student_alerts", _alertas)

    respuesta = await ruta.get_my_student_alerts(
        comision, language=None, tenant_id=TENANT, user_id=USUARIO
    )

    assert respuesta == "alertas"
    assert pedidos[0]["student_pseudonym"] == USUARIO
    assert pedidos[0]["comision_id"] == comision
