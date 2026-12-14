import asyncio
import logging
from collections import defaultdict

from fastapi import WebSocket
from fastapi.encoders import jsonable_encoder

logger = logging.getLogger(__name__)


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[WebSocket, set[str]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[websocket] = set()

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.pop(websocket, None)

    async def set_subscriptions(self, websocket: WebSocket, market_ids: list[str], subscribe: bool) -> None:
        async with self._lock:
            if websocket not in self._connections:
                return
            if subscribe:
                self._connections[websocket].update(market_ids)
            else:
                self._connections[websocket].difference_update(market_ids)

    async def broadcast(self, message: dict, market_id: str | None = None) -> None:
        async with self._lock:
            recipients = [(socket, subscriptions) for socket, subscriptions in self._connections.items() if market_id is None or not subscriptions or market_id in subscriptions]
        failed: list[WebSocket] = []
        for socket, _ in recipients:
            try:
                await socket.send_json(jsonable_encoder(message))
            except Exception:
                failed.append(socket)
        for socket in failed:
            await self.disconnect(socket)
        if failed:
            logger.info("websocket_clients_removed", extra={"count": len(failed)})

    @property
    def count(self) -> int:
        return len(self._connections)


manager = ConnectionManager()
