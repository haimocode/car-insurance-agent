from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field

try:
    import redis
except ImportError:  # pragma: no cover - optional runtime dependency
    redis = None


@dataclass
class SessionState:
    session_id: str
    slots: dict[str, str] = field(default_factory=dict)
    last_intent: str = ""
    trace: list[dict[str, str]] = field(default_factory=list)


class StateStore:
    def __init__(self) -> None:
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self._memory: dict[str, SessionState] = {}
        self._client = None
        if redis is not None:
            try:
                self._client = redis.from_url(self.redis_url, socket_connect_timeout=0.2)
                self._client.ping()
            except Exception:
                self._client = None

    def load(self, session_id: str) -> SessionState:
        if self._client is None:
            return self._memory.get(session_id, SessionState(session_id=session_id))

        raw = self._client.get(self._key(session_id))
        if not raw:
            return SessionState(session_id=session_id)
        data = json.loads(raw)
        return SessionState(**data)

    def save(self, state: SessionState) -> None:
        if self._client is None:
            self._memory[state.session_id] = state
            return
        self._client.set(self._key(state.session_id), json.dumps(asdict(state), ensure_ascii=False))

    @staticmethod
    def _key(session_id: str) -> str:
        return f"auto-insurance-agent:session:{session_id}"
