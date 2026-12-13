"""Local Wi-Fi WebSocket server for low-latency mobile (Expo Go) & web testing."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Dict, Optional, Set

logger = logging.getLogger(__name__)


class LocalWebSocketServer:
    """Broadcasts live telemetry, ECG chunks, and alerts over ws://<host>:<port>.

    Also accepts JSON control commands from clients:
      - {"command": "set_scenario", "scenario": "ANAPHYLAXIS"}
      - {"command": "update_config", "config": {...}}
      - {"command": "reset_fall"}
    """

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 8765,
        on_command: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self._on_command = on_command
        self._clients: Set[Any] = set()
        self._server = None

    async def start(self) -> bool:
        try:
            import websockets
        except ImportError:
            logger.warning("`websockets` package not installed — local WS server disabled.")
            return False

        async def handler(websocket: Any) -> None:
            self._clients.add(websocket)
            logger.info("WS client connected (%d active)", len(self._clients))
            try:
                async for raw_msg in websocket:
                    try:
                        msg = json.loads(raw_msg)
                        if self._on_command:
                            reply = self._on_command(msg)
                            await websocket.send(json.dumps({"type": "ack", "data": reply}))
                    except Exception as exc:
                        await websocket.send(json.dumps({"type": "error", "message": str(exc)}))
            except Exception:
                pass
            finally:
                self._clients.discard(websocket)
                logger.info("WS client disconnected (%d active)", len(self._clients))

        self._server = await websockets.serve(handler, self.host, self.port)
        logger.info("Local WebSocket server listening on ws://%s:%d", self.host, self.port)
        return True

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def broadcast(self, event_type: str, data: Dict[str, Any]) -> None:
        if not self._clients:
            return
        message = json.dumps({"type": event_type, "data": data}, separators=(",", ":"))
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)
