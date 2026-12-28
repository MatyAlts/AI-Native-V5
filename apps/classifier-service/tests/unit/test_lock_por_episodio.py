"""Lock por episodio antes de llamar al juez (ANV5-AI-007).

Dos clasificaciones simultáneas del mismo episodio pasaban las dos el chequeo
de idempotencia y las dos llamaban al juez. Acá se prueba, con dobles:

  - que con el lock el juez se llama una sola vez y la segunda sale por el
    camino idempotente (y que sin lock se llamaría dos veces: el control);
  - el orden: lock, relectura, juez, guardado, y recién ahí se suelta;
  - que sin lock dentro del plazo no se clasifica (202 y pendiente anotado);
  - la clave del lock y el manejo de la conexión que lo retiene.

El lock real contra Postgres se prueba en `test_lock_episodio_postgres.py`.
"""

from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from classifier_service import db as db_module
from classifier_service.auth import User
from classifier_service.main import app
from classifier_service.models import Classification
from classifier_service.routes import classify_ep
from classifier_service.services import lock_episodio
from classifier_service.services.lock_episodio import clave_de_lock

# La función real, tomada al importar: la fixture `lock_de_episodio_en_memoria`
# (tests/conftest.py) reemplaza el atributo del módulo durante cada prueba.
from classifier_service.services.lock_episodio import lock_de_episodio as lock_real
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

RUTA = "classifier_service.routes.classify_ep"
TENANT = UUID("00000000-0000-0000-0000-000000000001")


def _usuario() -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="docente@utn.test",
        roles=frozenset({"docente"}),
        realm=str(TENANT),
    )


def _episodio(episode_id: UUID, comision_id: UUID) -> dict[str, Any]:
    return {
        "episode_id": str(episode_id),
        "comision_id": str(comision_id),
        "events": [
            {
                "seq": 0,
                "event_type": "episodio_abierto",
                "ts": "2026-09-01T10:00:00Z",
                "payload": {},
            },
            {
                "seq": 1,
                "event_type": "episodio_cerrado",
                "ts": "2026-09-01T10:05:00Z",
                "payload": {"reason": "completed"},
            },
        ],
    }


class _Base:
    """Base en memoria: lo que `clasificar_episodio` lee y escribe, y en qué orden."""

    def __init__(self) -> None:
        self.filas: list[Classification] = []
        self.pasos: list[str] = []
        self.llamadas_al_juez = 0
        self.juez_demora = 0.05

    @contextlib.asynccontextmanager
    async def tenant_session(self, _tenant_id: UUID) -> Any:
        yield object()

    async def buscar(self, _session: Any, episode_id: UUID, config_hash: str) -> Any:
        self.pasos.append("lectura")
        propias = [
            f
            for f in self.filas
            if f.episode_id == episode_id and f.classifier_config_hash == config_hash
        ]
        return propias[-1] if propias else None

    async def juez(self, result: Any, *_a: Any, **_k: Any) -> None:
        self.pasos.append("juez")
        self.llamadas_al_juez += 1
        # El juez tarda: es la ventana en la que entraba la segunda clasificación.
        await asyncio.sleep(self.juez_demora)

    async def guardar(self, *, episode_id: UUID, comision_id: UUID, result: Any, **k: Any) -> Any:
        self.pasos.append("guardado")
        fila = Classification(
            id=len(self.filas) + 1,
            tenant_id=k["tenant_id"],
            episode_id=episode_id,
            comision_id=comision_id,
            classifier_config_hash=k["classifier_config_hash"],
            appropriation=result.appropriation,
            appropriation_reason=result.reason,
            ct_summary=0.5,
            ccd_mean=0.5,
            ccd_orphan_ratio=0.3,
            cii_stability=0.4,
            cii_evolution=0.4,
            features=dict(result.features or {}),
            is_current=True,
        )
        self.filas.append(fila)
        return fila


@pytest.fixture
def base() -> Any:
    b = _Base()
    with (
        patch(f"{RUTA}.tenant_session", b.tenant_session),
        patch(f"{RUTA}._find_current_classification", b.buscar),
        patch(f"{RUTA}._aplicar_juez_eje_fino", b.juez),
        patch(f"{RUTA}.persist_classification", b.guardar),
    ):
        yield b


# ── Una sola llamada al juez ─────────────────────────────────────────────────


async def test_dos_clasificaciones_simultaneas_llaman_al_juez_una_sola_vez(base: _Base) -> None:
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        a, b = await asyncio.gather(
            classify_ep.clasificar_episodio(ep, _usuario()),
            classify_ep.clasificar_episodio(ep, _usuario()),
        )

    assert base.llamadas_al_juez == 1
    assert len(base.filas) == 1
    # Una insertó; la otra recibió esa misma fila por el camino idempotente.
    assert sorted([a.nueva, b.nueva]) == [False, True]
    assert a.clasificacion is b.clasificacion is base.filas[0]
    assert not a.en_curso and not b.en_curso


async def test_control_sin_lock_el_juez_se_llamaria_dos_veces(base: _Base, monkeypatch) -> None:
    """Lo que pasaba antes: sin serializar, las dos pasan el chequeo y juzgan."""

    @contextlib.asynccontextmanager
    async def _sin_lock(*_a: Any, **_k: Any) -> Any:
        yield True

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _sin_lock)
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        await asyncio.gather(
            classify_ep.clasificar_episodio(ep, _usuario()),
            classify_ep.clasificar_episodio(ep, _usuario()),
        )
    assert base.llamadas_al_juez == 2


async def test_episodios_distintos_no_se_esperan(base: _Base) -> None:
    ep1, ep2, com = uuid4(), uuid4(), uuid4()
    ctr = AsyncMock(side_effect=lambda episode_id, _u: _episodio(episode_id, com))
    with patch(f"{RUTA}._fetch_episode_from_ctr", ctr):
        await asyncio.gather(
            classify_ep.clasificar_episodio(ep1, _usuario()),
            classify_ep.clasificar_episodio(ep2, _usuario()),
        )
    assert base.llamadas_al_juez == 2
    # Los dos jueces corrieron a la vez: ninguno esperó a que el otro guardara.
    assert base.pasos.index("guardado") > max(i for i, p in enumerate(base.pasos) if p == "juez")


# ── Orden de las llamadas ────────────────────────────────────────────────────


async def test_orden_lock_relectura_juez_guardado_y_recien_ahi_se_suelta(
    base: _Base, monkeypatch
) -> None:
    @contextlib.asynccontextmanager
    async def _lock(tenant_id: UUID, episode_id: UUID, *_a: Any, **_k: Any) -> Any:
        base.pasos.append("lock")
        try:
            yield True
        finally:
            base.pasos.append("suelta")

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _lock)
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        res = await classify_ep.clasificar_episodio(ep, _usuario())

    assert res.nueva is True
    # La primera lectura es el pre-check, sin lock (los re-POST idempotentes no
    # lo usan). Con el lock tomado se relee ANTES de llamar al juez, y el lock
    # se suelta DESPUÉS de guardar: el siguiente tiene que ver la fila.
    assert base.pasos == ["lectura", "lock", "lectura", "juez", "guardado", "suelta"]


async def test_un_re_post_idempotente_no_toma_el_lock(base: _Base, monkeypatch) -> None:
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        await classify_ep.clasificar_episodio(ep, _usuario())

        def _no_debe_llamarse(*_a: Any, **_k: Any) -> Any:
            raise AssertionError("un re-POST con la misma traza no toma el lock")

        monkeypatch.setattr(lock_episodio, "lock_de_episodio", _no_debe_llamarse)
        res = await classify_ep.clasificar_episodio(ep, _usuario())

    assert res.nueva is False and res.clasificacion is base.filas[0]
    assert base.llamadas_al_juez == 1


async def test_traza_incompleta_no_toma_el_lock(base: _Base, monkeypatch) -> None:
    ep, com = uuid4(), uuid4()
    episodio = _episodio(ep, com)
    episodio["events"] = episodio["events"][:1]  # sin `episodio_cerrado`

    def _no_debe_llamarse(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("sin cierre no hay nada que clasificar")

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _no_debe_llamarse)
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=episodio)):
        res = await classify_ep.clasificar_episodio(ep, _usuario())
    assert res.clasificacion is None and res.en_curso is False


async def test_traza_que_crecio_mientras_esperaba_si_recalcula(base: _Base) -> None:
    """Quien esperó y trae MÁS eventos que la fila que encontró recalcula (HU-050)."""
    ep, com = uuid4(), uuid4()
    corta = _episodio(ep, com)
    larga = _episodio(ep, com)
    larga["events"] = [
        larga["events"][0],
        {"seq": 1, "event_type": "edicion_codigo", "ts": "2026-09-01T10:01:00Z", "payload": {}},
        {**larga["events"][1], "seq": 2},
    ]
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(side_effect=[corta, larga])):
        a, b = await asyncio.gather(
            classify_ep.clasificar_episodio(ep, _usuario()),
            classify_ep.clasificar_episodio(ep, _usuario()),
        )
    assert a.nueva and b.nueva
    assert base.llamadas_al_juez == 2
    assert [f.features["eventos_vistos"] for f in base.filas] == [2, 3]


# ── Sin lock no se clasifica ─────────────────────────────────────────────────


async def test_sin_lock_dentro_del_plazo_no_clasifica(base: _Base, monkeypatch) -> None:
    @contextlib.asynccontextmanager
    async def _ocupado(*_a: Any, **_k: Any) -> Any:
        yield False

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _ocupado)
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        res = await classify_ep.clasificar_episodio(ep, _usuario())

    assert res.clasificacion is None and res.en_curso is True and res.nueva is False
    assert base.llamadas_al_juez == 0
    assert base.filas == []
    assert "guardado" not in base.pasos


async def test_post_responde_202_y_anota_el_pendiente_si_otra_esta_en_curso(
    base: _Base, monkeypatch
) -> None:
    @contextlib.asynccontextmanager
    async def _ocupado(*_a: Any, **_k: Any) -> Any:
        yield False

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _ocupado)
    anotar = AsyncMock()
    ep, com = uuid4(), uuid4()
    headers = {
        "X-User-Id": str(uuid4()),
        "X-Tenant-Id": str(TENANT),
        "X-User-Email": "docente@utn.test",
        "X-User-Roles": "docente",
    }
    with (
        patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))),
        patch(f"{RUTA}.anotar_pendiente", anotar),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            r = await c.post(f"/api/v1/classify_episode/{ep}", headers=headers)

    assert r.status_code == 202, r.text
    assert r.json() == {"detail": classify_ep.CLASIFICACION_EN_CURSO}
    assert base.llamadas_al_juez == 0 and base.filas == []
    # Queda para el barrido, igual que con la traza incompleta.
    anotar.assert_awaited_once()
    assert anotar.await_args.args[2] == ep


async def test_el_lock_espera_como_mucho_el_plazo_configurado(base: _Base, monkeypatch) -> None:
    """Con el lock en memoria de las pruebas: el juez de la primera tarda más
    que el plazo, así que la segunda se va sin clasificar."""
    from classifier_service.config import settings

    monkeypatch.setattr(settings, "clasificacion_lock_espera_segundos", 0.01)
    base.juez_demora = 0.2
    ep, com = uuid4(), uuid4()
    with patch(f"{RUTA}._fetch_episode_from_ctr", AsyncMock(return_value=_episodio(ep, com))):
        a, b = await asyncio.gather(
            classify_ep.clasificar_episodio(ep, _usuario()),
            classify_ep.clasificar_episodio(ep, _usuario()),
        )
    assert base.llamadas_al_juez == 1
    assert sorted([a.en_curso, b.en_curso]) == [False, True]


# ── La clave ─────────────────────────────────────────────────────────────────

CLAVE_FIJA = 3136689227732346810


def test_clave_de_lock_es_estable_y_entra_en_un_bigint() -> None:
    tenant = UUID("00000000-0000-0000-0000-000000000001")
    episodio = UUID("11111111-2222-3333-4444-555555555555")
    clave = clave_de_lock(tenant, episodio)
    # Literal fijo: la clave tiene que ser la misma en todos los procesos y
    # réplicas, y entre versiones del servicio que convivan en un despliegue.
    assert clave == CLAVE_FIJA
    assert -(2**63) <= clave < 2**63
    assert clave_de_lock(tenant, episodio) == clave
    assert clave_de_lock(tenant, uuid4()) != clave
    assert clave_de_lock(uuid4(), episodio) != clave


# ── La conexión que retiene el lock (con un engine falso) ────────────────────


class _Conn:
    def __init__(self, motor: _Motor) -> None:
        self.motor = motor
        self.sql: list[str] = []
        self.commits = 0
        self.cerrada = False
        self.invalidada = False
        self.falla_al_soltar = False

    async def execute(self, stmt: Any, params: dict | None = None) -> Any:
        texto = str(stmt)
        self.sql.append(texto)
        clave = (params or {})["k"]
        if "pg_try_advisory_lock" in texto:
            libre = clave not in self.motor.tomadas
            if libre:
                self.motor.tomadas[clave] = self

            return SimpleNamespace(scalar=lambda: libre)
        if self.falla_al_soltar:
            raise OperationalError("unlock", {}, Exception("conexion caida"))
        self.motor.tomadas.pop(clave, None)
        return None

    async def commit(self) -> None:
        self.commits += 1

    async def close(self) -> None:
        self.cerrada = True

    async def invalidate(self) -> None:
        self.invalidada = True
        # Cerrar la conexión de verdad libera sus locks de sesión.
        for k in [k for k, c in self.motor.tomadas.items() if c is self]:
            del self.motor.tomadas[k]


class _Motor:
    def __init__(self) -> None:
        self.tomadas: dict[int, _Conn] = {}
        self.conexiones: list[_Conn] = []
        self.error_al_conectar: Exception | None = None

    async def connect(self) -> _Conn:
        if self.error_al_conectar is not None:
            raise self.error_al_conectar
        c = _Conn(self)
        self.conexiones.append(c)
        return c


@pytest.fixture
def motor(monkeypatch) -> _Motor:
    m = _Motor()
    monkeypatch.setattr(db_module, "get_lock_engine", lambda: m)
    monkeypatch.setattr(lock_episodio, "INTERVALO_REINTENTO_SEGUNDOS", 0.01)
    return m


async def test_lock_real_toma_suelta_y_devuelve_la_conexion(motor: _Motor) -> None:
    ep = uuid4()
    async with lock_real(TENANT, ep, 0) as tomado:
        assert tomado is True
        (conn,) = motor.conexiones
        assert clave_de_lock(TENANT, ep) in motor.tomadas
        # Tomado y confirmado: la conexión no queda dentro de una transacción.
        assert conn.commits == 1 and not conn.cerrada
        assert "pg_try_advisory_lock" in conn.sql[0]
    assert motor.tomadas == {}
    assert "pg_advisory_unlock" in conn.sql[-1]
    assert conn.cerrada and not conn.invalidada


async def test_lock_real_se_suelta_aunque_el_bloque_falle(motor: _Motor) -> None:
    with pytest.raises(RuntimeError):
        async with lock_real(TENANT, uuid4(), 0):
            raise RuntimeError("el juez explotó")
    assert motor.tomadas == {}


async def test_lock_real_ocupado_entrega_false_y_no_retiene_conexion(motor: _Motor) -> None:
    ep = uuid4()
    async with lock_real(TENANT, ep, 0) as primero:
        assert primero is True
        async with lock_real(TENANT, ep, 0.05) as segundo:
            assert segundo is False
        # Probó varias veces dentro del plazo y cerró cada conexión que usó.
        intentos = motor.conexiones[1:]
        assert len(intentos) >= 2
        assert all(c.cerrada for c in intentos)
        # El que no lo consiguió no le soltó el lock al que lo tiene.
        assert clave_de_lock(TENANT, ep) in motor.tomadas


async def test_lock_real_el_que_espera_entra_cuando_el_otro_termina(motor: _Motor) -> None:
    ep = uuid4()
    orden: list[str] = []

    async def _primero() -> None:
        async with lock_real(TENANT, ep, 0) as ok:
            assert ok
            orden.append("entra 1")
            await asyncio.sleep(0.05)
            orden.append("sale 1")

    async def _segundo() -> None:
        await asyncio.sleep(0.01)
        async with lock_real(TENANT, ep, 2) as ok:
            assert ok
            orden.append("entra 2")

    await asyncio.gather(_primero(), _segundo())
    assert orden == ["entra 1", "sale 1", "entra 2"]


@pytest.mark.parametrize(
    "error",
    [
        PoolTimeoutError("pool de locks lleno"),
        OperationalError("connect", {}, Exception("base caida")),
        OSError("sin red"),
    ],
)
async def test_lock_real_sin_conexion_entrega_false(motor: _Motor, error: Exception) -> None:
    """Pool de locks lleno o base caída: no hay lock, y sin lock no se clasifica."""
    motor.error_al_conectar = error
    async with lock_real(TENANT, uuid4(), 0.03) as tomado:
        assert tomado is False


async def test_lock_real_si_no_puede_soltar_descarta_la_conexion(motor: _Motor) -> None:
    """Una conexión que vuelve al pool con el lock tomado lo retendría para siempre."""
    ep = uuid4()
    async with lock_real(TENANT, ep, 0) as tomado:
        assert tomado
        (conn,) = motor.conexiones
        conn.falla_al_soltar = True
    assert conn.invalidada and conn.cerrada
    assert motor.tomadas == {}


def test_el_pool_de_locks_es_aparte_y_acotado(monkeypatch) -> None:
    """No sale del pool de trabajo y no crece más allá de lo configurado."""
    from classifier_service.config import settings

    monkeypatch.setattr(settings, "clasificacion_lock_conexiones", 3)
    monkeypatch.setattr(db_module, "_lock_engine", None)
    motor_locks = db_module.get_lock_engine()
    try:
        assert motor_locks is not db_module._engine
        assert motor_locks.pool.size() == 3
        assert motor_locks.pool._max_overflow == 0  # type: ignore[attr-defined]
    finally:
        monkeypatch.setattr(db_module, "_lock_engine", None)
