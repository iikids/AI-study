from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class SubmissionWSManager:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, submission_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._connections[submission_id].add(ws)

    def disconnect(self, submission_id: str, ws: WebSocket) -> None:
        conns = self._connections.get(submission_id)
        if conns:
            conns.discard(ws)
            if not conns:
                self._connections.pop(submission_id, None)

    async def broadcast(self, submission_id: str, message: dict[str, Any]) -> None:
        conns = list(self._connections.get(submission_id, ()))
        dead: list[WebSocket] = []
        for ws in conns:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(submission_id, ws)


ws_manager = SubmissionWSManager()
