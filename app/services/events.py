from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from fastapi import WebSocket


class SessionEventBroker:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, session_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[session_id].add(websocket)

    async def disconnect(self, session_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            clients = self._connections.get(session_id)
            if clients:
                clients.discard(websocket)
                if not clients:
                    self._connections.pop(session_id, None)

    async def emit(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        event = {
            "type": event_type,
            "session_id": session_id,
            "timestamp": datetime.now(UTC).isoformat(),
            "payload": payload,
        }
        async with self._lock:
            clients = tuple(self._connections.get(session_id, ()))
        async def send(client: WebSocket) -> WebSocket | None:
            try:
                await asyncio.wait_for(client.send_json(event), timeout=1.5)
                return None
            except Exception:
                return client

        dead = [client for client in await asyncio.gather(*(send(item) for item in clients)) if client]
        for client in dead:
            await self.disconnect(session_id, client)

    async def close(self) -> None:
        async with self._lock:
            clients = [client for group in self._connections.values() for client in group]
            self._connections.clear()
        for client in clients:
            try:
                await client.close(code=1001)
            except Exception:
                pass
