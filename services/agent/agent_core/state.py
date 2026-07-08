from __future__ import annotations

import json
import os
import random
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from time import time

try:
    import redis
except ImportError:  # pragma: no cover - optional runtime dependency
    redis = None


class ConversationNode(StrEnum):
    UNBOUND_VEHICLE = "unbound_vehicle"
    INCOMPLETE_PROFILE = "incomplete_profile"
    PLAN_CHANGE = "plan_change"
    QUOTE_FAILED = "quote_failed"
    POLICY_QUERY = "policy_query"


@dataclass
class SessionState:
    session_id: str
    user_id: str = ""
    node: str = ConversationNode.UNBOUND_VEHICLE.value
    slots: dict[str, str] = field(default_factory=dict)
    last_intent: str = ""
    missing_fields: list[str] = field(default_factory=list)
    trace: list[dict[str, str]] = field(default_factory=list)

    def remember(self, values: dict[str, str]) -> None:
        for key, value in values.items():
            if value:
                self.slots[key] = value


@dataclass
class UserProfile:
    user_id: str
    slots: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time)
    updated_at: float = field(default_factory=time)

    def remember(self, values: dict[str, str]) -> None:
        changed = False
        for key, value in values.items():
            if value:
                self.slots[key] = value
                changed = True
        if changed:
            self.updated_at = time()


class StateStore:
    def __init__(self) -> None:
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.file_path = Path(os.getenv("STATE_STORE_PATH", ".agent-state/sessions.json"))
        self._memory: dict[str, SessionState] = {}
        self._client = None
        if redis is not None:
            try:
                self._client = redis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=0.2,
                )
                self._client.ping()
            except Exception:
                self._client = None

    def load(self, session_id: str) -> SessionState:
        if self._client is None:
            self._load_file()
            return self._memory.get(session_id, SessionState(session_id=session_id))

        raw = self._client.get(self._key(session_id))
        if not raw:
            return SessionState(session_id=session_id)
        data = json.loads(raw)
        return SessionState(**data)

    def save(self, state: SessionState) -> None:
        payload = json.dumps(asdict(state), ensure_ascii=False)
        if self._client is None:
            self._memory[state.session_id] = state
            self._save_file()
            return
        self._client.set(self._key(state.session_id), payload)

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "file"

    @staticmethod
    def _key(session_id: str) -> str:
        return f"auto-insurance-agent:session:{session_id}"

    def _load_file(self) -> None:
        if not self.file_path.exists():
            return
        data = json.loads(self.file_path.read_text(encoding="utf-8"))
        self._memory = {
            session_id: SessionState(**payload)
            for session_id, payload in data.items()
        }

    def _save_file(self) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            session_id: asdict(state)
            for session_id, state in self._memory.items()
        }
        self.file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


class UserStore:
    def __init__(self) -> None:
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.file_path = Path(os.getenv("USER_STORE_PATH", ".agent-state/users.json"))
        self._memory: dict[str, UserProfile] = {}
        self._random = random.SystemRandom()
        self._client = None
        if redis is not None:
            try:
                self._client = redis.from_url(
                    self.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=0.2,
                )
                self._client.ping()
            except Exception:
                self._client = None

    def create(self) -> UserProfile:
        for _ in range(100):
            user_id = f"{self._random.randint(0, 999999):06d}"
            if not self.exists(user_id):
                profile = UserProfile(user_id=user_id)
                self.save(profile)
                return profile
        raise RuntimeError("Unable to allocate a unique six-digit user id.")

    def exists(self, user_id: str) -> bool:
        if self._client is None:
            self._load_file()
            return user_id in self._memory
        return bool(self._client.exists(self._key(user_id)))

    def load(self, user_id: str) -> UserProfile:
        if self._client is None:
            self._load_file()
            return self._memory.get(user_id, UserProfile(user_id=user_id))

        raw = self._client.get(self._key(user_id))
        if not raw:
            return UserProfile(user_id=user_id)
        data = json.loads(raw)
        return UserProfile(**data)

    def save(self, profile: UserProfile) -> None:
        profile.updated_at = time()
        payload = json.dumps(asdict(profile), ensure_ascii=False)
        if self._client is None:
            self._memory[profile.user_id] = profile
            self._save_file()
            return
        self._client.set(self._key(profile.user_id), payload)

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "file"

    @staticmethod
    def _key(user_id: str) -> str:
        return f"auto-insurance-agent:user:{user_id}"

    def _load_file(self) -> None:
        if not self.file_path.exists():
            return
        data = json.loads(self.file_path.read_text(encoding="utf-8"))
        self._memory = {
            user_id: UserProfile(**payload)
            for user_id, payload in data.items()
        }

    def _save_file(self) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            user_id: asdict(profile)
            for user_id, profile in self._memory.items()
        }
        self.file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
