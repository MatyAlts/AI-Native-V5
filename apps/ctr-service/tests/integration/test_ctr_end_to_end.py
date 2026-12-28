"""Tests de integración end-to-end del ctr-service.

Requieren Docker. Levantan Postgres real, aplican las migraciones del
academic-service (para apply_tenant_rls) + ctr-service, ejercitan el
worker con Redis Streams real y verifican persistencia + RLS + cadena.

Skip automático si Docker no está disponible.
"""

from __future__ import annotations

import itertools
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text

from .conftest import requires_docker

pytestmark = [pytest.mark.integration, requires_docker]


# ── Tests ──────────────────────────────────────────────────────────────


async def test_rls_bloquea_lecturas_cross_tenant(pg_engine, session_factory) -> None:
    """Un tenant no puede leer episodios de otro tenant aunque haga SELECT directo."""
    from ctr_service.models import Episode

    tenant_a = uuid4()
    tenant_b = uuid4()

    # Insertar episodio del tenant A (setear current_tenant correcto)
    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant_a)},
        )
        ep_a = Episode(
            id=uuid4(),
            tenant_id=tenant_a,
            comision_id=uuid4(),
            student_pseudonym=uuid4(),
            problema_id=uuid4(),
            prompt_system_hash="a" * 64,
            prompt_system_version="v1",
            classifier_config_hash="b" * 64,
            curso_config_hash="c" * 64,
        )
        s.add(ep_a)
        await s.commit()

    # Leer como tenant B: NO debería ver el episodio de A
    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant_b)},
        )
        from sqlalchemy import select

        result = await s.execute(select(Episode).where(Episode.id == ep_a.id))
        found = result.scalar_one_or_none()
        assert found is None, "RLS no bloqueó lectura cross-tenant"

    # Confirmación: leer como tenant A SÍ lo ve
    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant_a)},
        )
        from sqlalchemy import select

        result = await s.execute(select(Episode).where(Episode.id == ep_a.id))
        found = result.scalar_one_or_none()
        assert found is not None


async def test_worker_persiste_evento_con_cadena_correcta(
    pg_engine, session_factory, redis_container
) -> None:
    """End-to-end: publish → worker consume → persiste con chain_hash correcto."""
    import redis.asyncio as redis
    from ctr_service.services.producer import EventProducer
    from ctr_service.workers.partition_worker import (
        PartitionConfig,
        PartitionWorker,
    )

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    producer = EventProducer(r, num_partitions=1)

    tenant = uuid4()
    episode_id = uuid4()
    event = {
        "event_uuid": str(uuid4()),
        "episode_id": str(episode_id),
        "tenant_id": str(tenant),
        "seq": 0,
        "event_type": "episodio_abierto",
        "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "payload": {
            "student_pseudonym": str(uuid4()),
            "problema_id": str(uuid4()),
            "comision_id": str(uuid4()),
            "curso_config_hash": "c" * 64,
        },
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1.0.0",
        "classifier_config_hash": "b" * 64,
    }

    # Publicar al stream
    await producer.publish(event)

    # Correr el worker brevemente
    worker = PartitionWorker(
        config=PartitionConfig(partition=0, block_ms=500),
        redis_client=r,
        session_factory=session_factory,
    )

    # Procesar un batch y salir
    await worker.ensure_consumer_group()
    await worker._process_batch()

    # Verificar persistencia
    from ctr_service.models import Episode, Event
    from sqlalchemy import select

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        ep = (await s.execute(select(Episode).where(Episode.id == episode_id))).scalar_one()
        assert ep.events_count == 1
        assert ep.last_chain_hash != "0" * 64  # ya avanzó

        events = (
            (
                await s.execute(
                    select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )
        assert len(events) == 1
        assert events[0].seq == 0
        assert events[0].chain_hash == ep.last_chain_hash

    await r.aclose()


async def test_evento_duplicado_es_idempotente(pg_engine, session_factory, redis_container) -> None:
    """Publicar el mismo event_uuid dos veces persiste una sola fila."""
    import redis.asyncio as redis
    from ctr_service.services.producer import EventProducer
    from ctr_service.workers.partition_worker import (
        PartitionConfig,
        PartitionWorker,
    )

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    producer = EventProducer(r, num_partitions=1)

    tenant = uuid4()
    episode_id = uuid4()
    event_uuid = str(uuid4())

    event = {
        "event_uuid": event_uuid,
        "episode_id": str(episode_id),
        "tenant_id": str(tenant),
        "seq": 0,
        "event_type": "episodio_abierto",
        "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "payload": {
            "student_pseudonym": str(uuid4()),
            "problema_id": str(uuid4()),
            "comision_id": str(uuid4()),
        },
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1.0.0",
        "classifier_config_hash": "b" * 64,
    }

    # Publicar el mismo evento dos veces
    await producer.publish(event)
    await producer.publish(event)

    worker = PartitionWorker(
        config=PartitionConfig(partition=0, block_ms=500),
        redis_client=r,
        session_factory=session_factory,
    )
    await worker.ensure_consumer_group()
    await worker._process_batch()
    await worker._process_batch()

    # Verificar: una sola fila persistida
    from ctr_service.models import Event
    from sqlalchemy import func, select

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        count = (
            await s.execute(
                select(func.count(Event.id)).where(Event.event_uuid == UUID(event_uuid))
            )
        ).scalar_one()
        assert count == 1

    await r.aclose()


async def test_abandono_pausa_y_actividad_posterior_reanuda(
    pg_engine, session_factory, redis_container
) -> None:
    """ADR-055 (fix 2026-06-10 #2): episodio_abandonado → estado=paused;
    cualquier evento posterior (el alumno retomó) → estado=open de nuevo.
    La cadena sigue intacta y sin tipos de evento nuevos."""
    import redis.asyncio as redis
    from ctr_service.services.producer import EventProducer
    from ctr_service.workers.partition_worker import (
        PartitionConfig,
        PartitionWorker,
    )

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    producer = EventProducer(r, num_partitions=1)

    tenant = uuid4()
    episode_id = uuid4()

    def _event(seq: int, event_type: str, payload: dict) -> dict:
        return {
            "event_uuid": str(uuid4()),
            "episode_id": str(episode_id),
            "tenant_id": str(tenant),
            "seq": seq,
            "event_type": event_type,
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "payload": payload,
            "prompt_system_hash": "a" * 64,
            "prompt_system_version": "v1.0.0",
            "classifier_config_hash": "b" * 64,
        }

    worker = PartitionWorker(
        config=PartitionConfig(partition=0, block_ms=500),
        redis_client=r,
        session_factory=session_factory,
    )
    await worker.ensure_consumer_group()

    from ctr_service.models import Episode
    from sqlalchemy import select

    async def _estado() -> str:
        async with session_factory() as s:
            await s.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(tenant)},
            )
            ep = (await s.execute(select(Episode).where(Episode.id == episode_id))).scalar_one()
            return ep.estado

    # seq=0: apertura → open
    await producer.publish(
        _event(
            0,
            "episodio_abierto",
            {
                "student_pseudonym": str(uuid4()),
                "problema_id": str(uuid4()),
                "comision_id": str(uuid4()),
                "curso_config_hash": "c" * 64,
            },
        )
    )
    await worker._process_batch()
    assert await _estado() == "open"

    # seq=1: abandono → paused
    await producer.publish(
        _event(
            1,
            "episodio_abandonado",
            {"reason": "beforeunload", "last_activity_seconds_ago": 0.0},
        )
    )
    await worker._process_batch()
    assert await _estado() == "paused"

    # seq=2: el alumno retomó y siguió trabajando → open de nuevo
    await producer.publish(
        _event(
            2,
            "edicion_codigo",
            {"snapshot": "print('volvi')", "origin": "typed"},
        )
    )
    await worker._process_batch()
    assert await _estado() == "open"

    # seq=3: cierre → closed (la pausa intermedia no altera el cierre normal)
    await producer.publish(
        _event(3, "episodio_cerrado", {"reason": "student_closed", "total_events": 4})
    )
    await worker._process_batch()
    assert await _estado() == "closed"

    # La cadena quedó íntegra: 4 eventos encadenados sin saltos de seq.
    from ctr_service.models import Event

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        events = (
            (
                await s.execute(
                    select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )
        assert [e.seq for e in events] == [0, 1, 2, 3]
        for prev, curr in itertools.pairwise(events):
            assert curr.prev_chain_hash == prev.chain_hash

    await r.aclose()


# ── Desincronizacion de seq (incidente 2026-08-24) ─────────────────────
#
# Produccion mostro este patron repetido durante horas sobre un mismo
# episodio, con el `recibido` creciendo y el `esperado` clavado:
#
#   ValueError: Seq inesperado: recibido=85 esperado=43 ...
#   ValueError: Seq inesperado: recibido=86 esperado=43 ...
#
# El sintoma para el alumno: pausa el ejercicio, vuelve, y el codigo que
# habia escrito no esta. Los tests que siguen caracterizan el
# comportamiento ACTUAL — documentan que hace hoy el sistema, no que
# deberia hacer. Sobre esa base se decide el arreglo.


def _aislado(r, session_factory, **cfg):
    """(producer, worker) sobre un stream propio, sin compartir nada.

    El consumer group se crea con `id="0"`, asi que un grupo nuevo sobre el
    stream compartido veria todos los mensajes historicos de los demas tests.
    Aislar el STREAM es lo unico que separa de verdad: cada test tiene su
    `ctr.p*`, su PEL y su DLQ. Sin esto un test que deja un pendiente a
    proposito se lo contagia al siguiente que reclame con umbral cero.
    """
    from ctr_service.services.producer import EventProducer
    from ctr_service.workers.partition_worker import PartitionConfig, PartitionWorker

    prefijo = f"ctr.test.{uuid4().hex[:8]}."
    producer = EventProducer(r, stream_prefix=prefijo, num_partitions=1)
    worker = PartitionWorker(
        config=PartitionConfig(
            partition=0,
            block_ms=500,
            stream_prefix=prefijo,
            dlq_stream=f"{prefijo}dead",
            **cfg,
        ),
        redis_client=r,
        session_factory=session_factory,
    )
    return producer, worker


def _seq_event(episode_id, tenant, seq: int, event_type: str, payload: dict) -> dict:
    """Evento CTR minimo valido para los tests de desincronizacion."""
    return {
        "event_uuid": str(uuid4()),
        "episode_id": str(episode_id),
        "tenant_id": str(tenant),
        "seq": seq,
        "event_type": event_type,
        "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "payload": payload,
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1.0.0",
        "classifier_config_hash": "b" * 64,
    }


def _apertura_payload() -> dict:
    return {
        "student_pseudonym": str(uuid4()),
        "problema_id": str(uuid4()),
        "comision_id": str(uuid4()),
        "curso_config_hash": "c" * 64,
    }


async def test_evento_adelantado_entra_en_el_mismo_ciclo_que_su_anterior(
    pg_engine, session_factory, redis_container
) -> None:
    """Dos eventos que llegan al stream en orden inverso se persisten los dos
    sin esperar al reclamo.

    Con `claim_min_idle_ms` en su valor de produccion (un minuto) el reclamo no
    puede ocurrir dentro del test: si los dos eventos quedan guardados es por
    el reintento rapido del adelantado.
    """
    import redis.asyncio as redis
    from ctr_service.models import Episode, Event

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory, claim_min_idle_ms=60_000)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    # Primero el seq 2 y despues el seq 1: el orden inverso al de emision.
    await producer.publish(
        _seq_event(
            episode_id, tenant, 2, "edicion_codigo", {"snapshot": "x = 2", "origin": "typed"}
        )
    )
    await producer.publish(
        _seq_event(
            episode_id, tenant, 1, "edicion_codigo", {"snapshot": "x = 1", "origin": "typed"}
        )
    )
    await worker._process_batch()

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        seqs = (
            (
                await s.execute(
                    select(Event.seq).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )
        ep = await s.get(Episode, episode_id)

    assert list(seqs) == [0, 1, 2]
    assert ep is not None
    assert ep.events_count == 3
    assert ep.seq_perdidos == 0
    assert ep.integrity_compromised is False
    assert worker._adelantados == {}
    await r.aclose()


async def test_seq_adelantado_se_reintenta_y_termina_en_dlq(
    pg_engine, session_factory, redis_container
) -> None:
    """Un evento que no puede persistirse se reintenta y termina en la DLQ,
    marcando el episodio como `integrity_compromised`.

    Antes del reclamo de pendientes esto no ocurria: `_process_batch` lee el
    stream con ">" (solo mensajes nuevos), asi que un mensaje que fallaba
    quedaba en la PEL sin que ninguna lectura posterior lo alcanzara.
    `_get_attempts` nunca superaba 1, MAX_ATTEMPTS era inalcanzable y el
    episodio afectado seguia figurando como sano.

    `claim_min_idle_ms=0` hace que el reclamo ocurra en el ciclo siguiente
    en vez de esperar el umbral de produccion.
    """
    import redis.asyncio as redis
    from ctr_service.models import Episode, Event
    from ctr_service.workers.partition_worker import (
        MAX_ATTEMPTS,
    )

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory, claim_min_idle_ms=0)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    # Contador del tutor adelantado respecto de la cadena: asi queda tras un
    # evento que no pudo persistirse.
    from ctr_service.workers.partition_worker import TUTOR_SEQ_KEY_PREFIX

    seq_key = f"{TUTOR_SEQ_KEY_PREFIX}{episode_id}"
    await r.set(seq_key, 5)

    # seq=5 con la cadena en 1: hueco, no puede persistirse.
    await producer.publish(
        _seq_event(
            episode_id, tenant, 5, "edicion_codigo", {"snapshot": "x = 1", "origin": "typed"}
        )
    )
    await worker._process_batch()

    # Cada ciclo reclama el pendiente y suma un intento. Al alcanzar
    # MAX_ATTEMPTS el mensaje se mueve a la DLQ y se ackea.
    for _ in range(MAX_ATTEMPTS + 1):
        await worker._process_batch()

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        events = (
            (await s.execute(select(Event).where(Event.episode_id == episode_id))).scalars().all()
        )
        ep = (await s.execute(select(Episode).where(Episode.id == episode_id))).scalar_one()

    # El evento sigue sin persistirse — la cadena no se falsea para aceptarlo.
    assert [e.seq for e in events] == [0]

    # Pero ahora deja rastro: DLQ + episodio marcado, y nada colgado en la PEL.
    assert await r.xlen(worker.cfg.dlq_stream) == 1, "el mensaje debe terminar en la DLQ"
    pending = await r.xpending(worker.stream_key, worker.cfg.consumer_group)
    assert int(pending.get("pending", 0)) == 0, "no debe quedar nada pendiente"
    assert ep.integrity_compromised is True
    assert ep.estado == "integrity_compromised"

    # ANV5-CTR-006: los seq 1..5 quedan sin ocupar y registrados. Antes el
    # worker reponia el contador a `events_count` (1) y un evento posterior
    # ocupaba el seq del perdido sin dejar rastro.
    from ctr_service.models import DeadLetter, proximo_seq

    assert ep.events_count == 1
    assert ep.seq_perdidos == 5
    assert proximo_seq(ep) == 6
    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        dl = (
            await s.execute(select(DeadLetter).where(DeadLetter.episode_id == episode_id))
        ).scalar_one()
    assert (dl.seq, dl.hueco_desde, dl.hueco_hasta) == (5, 1, 5)

    # El contador del tutor queda en el proximo seq de la cadena. El test lo
    # habia dejado en 5 (por debajo de 6), asi que el worker lo sube; nunca
    # lo baja. Sin esto el episodio queda mudo: todo evento nuevo nace con un
    # seq que ya no puede entrar.
    assert int(await r.get(seq_key)) == 6

    # Idempotente: el mismo episodio puede mandar decenas de eventos a la DLQ
    # y cada alineacion deja el mismo valor.
    for _ in range(3):
        await worker._reponer_contador_seq(episode_id, tenant)
    assert int(await r.get(seq_key)) == 6

    await r.aclose()


async def test_episodio_marcado_vuelve_a_open_con_el_evento_siguiente(
    pg_engine, session_factory, redis_container
) -> None:
    """`integrity_compromised` no es terminal: el primer evento que entra
    despues repone `estado=open`, y la bandera del episodio queda puesta.

    Importa mas de lo que parece. Hay consultas que filtran por
    `estado IN ('closed','paused')`, asi que un episodio pegado en
    `integrity_compromised` desaparece de la vista del docente y del progreso
    del alumno — no aparece marcado con un error: no aparece. Que llegue un
    evento posterior significa que el contador volvio a alinearse y el
    episodio esta operativo.

    Lo que NO se limpia es `integrity_compromised`: ahi queda registrado que
    la cadena tuvo un hueco, que es justamente la evidencia a preservar.
    """
    import redis.asyncio as redis
    from ctr_service.models import Episode

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory, claim_min_idle_ms=0)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    # Un evento que no entra: se agota en reintentos y marca el episodio.
    await producer.publish(
        _seq_event(episode_id, tenant, 6, "edicion_codigo", {"snapshot": "x", "origin": "typed"})
    )
    for _ in range(5):
        await worker._process_batch()

    async def _episodio() -> tuple[str, bool]:
        async with session_factory() as sess:
            await sess.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(tenant)},
            )
            ep = (await sess.execute(select(Episode).where(Episode.id == episode_id))).scalar_one()
            return ep.estado, ep.integrity_compromised

    estado, marcado = await _episodio()
    assert estado == "integrity_compromised"
    assert marcado is True

    # El alumno sigue trabajando: los seq 1..6 quedaron sin ocupar
    # (ANV5-CTR-006), asi que el evento siguiente entra con el seq 7.
    await producer.publish(
        _seq_event(episode_id, tenant, 7, "edicion_codigo", {"snapshot": "y", "origin": "typed"})
    )
    await worker._process_batch()

    estado, marcado = await _episodio()
    assert estado == "open", "el episodio vuelve a ser visible para el docente"
    assert marcado is True, "pero el hueco en la cadena queda registrado"

    # La cadena de lo persistido sigue encadenando: el evento posterior al
    # hueco declara como anterior el chain_hash del ultimo persistido.
    from ctr_service.models import Event

    async with session_factory() as sess:
        await sess.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        events = (
            (
                await sess.execute(
                    select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )
    assert [e.seq for e in events] == [0, 7]
    assert events[1].prev_chain_hash == events[0].chain_hash

    await r.aclose()


async def test_dlq_tardio_no_descierra_un_episodio_cerrado(
    pg_engine, session_factory, redis_container
) -> None:
    """Un mensaje viejo que llega a la DLQ despues del cierre marca la
    bandera pero NO pisa `estado="closed"`.

    Con el reclamo de pendientes activo esto dejo de ser hipotetico: los
    mensajes viejos ahora si se reprocesan, y tardan un par de ciclos en
    agotar intentos. Si el UPDATE pisara el estado, el episodio quedaria con
    `closed_at` seteado y otro estado, y la reflexion final —que exige
    `estado == "closed"`— dejaria de poder registrarse.
    """
    import redis.asyncio as redis
    from ctr_service.models import Episode

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory, claim_min_idle_ms=0)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()
    await producer.publish(
        _seq_event(episode_id, tenant, 1, "episodio_cerrado", {"reason": "student_closed"})
    )
    await worker._process_batch()

    async def _episodio() -> tuple[str, bool, object]:
        async with session_factory() as sess:
            await sess.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(tenant)},
            )
            ep = (await sess.execute(select(Episode).where(Episode.id == episode_id))).scalar_one()
            return ep.estado, ep.integrity_compromised, ep.closed_at

    estado, _, closed_at = await _episodio()
    assert estado == "closed"
    assert closed_at is not None

    # Mensaje rezagado que ya no puede entrar en la cadena.
    await producer.publish(
        _seq_event(episode_id, tenant, 9, "edicion_codigo", {"snapshot": "z", "origin": "typed"})
    )
    for _ in range(5):
        await worker._process_batch()

    estado, marcado, closed_at = await _episodio()
    assert estado == "closed", "un DLQ tardio no debe des-cerrar el episodio"
    assert closed_at is not None
    assert marcado is True, "pero la bandera del hueco si se pone"

    await r.aclose()


async def test_pendiente_reciente_no_se_reclama_antes_del_umbral(
    pg_engine, session_factory, redis_container
) -> None:
    """El reclamo respeta `claim_min_idle_ms`: un mensaje que acaba de fallar
    no se reprocesa en el ciclo inmediato.

    Sin ese umbral el worker giraria sobre el mismo mensaje fallido a la
    velocidad del loop, gastando intentos y CPU antes de que la condicion
    transitoria que lo hizo fallar tenga chance de resolverse.
    """
    import redis.asyncio as redis

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory, claim_min_idle_ms=60_000)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    _baseline = await r.xpending(worker.stream_key, worker.cfg.consumer_group)
    antes = int(_baseline.get("pending", 0)) if _baseline else 0

    await producer.publish(
        _seq_event(
            episode_id, tenant, 4, "edicion_codigo", {"snapshot": "y = 2", "origin": "typed"}
        )
    )
    await worker._process_batch()

    for _ in range(3):
        await worker._process_batch()

    # Sigue pendiente y todavia no fue a la DLQ: el umbral no se cumplio.
    # El stream es compartido por el modulo, asi que comparamos el delta.
    pending = await r.xpending(worker.stream_key, worker.cfg.consumer_group)
    assert int(pending.get("pending", 0)) == antes + 1
    assert await r.xlen(worker.cfg.dlq_stream) == 0

    await r.aclose()


async def test_el_worker_acepta_el_seq_correcto_despues_de_rechazar_uno_adelantado(
    pg_engine, session_factory, redis_container
) -> None:
    """CARACTERIZACION: el rechazo no envenena la cadena del lado del worker.

    Si despues del seq adelantado llega el seq que la cadena espera, se
    persiste normalmente. Esto acota donde vive el problema: NO en la
    validacion del worker (que se comporta bien), sino aguas arriba, en
    quien asigna los seq — el contador Redis del tutor-service, que sigue
    incrementando sin enterarse de que Postgres los rechazo.
    """
    import redis.asyncio as redis
    from ctr_service.models import Event

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    # seq=9: adelantado, se rechaza.
    await producer.publish(
        _seq_event(episode_id, tenant, 9, "edicion_codigo", {"snapshot": "a", "origin": "typed"})
    )
    await worker._process_batch()

    # seq=1: el que la cadena espera. Debe entrar sin problema.
    await producer.publish(
        _seq_event(episode_id, tenant, 1, "edicion_codigo", {"snapshot": "b", "origin": "typed"})
    )
    await worker._process_batch()

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        events = (
            (
                await s.execute(
                    select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )

    assert [e.seq for e in events] == [0, 1], "el worker acepta el seq correcto tras el rechazo"
    for prev, curr in itertools.pairwise(events):
        assert curr.prev_chain_hash == prev.chain_hash

    await r.aclose()


async def test_el_codigo_del_alumno_desaparece_cuando_la_cadena_se_desincroniza(
    pg_engine, session_factory, redis_container
) -> None:
    """CARACTERIZACION del daño observable — el caso reportado en el piloto.

    El alumno escribe, la cadena se desincroniza, sigue escribiendo. Cada
    `edicion_codigo` recibe 202 Accepted, asi que el front cree que se
    guardo. Al pausar y retomar, el estado se reconstruye desde los
    eventos persistidos: el ultimo snapshot que sobrevive es el previo a
    la desincronizacion. Todo lo escrito despues no existe.
    """
    import redis.asyncio as redis
    from ctr_service.models import Event

    redis_url = (
        f"redis://{redis_container.get_container_host_ip()}:"
        f"{redis_container.get_exposed_port(6379)}/0"
    )
    r = redis.from_url(redis_url, decode_responses=False)
    tenant, episode_id = uuid4(), uuid4()
    producer, worker = _aislado(r, session_factory)
    await worker.ensure_consumer_group()

    await producer.publish(
        _seq_event(episode_id, tenant, 0, "episodio_abierto", _apertura_payload())
    )
    await worker._process_batch()

    # Lo ultimo que el alumno alcanzo a guardar antes de la desincronizacion.
    await producer.publish(
        _seq_event(
            episode_id,
            tenant,
            1,
            "edicion_codigo",
            {"snapshot": "def resolver():\n    pass", "origin": "student_typed"},
        )
    )
    await worker._process_batch()

    # A partir de aca el contador quedo adelantado: todo lo que sigue se
    # rechaza aunque el front reciba 202.
    for seq in (7, 8, 9):
        await producer.publish(
            _seq_event(
                episode_id,
                tenant,
                seq,
                "edicion_codigo",
                {
                    "snapshot": f"def resolver():\n    return {seq}  # trabajo real del alumno",
                    "origin": "student_typed",
                },
            )
        )
        await worker._process_batch()

    async with session_factory() as s:
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(tenant)},
        )
        events = (
            (
                await s.execute(
                    select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
                )
            )
            .scalars()
            .all()
        )

    # Reconstruccion equivalente a la de tutor-service `_build_episode_state`:
    # ultimo payload.snapshot entre los eventos de codigo persistidos.
    last_snapshot = None
    for e in events:
        if e.event_type in ("edicion_codigo", "codigo_ejecutado"):
            last_snapshot = (e.payload or {}).get("snapshot")

    assert [e.seq for e in events] == [0, 1], "los tres eventos posteriores no se persistieron"
    assert last_snapshot == "def resolver():\n    pass"
    assert "trabajo real del alumno" not in (last_snapshot or ""), (
        "el trabajo posterior a la desincronizacion no llega al estado reconstruido"
    )

    await r.aclose()
