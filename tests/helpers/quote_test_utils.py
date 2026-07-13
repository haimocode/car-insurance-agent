from __future__ import annotations

from collections import Counter
from typing import Any

from services.agent.agent_core.state import SessionState, UserProfile
from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall, ToolResult


class MemoryStateStore:
    backend = "memory"

    def __init__(self, state: SessionState | None = None) -> None:
        self.states: dict[str, SessionState] = {}
        if state:
            self.states[state.session_id] = state

    def load(self, session_id: str) -> SessionState:
        return self.states.setdefault(session_id, SessionState(session_id=session_id))

    def save(self, state: SessionState) -> None:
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

    def call(self, call: ToolCall, slots: dict[str, str]) -> ToolResult:
        self.calls[call.name] += 1
        return super().call(call, slots)


class FakeRetriever:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows if rows is not None else [{
            "id": "plan-template",
            "text": "车险方案建议应先满足交强险合规，再配置车损险、三者险等商业险。",
            "source_path": "knowledge-base/product-requirements/common/car-insurance-product-requirements.md",
            "metadata": {"category": "plan_advice"},
        }]
        self.calls = 0

    def retrieve(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.calls += 1
        return self.rows


class DisabledLLM:
    enabled = False

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict | None:
        return None
