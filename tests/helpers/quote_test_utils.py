from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from services.agent.agent_core.state import SessionState, UserProfile
from services.agent.agent_core.quote_plan import canonical_request_digest, ensure_canonical_plan
from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall, ToolContext, ToolResult


class MemoryStateStore:
    backend = "memory"

    def __init__(self, state: SessionState | None = None) -> None:
        self.states: dict[str, SessionState] = {}
        if state:
            self.states[state.session_id] = state

    def load(self, session_id: str, user_id: str = "") -> SessionState:
        key = f"{user_id}:{session_id}" if user_id else session_id
        state = self.states.get(key)
        if state is None and user_id:
            legacy = self.states.get(session_id)
            if legacy is not None and legacy.user_id in {"", user_id}:
                state = legacy
        if state is None:
            state = SessionState(session_id=session_id, user_id=user_id)
        self.states[key] = state
        # Preserve the legacy no-user lookup used by older unit tests while keeping
        # other users isolated under their scoped key.
        self.states.setdefault(session_id, state)
        return state

    def save(self, state: SessionState) -> None:
        key = f"{state.user_id}:{state.session_id}" if state.user_id else state.session_id
        self.states[key] = state
        # The production graph works on a deep copy so failed turns cannot mutate
        # a live store alias. Keep the legacy unscoped test lookup pointed at the
        # newly saved snapshot as well.
        self.states[state.session_id] = state


class MemoryUserStore:
    backend = "memory"

    def __init__(self) -> None:
        self.users: dict[str, UserProfile] = {}

    def load(self, user_id: str) -> UserProfile:
        return self.users.setdefault(user_id, UserProfile(user_id=user_id))

    def save(self, profile: UserProfile) -> None:
        self.users[profile.user_id] = profile


class CountingTools(BusinessToolRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.calls: Counter[str] = Counter()

    def call(self, call: ToolCall, slots: dict[str, str], context: ToolContext | None = None) -> ToolResult:
        self.calls[call.name] += 1
        return super().call(call, slots, context)


class FakeRetriever:
    def __init__(self, rows: list[dict[str, Any]] | None = None, error: Exception | None = None) -> None:
        self.corpus_version = "test-corpus"
        self.manifest_version = "test-manifest"
        self.rows = rows if rows is not None else [{
            "id": "plan-template",
            "text": "车险方案建议应先满足交强险合规，再配置车损险、三者险等商业险。",
            "source_path": "knowledge-base/product-requirements/common/car-insurance-product-requirements.md",
            "metadata": {"category": "plan_advice", "status": "effective"},
        }]
        self.calls = 0
        self.error = error

    def retrieve(self, request: Any, **kwargs: Any) -> Any:
        from dataclasses import replace
        from services.agent.agent_core.contracts import RetrievalStatus
        from services.rag.hybrid import StubHybridRetriever
        self.calls += 1
        if self.error:
            raise self.error
        normalized = []
        for index, source in enumerate(self.rows, 1):
            row = dict(source)
            metadata = dict(row.get("metadata") or {})
            metadata.setdefault("scope", "common")
            metadata.setdefault("business_type", "quote")
            metadata.setdefault("knowledge_type", metadata.get("category", "plan"))
            metadata.setdefault("manifest_version", request.manifest_version or "test-manifest")
            metadata.setdefault("status", "effective")
            row["metadata"] = metadata
            row.setdefault("chunk_id", row.get("id") or f"test-chunk-{index}")
            row.setdefault("chunk_index", index)
            row.setdefault("source_path", f"kb/test-{index}.md")
            row.setdefault("score", row.get("rerank_score", 0.8))
            normalized.append(row)
        bound_request = replace(
            request,
            corpus_version=request.corpus_version or "test-corpus",
            manifest_version=request.manifest_version or "test-manifest",
        )
        return StubHybridRetriever(normalized).retrieve(bound_request, **kwargs)


class DisabledLLM:
    enabled = False

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        return None


class TestClaimEntailment:
    def verify(self, claims: Any, evidence: Any) -> bool:
        return True


def valid_quoted_state(session_id: str) -> SessionState:
    """Reusable, internally consistent successful quote arrange for JSON journey cases."""
    slots: dict[str, Any] = {
        "plate_no": "沪A12345", "vin": "LSVNV2182E1234567", "owner_name": "张三",
        "id_no": "110101199001011234", "areaCode": "440100", "vehicle_bound": "true",
        "quote_status": "success", "quote_id": "WBMK-DEMO-VALIDQUOTE", "quote_no": "WBMK-DEMO-VALIDQUOTE",
        "carrier": "WBMK1000000", "quote_total_premium": "1955",
        "quote_expired_time": (datetime.now() + timedelta(hours=2)).strftime("%Y%m%d%H%M%S"),
    }
    plan = ensure_canonical_plan(slots)
    request_digest = canonical_request_digest(slots)
    slots.update({"quote_request_digest": request_digest, "quote_submitted_digest": request_digest,
                  "current_quote_snapshot": {"version": int(plan["version"]), "plan_version": str(plan["version"]),
                  "plan_digest": plan["digest"], "request_digest": request_digest, "quote_id": slots["quote_id"],
                  "quote_no": slots["quote_no"], "quote_status": "success", "carrier": slots["carrier"],
                  "expiry": slots["quote_expired_time"], "premium": slots["quote_total_premium"]}})
    return SessionState(session_id=session_id, active_process="quote", quote_stage="quoted", slots=slots)
