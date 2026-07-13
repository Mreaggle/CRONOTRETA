from __future__ import annotations

import json
import logging
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect


router = APIRouter(tags=["websocket"])
logger = logging.getLogger(__name__)


@router.websocket("/ws/sessions/{session_id}")
async def session_websocket(websocket: WebSocket, session_id: UUID) -> None:
    app = websocket.scope["app"]
    sid = str(session_id)
    if app.state.database.get_session(sid) is None:
        await websocket.close(code=4404, reason="Sessão não encontrada")
        return
    await app.state.events.connect(sid, websocket)
    logger.info("WebSocket conectado session=%s", sid)
    try:
        await websocket.send_json(app.state.engine.event_snapshot(sid))
        while True:
            raw = await websocket.receive_text()
            if len(raw.encode("utf-8")) > app.state.settings.max_request_bytes:
                await websocket.close(code=1009, reason="Payload excede o limite local")
                return
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.close(code=1003, reason="Evento JSON inválido")
                return
            if not isinstance(event, dict):
                await websocket.close(code=1003, reason="Evento deve ser um objeto")
                return
            await app.state.engine.handle_client_event(sid, event)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning("WebSocket encerrado session=%s error=%s", sid, exc)
    finally:
        await app.state.events.disconnect(sid, websocket)
        logger.info("WebSocket desconectado session=%s", sid)
