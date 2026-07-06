from __future__ import annotations

import re
from dataclasses import dataclass

from .intents import classify_intent
from .llm import DeepSeekClient
from .state import SessionState, StateStore
from .tools import InsuranceTools, ToolResult


@dataclass(frozen=True)
class ReActStep:
    thought: str
    action: str
    observation: str


class AutoInsuranceReActAgent:
    def __init__(
        self,
        store: StateStore | None = None,
        tools: InsuranceTools | None = None,
        llm: DeepSeekClient | None = None,
    ) -> None:
        self.store = store or StateStore()
        self.tools = tools or InsuranceTools()
        self.llm = llm or DeepSeekClient()

    def run(self, session_id: str, user_input: str) -> list[ReActStep]:
        state = self.store.load(session_id)
        self._extract_slots(state, user_input)

        intent = classify_intent(user_input)
        state.last_intent = intent.name

        steps: list[ReActStep] = [
            ReActStep(
                thought=self._think(
                    user_input=user_input,
                    intent=intent.name,
                    fallback=f"用户输入需要先识别业务意图。{intent.reason}",
                ),
                action="intent_recognition",
                observation=f"intent={intent.name}, confidence={intent.confidence:.2f}",
            )
        ]

        tool_result = self._act(intent.name, state)
        steps.append(
            ReActStep(
                thought=self._think(
                    user_input=user_input,
                    intent=intent.name,
                    fallback="根据当前意图和已收集槽位选择一个业务工具执行。",
                ),
                action=tool_result.name,
                observation=tool_result.observation,
            )
        )

        state.trace.extend(
            {"thought": step.thought, "action": step.action, "observation": step.observation}
            for step in steps
        )
        state.slots.update(tool_result.data)
        self.store.save(state)
        return steps

    def _act(self, intent: str, state: SessionState) -> ToolResult:
        if intent == "bind_vehicle":
            return self.tools.bind_vehicle(state.slots)
        if intent == "send_order_link":
            return self.tools.send_order_link(state.slots)
        if intent == "query_policy":
            return self.tools.query_policy(state.slots)
        return self.tools.quote(state.slots)

    def _think(self, user_input: str, intent: str, fallback: str) -> str:
        prompt = (
            "请为车险 ReAct agent 生成一句简洁 Thought。"
            "只输出 Thought 内容，不要输出 Action 或 Observation。\n"
            f"Intent: {intent}\n"
            f"User input: {user_input}"
        )
        thought = self.llm.complete(
            system_prompt="你是谨慎的车险 ReAct agent。",
            user_prompt=prompt,
        )
        return thought or fallback

    @staticmethod
    def _extract_slots(state: SessionState, user_input: str) -> None:
        plate_match = re.search(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5}", user_input.upper())
        if plate_match:
            state.slots["plate_no"] = plate_match.group(0)

        vin_match = re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", user_input.upper())
        if vin_match:
            state.slots["vin"] = vin_match.group(0)

        if "平安" in user_input:
            state.slots["carrier"] = "平安产险"
        elif "人保" in user_input:
            state.slots["carrier"] = "人保财险"
        elif "太保" in user_input:
            state.slots["carrier"] = "太保产险"
