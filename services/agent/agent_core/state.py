from __future__ import annotations

import json
import os
import random
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from time import time

from .execution_trace import merge_trace_groups, sanitize_execution_trace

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


STATE_SCHEMA_VERSION = "agent_schema_v2"
STATE_NAMESPACE = "agent_schema_v2"
STATE_TTL_SECONDS = int(os.getenv("AGENT_STATE_TTL_SECONDS", "86400"))
SESSION_ONLY_SLOT_KEYS = {
    "_knowledge_boundary_profile",
    "active_process",
    "quote_stage",
    "pending_confirmation",
    "state_schema_version",
    "state_revision",
    "quote_entry_confirmed",
    "sensitive_fields_confirmed",
    "quote_submit_confirmed",
    "quote_request_digest",
    "quote_submission_id",
    "quote_submitted_digest",
    "quote_retry_count",
    "quote_precheck_status",
    "quote_precheck_reason",
    "quote_status",
    "quote_id",
    "quote_no",
    "quote_total_premium",
    "quote_expired_time",
    "risk_summary",
    "tax_summary",
    "ext_sale_status",
    "underwriting_status",
    "order_link_status",
    "order_link",
    "order_link_token",
    "order_link_final_digest",
    "pending_order_link_digest",
    "order_link_retry_count",
    "carrier_response",
    "verified_evidence",
    "retrieval",
    "last_failure_reason",
    "manual_fallback_reason",
    "failed_fields",
    "next_action",
    "ocr_confirm_pending",
    "ocr_fields_confirmed",
    "confirmed_intent",
    "rule_decision",
    "need_profile",
    "canonical_plan",
    "plan_version",
    "current_quote_version",
    "plan_history",
    "quote_history",
    "pending_plan_patch",
    "current_quote_snapshot",
    "coverage_plan",
    "recommended_plan_code",
}
PROFILE_ALLOWLIST = frozenset({"energy_type", "vehicle_usage", "vehicle_type", "city", "areaCode", "carrier_preference"})


@dataclass
class SessionState:
    session_id: str
    user_id: str = ""
    node: str = ConversationNode.UNBOUND_VEHICLE.value
    slots: dict[str, str] = field(default_factory=dict)
    last_intent: str = ""
    missing_fields: list[str] = field(default_factory=list)
    pending_action: str = ""
    active_process: str = ""
    quote_stage: str = ""
    pending_confirmation: dict[str, str] = field(default_factory=dict)
    state_schema_version: str = STATE_SCHEMA_VERSION
    state_revision: int = 0
    trace: list[dict[str, str]] = field(default_factory=list)
    execution_trace: list[dict[str, object]] = field(default_factory=list)

    def remember(self, values: dict[str, str]) -> None:
        for key, value in values.items():
            if value:
                self.slots[key] = value

    def bump_revision(self) -> None:
        self.state_revision += 1


def profile_safe_slots(values: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in values.items()
        if value
        and key in PROFILE_ALLOWLIST
        and key not in SESSION_ONLY_SLOT_KEYS
        and not key.startswith("quote_")
        and not key.startswith("_")
    }


@dataclass
class UserProfile:
    user_id: str
    slots: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time)
    updated_at: float = field(default_factory=time)

    def remember(self, values: dict[str, str]) -> None:
        changed = False
        for key, value in profile_safe_slots(values).items():
            if value:
                self.slots[key] = value
                changed = True
        if changed:
            self.updated_at = time()


class StateStore:
    def __init__(self) -> None:
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.file_path = Path(os.getenv("STATE_STORE_PATH", ".agent-state/v2/sessions.json"))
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

    def load(self, session_id: str, user_id: str = "") -> SessionState:
        storage_id = self._storage_id(session_id, user_id)
        if self._client is None:
            self._load_file()
            state = self._memory.get(storage_id)
            return state or SessionState(session_id=session_id, user_id=user_id)

        raw = self._client.get(self._key(session_id, user_id))
        if not raw:
            return SessionState(session_id=session_id, user_id=user_id)
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise StateSchemaMismatch("state_schema_mismatch") from exc
        if data.get("state_schema_version") != STATE_SCHEMA_VERSION:
            raise StateSchemaMismatch("state_schema_mismatch")
        return _session_from_payload(data, session_id=session_id)

    def save(self, state: SessionState, *, expected_revision: int | None = None) -> None:
        state.state_schema_version = STATE_SCHEMA_VERSION
        current = self.load(state.session_id, state.user_id)
        expected = state.state_revision if expected_revision is None else expected_revision
        if current.state_revision != expected:
            raise StateConflict("state_revision_conflict")
        if state.state_revision != expected:
            raise StateConflict("state_revision_conflict")
        state.bump_revision()
        payload = json.dumps(asdict(state), ensure_ascii=False)
        storage_id = self._storage_id(state.session_id, state.user_id)
        if self._client is None:
            self._memory[storage_id] = state
            self._save_file()
            return
        key = self._key(state.session_id, state.user_id)
        with self._client.pipeline() as pipe:
            pipe.watch(key)
            current_raw = pipe.get(key)
            try:
                current_data = json.loads(current_raw) if current_raw else {}
            except (TypeError, ValueError) as exc:
                pipe.unwatch()
                raise StateSchemaMismatch("state_schema_mismatch") from exc
            if current_data and current_data.get("state_schema_version") != STATE_SCHEMA_VERSION:
                pipe.unwatch()
                raise StateSchemaMismatch("state_schema_mismatch")
            if current_data and current_data.get("state_revision", 0) != expected:
                pipe.unwatch()
                raise StateConflict("state_revision_conflict")
            pipe.multi()
            pipe.setex(key, STATE_TTL_SECONDS, payload)
            pipe.execute()

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "file"

    @staticmethod
    def _key(session_id: str, user_id: str = "") -> str:
        if user_id:
            return f"auto-insurance-agent:{STATE_NAMESPACE}:user:{user_id}:session:{session_id}"
        return f"auto-insurance-agent:{STATE_NAMESPACE}:session:{session_id}"

    @staticmethod
    def _storage_id(session_id: str, user_id: str = "") -> str:
        return f"{user_id}:{session_id}" if user_id else session_id

    def _load_file(self) -> None:
        if not self.file_path.exists():
            return
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
        except (TypeError, ValueError) as exc:
            raise StateSchemaMismatch("state_schema_mismatch") from exc
        if not isinstance(data, dict):
            raise StateSchemaMismatch("state_schema_mismatch")
        self._memory = {
            session_id: _session_from_payload(payload, session_id=session_id)
            for session_id, payload in data.items()
        }

    def _save_file(self) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            session_id: asdict(state)
            for session_id, state in self._memory.items()
        }
        self.file_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _session_from_payload(payload: dict, *, session_id: str) -> SessionState:
    if not isinstance(payload, dict):
        raise StateSchemaMismatch("state_schema_mismatch")
    known = set(SessionState.__dataclass_fields__)
    if set(payload) - known:
        raise StateSchemaMismatch("state_schema_mismatch")
    data = {key: value for key, value in payload.items() if key in known}
    data.setdefault("session_id", session_id)
    if data.get("state_schema_version") != STATE_SCHEMA_VERSION:
        raise StateSchemaMismatch("state_schema_mismatch")
    data.setdefault("state_revision", 0)
    # Legacy business trace is independent of the execution trace. Malformed
    # execution payloads must never poison session loading.
    data["trace"] = data.get("trace") if isinstance(data.get("trace"), list) else []
    data["execution_trace"] = sanitize_execution_trace(data.get("execution_trace"))
    try:
        state = SessionState(**data)
    except (TypeError, ValueError) as exc:
        raise StateSchemaMismatch("state_schema_mismatch") from exc
    state.state_schema_version = STATE_SCHEMA_VERSION
    return state


class StateSchemaMismatch(RuntimeError):
    """An old or future state is never projected into the v2 state."""


class StateConflict(RuntimeError):
    """The session changed after it was read; callers must retry explicitly."""


def persist_execution_trace(state: SessionState, current_events: list[dict[str, object]]) -> None:
    """Retain bounded whole invocation groups, never arbitrary event tails."""
    state.execution_trace = merge_trace_groups(state.execution_trace, current_events)


class UserStore:
    def __init__(self) -> None:
        self.redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
        self.file_path = Path(os.getenv("USER_STORE_PATH", ".agent-state/v2/users.json"))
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
        self._client.setex(self._key(profile.user_id), STATE_TTL_SECONDS, payload)

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "file"

    @staticmethod
    def _key(user_id: str) -> str:
        return f"auto-insurance-agent:{STATE_NAMESPACE}:profile:{user_id}"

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
