"""Una falla dentro del SSE se loguea (llega a Sentry) y no expone su texto."""

from __future__ import annotations

import logging
from uuid import uuid4

from tutor_service.routes import episodes


class _Sesiones:
    async def get(self, *_args):
        return object()


class _TutorQueFalla:
    sessions = _Sesiones()

    async def sesion_del_emisor(self, *_args):
        return None

    async def interact(self, *_args, **_kwargs):
        raise RuntimeError("detalle interno con datos")
        yield  # hace de esto un generador async


async def test_error_del_stream_se_loguea_y_no_se_filtra(monkeypatch, caplog) -> None:
    async def sin_limite(*_args):
        return None

    monkeypatch.setattr(episodes, "_enforce_message_rate_limit", sin_limite)
    monkeypatch.setattr(episodes, "_get_tutor", _TutorQueFalla)

    class _User:
        id = uuid4()

    with caplog.at_level(logging.ERROR, logger=episodes.__name__):
        respuesta = await episodes.send_message(
            uuid4(), episodes.MessageRequest(content="hola"), None, _User()
        )
        cuerpo = "".join([parte async for parte in respuesta.body_iterator])

    assert '"type": "error"' in cuerpo
    assert "detalle interno" not in cuerpo
    assert "tutor_interact_fallo" in caplog.text
