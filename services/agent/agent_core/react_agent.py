from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from services.rag.retriever import TwoStageRetriever, judge_rule_constraints

from .intents import classify_intent
from .state import ConversationNode, SessionState, StateStore, UserStore
from .tools import InsuranceTools, ToolCall, ToolResult


FIELD_LABELS = {
    "plate_no": "车牌号",
    "vin": "车架号/VIN",
    "owner_name": "车主姓名",
    "id_no": "证件号",
    "coverage_plan": "保障方案",
    "areaCode": "投保城市代码",
    "image_path": "影像路径",
    "quote_refresh": "重新报价",
}

NODE_REQUIRED_FIELDS = {
    ConversationNode.UNBOUND_VEHICLE: ["plate_no", "vin"],
    ConversationNode.INCOMPLETE_PROFILE: ["owner_name", "id_no", "coverage_plan", "areaCode"],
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
    def __init__(
        self,
        store: StateStore | None = None,
        tools: InsuranceTools | None = None,
        user_store: UserStore | None = None,
        retriever: Any | None = None,
    ) -> None:
        self.store = store or StateStore()
        self.tools = tools or InsuranceTools()
        self.user_store = user_store or UserStore()
        self.retriever = retriever or TwoStageRetriever()

    def run(self, session_id: str, user_input: str, user_id: str) -> list[ReActStep]:
        user = self.user_store.load(user_id)
        state = self.store.load(session_id)
        state.user_id = user_id
        state.remember(user.slots)
        remembered_before = sorted(state.slots)
        state.remember(self._extract_slots(user_input))
        if state.slots.get("ocr_fields_confirmed") == "true":
            self._promote_confirmed_ocr_fields(state)

        intent = classify_intent(user_input)
        state.last_intent = intent.name
        node = self._decide_node(intent.name, state)
        state.node = node.value
        missing = self._missing_fields(node, state, intent.name)
        state.missing_fields = missing

        retrieved_rules: list[dict[str, Any]] = []
        retrieval_error = ""
        if not missing or self._requires_constraint_check(user_input):
            try:
                retrieved_rules = self.retriever.retrieve(
                    user_input,
                    business_type="quote",
                    carrier=state.slots.get("carrier"),
                    candidate_k=20,
                    top_n=5,
                )
            except Exception as exc:  # RAG failure must degrade to deterministic guards.
                retrieval_error = type(exc).__name__

        rule_decision = judge_rule_constraints(user_input, retrieved_rules)

        steps = [
            ReActStep(
                thought=(
                    f"Classified intent={intent.name}; use stored slots first so the user does not repeat "
                    f"{', '.join(remembered_before) or 'previous fields'}."
                ),
                action="intent_recognition",
                observation=(
                    f"node={state.node}, confidence={intent.confidence:.2f}, "
                    f"user_id={user_id}, state_backend={self.store.backend}, user_backend={self.user_store.backend}"
                ),
            )
        ]

        if retrieved_rules or retrieval_error:
            steps.append(
                ReActStep(
                    thought="Retrieve broadly with Milvus, rerank evidence, then apply field and wording constraints.",
                    action="knowledge_retrieval",
                    observation=(
                        f"candidates={len(retrieved_rules)}, sources="
                        f"{[row.get('source_path') for row in retrieved_rules]}, error={retrieval_error or 'none'}"
                    ),
                )
            )

        if rule_decision.blocks_tool_call:
            steps.append(
                ReActStep(
                    thought="A hard insurance-field constraint requires clarification before quoting.",
                    action="ask_follow_up",
                    observation=rule_decision.user_message,
                )
            )
            state.slots["rule_decision"] = rule_decision.reason
            state.trace.extend(
                {"thought": step.thought, "action": step.action, "observation": self._redact_text(step.observation)}
                for step in steps
            )
            self.store.save(state)
            user.remember(state.slots)
            self.user_store.save(user)
            return steps

        if missing:
            question = self._build_follow_up(node, missing, intent.name)
            steps.append(
                ReActStep(
                    thought="Required fields are still missing; ask only for the missing fields.",
                    action="ask_follow_up",
                    observation=question,
                )
            )
        else:
            tool_call = self._build_tool_call(node, intent.name, state)
            if tool_call.name == "quote":
                tool_call.arguments["retrieved_rules"] = [
                    {
                        "id": row.get("id"),
                        "source_path": row.get("source_path"),
                        "score": row.get("score"),
                        "rerank_score": row.get("rerank_score"),
                        "metadata": row.get("metadata", {}),
                    }
                    for row in retrieved_rules
                ]
            steps.append(
                ReActStep(
                    thought="Build a local function-calling request for the selected business tool.",
                    action=f"tool_call:{tool_call.name}",
                    observation=f"arguments={self._redact_for_trace(tool_call.arguments)}",
                )
            )

            tool_result = self.tools.call(tool_call, state.slots)
            steps.append(
                ReActStep(
                    thought="Execute the function call and store returned business fields.",
                    action=tool_result.name,
                    observation=tool_result.observation,
                )
            )
            state.remember(tool_result.data)
            if not tool_result.success and tool_result.name.startswith("quote"):
                state.node = ConversationNode.QUOTE_FAILED.value

        state.trace.extend(
            {"thought": step.thought, "action": step.action, "observation": self._redact_text(step.observation)}
            for step in steps
        )
        self.store.save(state)
        user.remember(state.slots)
        self.user_store.save(user)
        return steps

    def _decide_node(self, intent: str, state: SessionState) -> ConversationNode:
        if intent == "query_policy":
            return ConversationNode.POLICY_QUERY
        if intent == "ocr":
            return ConversationNode.UNBOUND_VEHICLE
        if state.slots.get("last_failure_reason") or state.slots.get("simulate_quote_failure") == "true":
            return ConversationNode.QUOTE_FAILED
        if intent == "send_order_link":
            return ConversationNode.PLAN_CHANGE
        if not state.slots.get("vehicle_bound"):
            return ConversationNode.UNBOUND_VEHICLE
        if self._missing_fields(ConversationNode.INCOMPLETE_PROFILE, state, intent):
            return ConversationNode.INCOMPLETE_PROFILE
        return ConversationNode.INCOMPLETE_PROFILE

    def _build_tool_call(self, node: ConversationNode, intent: str, state: SessionState) -> ToolCall:
        arguments = dict(state.slots)
        if intent == "ocr":
            return ToolCall("ocr", arguments)
        if node == ConversationNode.UNBOUND_VEHICLE:
            return ToolCall("bind_vehicle", arguments)
        if node == ConversationNode.POLICY_QUERY:
            return ToolCall("query_policy", arguments)
        if intent == "send_order_link":
            return ToolCall("create_order_link", arguments)
        arguments["quote_request"] = self._build_quote_request(state)
        return ToolCall("quote", arguments)

    @staticmethod
    def _missing_fields(node: ConversationNode, state: SessionState, intent: str) -> list[str]:
        if intent == "ocr":
            return [] if state.slots.get("image_path") else ["image_path"]
        if intent == "send_order_link":
            if AutoInsuranceReActAgent._quote_is_expired(state):
                return ["quote_refresh"]
            return [] if state.slots.get("quote_id") or state.slots.get("quote_status") == "success" else ["coverage_plan"]
        return [field for field in NODE_REQUIRED_FIELDS[node] if not state.slots.get(field)]

    @staticmethod
    def _build_follow_up(node: ConversationNode, missing: list[str], intent: str) -> str:
        labels = "、".join(FIELD_LABELS[field] for field in missing)
        if intent == "ocr":
            return f"请提供需要 OCR 识别的{labels}。"
        if intent == "send_order_link" and "quote_refresh" in missing:
            return "当前报价已过期，需要先重新报价后再生成下单链接。"
        prompts = {
            ConversationNode.UNBOUND_VEHICLE: "还没有完成绑车，请补充：",
            ConversationNode.INCOMPLETE_PROFILE: "资料还不完整，请补充：",
            ConversationNode.PLAN_CHANGE: "要继续生成投保链接，请先确认：",
            ConversationNode.QUOTE_FAILED: "上次报价失败，需要补齐或确认：",
            ConversationNode.POLICY_QUERY: "查保单需要补充：",
        }
        return f"{prompts[node]}{labels}。已保存的信息不会重复追问。"

    @staticmethod
    def _build_quote_request(state: SessionState) -> dict[str, Any]:
        slots = state.slots
        company_id = slots.get("companyId") or slots.get("carrier") or "WBMK1000000"
        return {
            "requestId": slots.get("request_id", "demo-request-20260616235247"),
            "requestType": "wesure.car.quote",
            "requestTime": "20260616235247",
            "companyId": company_id,
            "requestData": {
                "flowId": slots.get("flowId", "demo-flow-20260616235247"),
                "businessType": 4,
                "carInfo": {
                    "areaCode": slots.get("areaCode", ""),
                    "licenceNo": slots.get("plate_no", ""),
                    "licenceNoAmendFlag": 0,
                    "vin": slots.get("vin", ""),
                    "licenceType": "02",
                    "engineNo": slots.get("engineNo", ""),
                    "modelName": slots.get("modelName", "北京现代BH7200AY"),
                    "firstRegisterDate": slots.get("firstRegisterDate", "20200831"),
                    "chgOwnerFlag": slots.get("chgOwnerFlag", "0"),
                    "modelCode": slots.get("modelCode", "XDAAFD0034"),
                },
                "stakeholderList": [
                    {
                        "roleType": role_type,
                        "name": slots.get("owner_name", ""),
                        "credentialType": "01",
                        "credentialNo": slots.get("id_no", ""),
                    }
                    for role_type in [1, 2, 3]
                ],
                "riskList": [
                    {
                        "riskCode": "PCR04",
                        "riskName": "交强险",
                        "clauseTypeCode": "PCR0401",
                        "kindItemList": [{"kindCode": "PCR040101", "kindName": "交强险"}],
                        "timeModifiableFlag": 1,
                    }
                ],
                "extSaleList": [
                    {
                        "productCode": slots.get("productCode", "PA2F"),
                        "comboCode": slots.get("comboCode", "PA3F06"),
                    }
                ],
            },
        }

    @staticmethod
    def _quote_is_expired(state: SessionState) -> bool:
        expired_time = state.slots.get("quote_expired_time")
        if not expired_time:
            return False
        try:
            return datetime.strptime(expired_time, "%Y%m%d%H%M%S") <= datetime.now()
        except ValueError:
            return True

    @staticmethod
    def _requires_constraint_check(user_input: str) -> bool:
        normalized = "".join(user_input.split())
        return "交强险" in normalized and any(word in normalized for word in ("调高", "提高", "加保额", "加额度"))

    @staticmethod
    def _promote_confirmed_ocr_fields(state: SessionState) -> None:
        ocr_fields = state.slots.get("ocr_fields")
        if not isinstance(ocr_fields, dict):
            return
        for name, item in ocr_fields.items():
            if not isinstance(item, dict):
                continue
            item["confirmed"] = True
            value = item.get("value")
            if value and value not in {"<plate_no>", "<vin>", "<name>", "<id_no>"}:
                state.slots[name] = value
        state.slots.pop("ocr_confirm_pending", None)

    @classmethod
    def _redact_for_trace(cls, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, nested in value.items():
                if key in {"plate_no", "licenceNo"}:
                    redacted[key] = "<plate_no>"
                elif key in {"vin"}:
                    redacted[key] = "<vin>"
                elif key in {"id_no", "credentialNo"}:
                    redacted[key] = "<id_no>"
                elif key in {"owner_name", "name"}:
                    redacted[key] = "<name>"
                elif key in {"engineNo"}:
                    redacted[key] = "<engine_no>"
                else:
                    redacted[key] = cls._redact_for_trace(nested)
            return redacted
        if isinstance(value, list):
            return [cls._redact_for_trace(item) for item in value]
        if isinstance(value, str):
            return cls._redact_text(value)
        return value

    @staticmethod
    def _redact_text(text: str) -> str:
        redacted = re.sub(
            r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-Z][A-Z0-9]{5,6}",
            "<plate_no>",
            text,
        )
        redacted = re.sub(r"\b[A-Z]{1,3}-[A-Z0-9]{5,8}\b", "<plate_no>", redacted)
        redacted = re.sub(r"\b[A-HJ-NPR-Z0-9]{17}\b", "<vin>", redacted)
        redacted = re.sub(r"\b\d{17}[\dX]\b", "<id_no>", redacted)
        redacted = re.sub(r"(车主|姓名)[:：]?\s*[\u4e00-\u9fa5]{2,4}", r"\1<name>", redacted)
        redacted = re.sub(r"'owner_name': '([\u4e00-\u9fa5]{2,4})'", "'owner_name': '<name>'", redacted)
        redacted = re.sub(r"'owner_name': '([A-Za-z][A-Za-z\s]{1,30})'", "'owner_name': '<name>'", redacted)
        return redacted

    @staticmethod
    def _extract_slots(user_input: str) -> dict[str, str]:
        slots: dict[str, str] = {}
        normalized = user_input.upper()

        if any(phrase in user_input for phrase in ("确认信息无误", "确认无误", "证件信息正确", "OCR信息正确")):
            slots["sensitive_fields_confirmed"] = "true"
            slots["ocr_fields_confirmed"] = "true"

        area_match = re.search(r"(?:AREA|AREACODE)[:=\s]+(\d{6})", normalized)
        if area_match:
            slots["areaCode"] = area_match.group(1)

        image_match = re.search(r"(?:image|file|path)[:=]\s*([^\s]+)", user_input, re.I)
        if image_match:
            slots["image_path"] = image_match.group(1)
        elif any(word in user_input.lower() for word in ["ocr", "image", "photo", "scan"]) or any(
            word in user_input for word in ["识别", "图片", "照片", "扫描", "上传"]
        ):
            slots["image_path"] = "demo-driving-license.jpg"

        plate_match = re.search(r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-Z][A-Z0-9]{5,6}", normalized)
        if plate_match:
            slots["plate_no"] = plate_match.group(0)
        else:
            ascii_plate_match = re.search(r"\bPLATE[:=\s]+([A-Z]{1,3}-?[A-Z0-9]{5,8})\b", normalized)
            if ascii_plate_match:
                slots["plate_no"] = ascii_plate_match.group(1)

        vin_match = re.search(r"\b[A-HJ-NPR-Z0-9]{17}\b", normalized)
        if vin_match:
            slots["vin"] = vin_match.group(0)

        id_match = re.search(r"(?:证件号|身份证|ID)[:：=\s]*([0-9]{17}[0-9X])", normalized, re.I)
        if id_match:
            slots["id_no"] = id_match.group(1)
        else:
            id_match = re.search(r"\b\d{17}[\dX]\b", normalized)
            if id_match:
                slots["id_no"] = id_match.group(0)

        owner_match = re.search(r"(?:车主|姓名)[:：]?\s*([\u4e00-\u9fa5]{2,4})", user_input)
        if owner_match:
            slots["owner_name"] = owner_match.group(1)
        else:
            owner_match = re.search(
                r"\b(?:owner|name)[:=]?\s*([A-Za-z][A-Za-z\s]{1,30}?)(?=\s+(?:id|vin|tpl|quote|policy|order)\b|$)",
                user_input,
                re.I,
            )
            if owner_match:
                slots["owner_name"] = owner_match.group(1).strip()

        if any(word in user_input.lower() for word in ["tpl_300w", "300w"]) or any(
            word in user_input for word in ["三者", "300万", "300 万"]
        ):
            slots["coverage_plan"] = "vehicle_damage+tpl_300w"
        elif any(word in user_input.lower() for word in ["standard", "family"]) or any(
            word in user_input for word in ["常规", "标准", "家庭"]
        ):
            slots["coverage_plan"] = "standard_family"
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

        quote_match = re.search(r"\bQUOTE-[A-Z0-9-]+\b", normalized)
        if quote_match:
            slots["quote_id"] = quote_match.group(0)

        return slots
