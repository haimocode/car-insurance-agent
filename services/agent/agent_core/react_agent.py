from __future__ import annotations

import re
from dataclasses import dataclass

from .intents import classify_intent
from .state import ConversationNode, SessionState, StateStore
from .tools import InsuranceTools, ToolResult


FIELD_LABELS = {
    "plate_no": "车牌号",
    "vin": "车架号/VIN",
    "owner_name": "车主姓名",
    "id_no": "证件号",
    "coverage_plan": "保障方案",
}

NODE_REQUIRED_FIELDS = {
    ConversationNode.UNBOUND_VEHICLE: ["plate_no", "vin"],
    ConversationNode.INCOMPLETE_PROFILE: ["owner_name", "id_no", "coverage_plan"],
    ConversationNode.PLAN_CHANGE: ["coverage_plan"],
    ConversationNode.QUOTE_FAILED: ["plate_no", "vin", "owner_name", "id_no", "coverage_plan"],
    ConversationNode.POLICY_QUERY: ["plate_no", "id_no"],
}


@dataclass(frozen=True)
class ReActStep:
    thought: str
    action: str
    observation: str


class AutoInsuranceReActAgent:
    def __init__(self, store: StateStore | None = None, tools: InsuranceTools | None = None) -> None:
        self.store = store or StateStore()
        self.tools = tools or InsuranceTools()

    def run(self, session_id: str, user_input: str) -> list[ReActStep]:
        state = self.store.load(session_id)
        remembered_before = sorted(state.slots)
        state.remember(self._extract_slots(user_input))

        intent = classify_intent(user_input)
        state.last_intent = intent.name
        node = self._decide_node(intent.name, state)
        state.node = node.value
        missing = self._missing_fields(node, state)
        state.missing_fields = missing

        steps = [
            ReActStep(
                thought=(
                    f"Classified intent={intent.name}; use stored slots first so the user does not repeat "
                    f"{', '.join(remembered_before) or 'previous fields'}."
                ),
                action="intent_recognition",
                observation=f"node={state.node}, confidence={intent.confidence:.2f}, state_backend={self.store.backend}",
            )
        ]

        if missing:
            question = self._build_follow_up(node, missing)
            steps.append(
                ReActStep(
                    thought="Required fields are still missing; ask only for the missing fields.",
                    action="ask_follow_up",
                    observation=question,
                )
            )
        else:
            tool_result = self._act(node, intent.name, state)
            steps.append(
                ReActStep(
                    thought="All required fields for this node are available; call the business tool.",
                    action=tool_result.name,
                    observation=tool_result.observation,
                )
            )
            state.remember(tool_result.data)
            if not tool_result.success:
                state.node = ConversationNode.QUOTE_FAILED.value

        state.trace.extend(
            {"thought": step.thought, "action": step.action, "observation": step.observation}
            for step in steps
        )
        self.store.save(state)
        return steps

    def _decide_node(self, intent: str, state: SessionState) -> ConversationNode:
        if intent == "query_policy":
            return ConversationNode.POLICY_QUERY
        if intent == "plan_change":
            return ConversationNode.PLAN_CHANGE
        if state.slots.get("last_failure_reason") or state.slots.get("simulate_quote_failure") == "true":
            return ConversationNode.QUOTE_FAILED
        if not state.slots.get("vehicle_bound"):
            return ConversationNode.UNBOUND_VEHICLE
        if self._missing_fields(ConversationNode.INCOMPLETE_PROFILE, state):
            return ConversationNode.INCOMPLETE_PROFILE
        return ConversationNode.PLAN_CHANGE if intent == "send_order_link" else ConversationNode.INCOMPLETE_PROFILE

    def _act(self, node: ConversationNode, intent: str, state: SessionState) -> ToolResult:
        if node == ConversationNode.UNBOUND_VEHICLE:
            return self.tools.bind_vehicle(state.slots)
        if node == ConversationNode.PLAN_CHANGE:
            return self.tools.modify_plan(state.slots)
        if node == ConversationNode.POLICY_QUERY:
            return self.tools.query_policy(state.slots)
        if intent == "send_order_link":
            return self.tools.send_order_link(state.slots)
        return self.tools.quote(state.slots)

    @staticmethod
    def _missing_fields(node: ConversationNode, state: SessionState) -> list[str]:
        return [field for field in NODE_REQUIRED_FIELDS[node] if not state.slots.get(field)]

    @staticmethod
    def _build_follow_up(node: ConversationNode, missing: list[str]) -> str:
        labels = "、".join(FIELD_LABELS[field] for field in missing)
        prompts = {
            ConversationNode.UNBOUND_VEHICLE: "还没有完成绑车，请补充：",
            ConversationNode.INCOMPLETE_PROFILE: "资料还不完整，请补充：",
            ConversationNode.PLAN_CHANGE: "要修改方案，请告诉我新的：",
            ConversationNode.QUOTE_FAILED: "上次报价失败，需要补齐或确认：",
            ConversationNode.POLICY_QUERY: "查保单需要补充：",
        }
        return f"{prompts[node]}{labels}。已保存的信息不会重复询问。"

    @staticmethod
    def _extract_slots(user_input: str) -> dict[str, str]:
        slots: dict[str, str] = {}
        normalized = user_input.upper()

        plate_match = re.search(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5}", normalized)
        if plate_match:
            slots["plate_no"] = plate_match.group(0)
        else:
            ascii_plate_match = re.search(r"\b(?:PLATE\s*)?([A-Z]{1,3}-?[A-Z0-9]{5,8})\b", normalized)
            if ascii_plate_match:
                slots["plate_no"] = ascii_plate_match.group(1)

        vin_match = re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", normalized)
        if vin_match:
            slots["vin"] = vin_match.group(0)

        id_match = re.search(r"\b\d{17}[\dX]\b", normalized)
        if id_match:
            slots["id_no"] = id_match.group(0)

        owner_match = re.search(r"(?:车主|姓名)[:：]?\s*([\u4e00-\u9fa5]{2,4})", user_input)
        if owner_match:
            slots["owner_name"] = owner_match.group(1)
        else:
            owner_match = re.search(r"\b(?:owner|name)[:=]?\s*([A-Za-z][A-Za-z\s]{1,30})", user_input, re.I)
            if owner_match:
                slots["owner_name"] = owner_match.group(1).strip()

        if any(word in user_input for word in ["三者", "300万", "300 万", "300w", "tpl_300w"]):
            slots["coverage_plan"] = "vehicle_damage+tpl_300w"
        elif any(word in user_input for word in ["基础", "最低", "交强"]):
            slots["coverage_plan"] = "basic"

        if "平安" in user_input:
            slots["carrier"] = "pingan"
        elif "人保" in user_input:
            slots["carrier"] = "picc"
        elif "太保" in user_input:
            slots["carrier"] = "cpic"

        if "报价失败" in user_input or "失败" in user_input:
            slots["simulate_quote_failure"] = "true"

        return slots
