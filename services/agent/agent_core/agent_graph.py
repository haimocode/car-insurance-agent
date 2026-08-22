from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import os
from typing import Any

from langgraph.graph import END, START, StateGraph

from services.rag.hybrid import judge_rule_constraints
from services.rag.retrieval_profile import (
    AGENT_RAG_CANDIDATE_K,
    AGENT_RAG_TOP_N,
    AREA_CODE_READ_ONLY_PROFILES,
    CLARIFICATION_BOUNDARY_PROFILES,
    DETERMINISTIC_BOUNDARY_PROFILES,
    build_contextual_retrieval_profile,
    is_boundary_continuation,
)

from .execution_trace import current_recorder, elapsed_ms, started_timer
from .graph_state import ConsultationDraft, AgentGraphState, ReActStep
from .intents import IntentResult, classify_intent
from .quote_flow import QuoteDecision, decide_after_precheck, decide_after_tool_result, reduce_quote_turn
from .quote_plan import record_quote_success, update_need_profile
from .quote_validation import validate_quote_request
from .security import assess_answerability, assess_input_safety
from .slot_filling import parse_slot_turn
from .observability import observe_node
from .state import ConversationNode, persist_execution_trace, profile_safe_slots
from .tools import ToolCall
from .contracts import GateOutcome, RetrievalStatus, VerifiedEvidenceBundle
from .consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from services.rag.hybrid import RetrievalUnavailable, assess_sufficiency, verify_evidence_bundle
from .grounding import validate_consultation_draft, result_from_decision


MAX_QUOTE_TRANSITIONS = 6
GRAPH_RECURSION_LIMIT = 50


def build_agent_graph(agent: Any) -> Any:
    """Build and compile one dependency-bound graph for an agent instance."""

    builder = StateGraph(AgentGraphState)

    def invocation_cursor(client: Any) -> tuple[int | None, Any, dict[str, Any] | None]:
        history = getattr(client, "invocation_history", None)
        last = getattr(client, "last_invocation", None)
        snapshot = dict(last) if isinstance(last, dict) else None
        return (len(history) if isinstance(history, list) else None, last, snapshot)

    def new_invocation_evidence(
        client: Any, cursor: tuple[int | None, Any, dict[str, Any] | None],
    ) -> list[dict[str, Any]]:
        offset, previous_last, previous_snapshot = cursor
        history = getattr(client, "invocation_history", None)
        if offset is not None and isinstance(history, list):
            delta = [item for item in history[offset:] if isinstance(item, dict)]
            if delta:
                return delta
        current_last = getattr(client, "last_invocation", None)
        changed = current_last is not previous_last or (
            isinstance(current_last, dict) and previous_snapshot is not None and current_last != previous_snapshot
        )
        return [current_last] if isinstance(current_last, dict) and changed else []

    def record_llm_delta(
        node: str, client: Any, cursor: tuple[int | None, Any, dict[str, Any] | None],
    ) -> None:
        recorder = current_recorder()
        if not recorder:
            return
        for evidence in new_invocation_evidence(client, cursor):
            recorder.record(
                "llm_invocation", node=node, status=(
                    "success" if evidence.get("success") and evidence.get("schema_valid") else "degraded"
                ),
                duration_ms=evidence.get("latency_ms"), attempted=bool(evidence.get("attempted")),
                success=bool(evidence.get("success")), schema_valid=bool(evidence.get("schema_valid")),
                provider=str(evidence.get("provider") or ""), model=str(evidence.get("model") or ""),
                fallback_reason=str(evidence.get("fallback_reason") or ""),
                schema_failure_code=str(evidence.get("schema_failure_code") or ""),
                independence=str(evidence.get("independence") or ""),
            )

    def traced_node(name: str, function: Any) -> Any:
        def wrapped(graph_state: AgentGraphState) -> dict[str, Any]:
            recorder = current_recorder()
            started = started_timer()
            with observe_node(name):
                if recorder:
                    recorder.record("node_start", node=name, status="started")
                try:
                    result = function(graph_state)
                except Exception as exc:
                    if recorder:
                        recorder.record(
                            "node_error", node=name, status="error",
                            duration_ms=elapsed_ms(started), error_type=type(exc).__name__,
                        )
                    raise
                if recorder:
                    recorder.capture_steps(result.get("steps"))
                    recorder.record(
                        "node_success", node=name, status="success", duration_ms=elapsed_ms(started)
                    )
            return result
        return wrapped

    def trace_route(node: str, route: str) -> str:
        recorder = current_recorder()
        if recorder:
            recorder.record("route", node=node, status="success", route=route)
        return route

    def decide_route(node: str, decision: Any) -> str:
        try:
            route = decision()
        except Exception as exc:
            recorder = current_recorder()
            if recorder:
                recorder.record("route", node=node, status="error",
                                reason_code="route_evaluation_failed", error_type=type(exc).__name__)
            raise
        return trace_route(node, route)

    def safety_gate(graph_state: AgentGraphState) -> dict[str, Any]:
        return {"safety": assess_input_safety(graph_state["user_input"])}

    def route_safety(graph_state: AgentGraphState) -> str:
        return decide_route("safety_gate", lambda: "blocked" if graph_state["safety"].blocked else "load")

    def blocked_response(graph_state: AgentGraphState) -> dict[str, Any]:
        safety = graph_state["safety"]
        return {
            "response_mode": "safe_refusal",
            "decision_action": "refuse",
            "business_action": "",
            "reason_code": safety.reason_code,
            "steps": [ReActStep(
                thought="Input safety gate blocked untrusted content before any side effect.",
                action="safety_gate",
                observation=safety.user_message,
                business_action="",
                reason_code=safety.reason_code,
            )]
        }

    def answerability_gate(graph_state: AgentGraphState) -> dict[str, Any]:
        decision = assess_answerability(graph_state["user_input"], graph_state.get("session"))
        recorder = current_recorder()
        if recorder:
            recorder.record(
                "decision", node="answerability_gate", status="success",
                reason_code=decision.reason_code, response_mode=decision.response_mode,
                citation_policy=decision.citation_policy,
                allows_business_action=decision.allows_business_action,
                persist_policy=decision.persist_policy,
            )
        return {"answerability": decision}

    def route_answerability(graph_state: AgentGraphState) -> str:
        return decide_route(
            "answerability_gate",
            lambda: "respond" if graph_state["answerability"].terminal else "continue",
        )

    def answerability_response(graph_state: AgentGraphState) -> dict[str, Any]:
        decision = graph_state["answerability"]
        action = {
            "safe_refusal": "refusal_response",
            "no_answer": "no_answer_response",
            "clarify": "targeted_clarification",
        }[decision.response_mode]
        return {
            "response_mode": decision.response_mode,
            "decision_action": action,
            "business_action": "",
            "reason_code": decision.reason_code,
            "steps": [ReActStep(
                thought="Answerability policy ended the turn before slot extraction or side effects.",
                action=action,
                observation=decision.user_message,
                reason_code=decision.reason_code,
            )],
        }

    def load_state(graph_state: AgentGraphState) -> dict[str, Any]:
        envelope = graph_state.get("invocation")
        if envelope is None:
            raise PermissionError("trusted_invocation_required")
        user_id = graph_state["user_id"]
        session_id = graph_state["session_id"]

        # Stores and test doubles may return live object aliases. Quote reducers and
        # plan helpers mutate nested slot structures, so never expose those aliases
        # to downstream graph nodes before the single finalize/save boundary.
        user = deepcopy(agent.user_store.load(user_id))
        try:
            loaded_session = agent.store.load(session_id, user_id)
        except TypeError:  # Backward-compatible custom stores used by integrations.
            loaded_session = agent.store.load(session_id)
        session = deepcopy(loaded_session)
        session.user_id = user_id
        safe_user_slots = profile_safe_slots(user.slots)
        # Migrate previously persisted internal/session-only keys out of the
        # durable user profile before they can seed a new session.
        user.slots = safe_user_slots
        session.remember(safe_user_slots)
        context = DecisionContextAssembler()(
            envelope, state_revision=session.state_revision,
            boundary=str(session.slots.get("_knowledge_boundary_profile") or ""),
        )
        return {
            "user": user,
            "session": session,
            "remembered_before": sorted(session.slots),
            "decision_context": context,
        }

    def parse_and_fill(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        user_input = graph_state["user_input"]
        area_code_before_present = "areaCode" in session.slots
        area_code_before = str(session.slots.get("areaCode") or "")
        session.remember(agent._extract_slots(user_input))
        slot_result = parse_slot_turn(user_input, session.slots)
        session.remember(slot_result.slots)
        update_need_profile(session.slots, user_input)
        if session.slots.get("ocr_fields_confirmed") == "true":
            agent._promote_confirmed_ocr_fields(session)
        return {
            "session": session, "slot_result": slot_result,
            "area_code_before_present": area_code_before_present,
            "area_code_before": area_code_before,
        }

    def classify(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        cursor = invocation_cursor(agent.intent_llm)
        intent = classify_intent(
            graph_state["user_input"],
            context=agent._intent_context(session),
            llm_client=agent.intent_llm,
        )
        prior_profile = str(session.slots.get("_knowledge_boundary_profile") or "")
        if is_boundary_continuation(graph_state["user_input"], prior_profile):
            intent = IntentResult(
                "knowledge_qa", max(intent.confidence, 0.9),
                "Server-owned continuation of the prior insurance boundary topic.",
                source="state",
            )
        elif prior_profile:
            session.slots.pop("_knowledge_boundary_profile", None)
        agent._remember_intent_entities(session, intent)
        record_llm_delta("intent_llm", agent.intent_llm, cursor)
        return {"session": session, "intent": intent}

    def quote_decision(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        intent = graph_state["intent"]
        slot_result = graph_state["slot_result"]
        should_route = (
            session.active_process == "quote"
            or bool(session.quote_stage)
            or bool(session.pending_confirmation)
            or intent.name == "quote"
            or intent.name == "send_order_link"
            or (session.pending_action == "formal_quote" and slot_result.control in {"confirm", "deny", "cancel"})
        )
        decision = None
        if should_route:
            candidate = reduce_quote_turn(
                active_process=session.active_process,
                quote_stage=session.quote_stage,
                pending_confirmation=session.pending_confirmation,
                pending_action=session.pending_action,
                slots=session.slots,
                slot_result=slot_result,
                intent_name=intent.name,
            )
            if candidate.handled:
                decision = candidate
        return {
            "quote_decision": decision,
            "quote_transition_count": 0,
            "quote_effect_count": 0,
        }

    def route_quote(graph_state: AgentGraphState) -> str:
        return decide_route(
            "quote_decision", lambda: "quote" if graph_state.get("quote_decision") is not None else "general"
        )

    def quote_effect(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        decision = graph_state["quote_decision"]
        transition_count = graph_state.get("quote_transition_count", 0)
        effect_count = graph_state.get("quote_effect_count", 0)
        if decision is None:
            return {"quote_decision": None}
        if transition_count > MAX_QUOTE_TRANSITIONS:
            return {
                "quote_decision": None,
                "quote_effect_count": effect_count + 1,
                "steps": [ReActStep(
                    thought="Quote flow reached a safety recursion limit.",
                    action="manual_handoff",
                    observation="报价流程状态异常，已转人工处理。",
                )],
            }

        agent._apply_quote_decision(session, decision)
        emitted: list[ReActStep] = []
        if decision.message and decision.action not in {"bind_vehicle", "submit_quote", "run_precheck", "retry_quote"}:
            emitted.append(ReActStep(
                thought=f"Advance deterministic quote flow to {session.quote_stage or 'idle'}.",
                action=agent._quote_action_name(decision.action),
                observation=decision.message,
                business_action=agent._business_action_for(decision.action),
            ))

        next_decision: QuoteDecision | None = None
        if decision.action == "bind_vehicle":
            tool_call = ToolCall("bind_vehicle", dict(session.slots))
            emitted.append(ReActStep(
                thought="Vehicle slots are complete; bind the vehicle before collecting quote data.",
                action="tool_call:bind_vehicle",
                observation=f"arguments={agent._redact_for_trace(tool_call.arguments)}",
            ))
            tool_result = agent._call_tool(tool_call, session, graph_state.get("invocation"))
            emitted.append(ReActStep(
                thought="Store vehicle binding result and continue the quote reducer.",
                action=tool_result.name,
                observation=tool_result.observation,
            ))
            session.remember(tool_result.data)
            next_decision = decide_after_tool_result("bind_vehicle", tool_result, session.slots)

        elif decision.action == "run_precheck":
            session.slots["quote_request"] = agent._build_quote_request(session)
            precheck = validate_quote_request(session.slots)
            session.remember(precheck.to_data())
            emitted.append(ReActStep(
                thought="Run deterministic quote precheck before asking for final submission.",
                action="quote_precheck",
                observation=precheck.user_message or f"quote_precheck_status={precheck.status}",
            ))
            next_decision = decide_after_precheck(precheck, session.slots)

        elif decision.action in {"submit_quote", "retry_quote"}:
            request = session.slots.get("quote_request") if isinstance(session.slots.get("quote_request"), dict) else {}
            if not request or request.get("requestDigest") != session.slots.get("quote_request_digest"):
                session.slots["quote_request"] = agent._build_quote_request(session)
            tool_call = ToolCall("quote", dict(session.slots))
            emitted.append(ReActStep(
                thought="Submit an idempotent carrier quote request.",
                action="tool_call:quote",
                observation=(
                    f"request_digest={session.slots.get('quote_request_digest', '')}, "
                    f"plan_version={session.slots.get('plan_version', '1')}, validated_fields=complete"
                ),
            ))
            tool_result = agent._call_tool(tool_call, session, graph_state.get("invocation"))
            emitted.append(ReActStep(
                thought="Consume quote result, including retry or manual handoff directives.",
                action=tool_result.name,
                observation=tool_result.observation,
            ))
            session.remember(tool_result.data)
            if tool_result.success and tool_result.name in {"quote", "quote_idempotent"}:
                record_quote_success(session.slots, tool_result.data)
            next_decision = decide_after_tool_result("quote", tool_result, session.slots)

        elif decision.action in {"create_order_link", "retry_order_link"}:
            arguments = dict(decision.metadata.get("order_link_args") or {})
            tool_call = ToolCall("create_order_link", arguments)
            emitted.append(ReActStep(
                thought="Create an idempotent order link for the confirmed final quote snapshot.",
                action="tool_call:create_order_link",
                observation=(
                    "arguments=validated_final_quote, "
                    f"carrier={arguments.get('carrier', '')}, "
                    f"plan_version={arguments.get('plan_version', '')}"
                ),
            ))
            tool_result = agent._call_tool(tool_call, session, graph_state.get("invocation"))
            emitted.append(ReActStep(
                thought="Consume order-link result and retry once only for retryable system failures.",
                action=tool_result.name,
                observation=tool_result.observation,
            ))
            session.remember(tool_result.data)
            next_decision = decide_after_tool_result("create_order_link", tool_result, session.slots)

        delta: dict[str, Any] = {
            "session": session,
            "quote_decision": next_decision,
            "quote_effect_count": effect_count + 1,
            "response_mode": "clarify" if decision.action in {"ask_follow_up", "ask_confirmation"} else "answer",
            "decision_action": decision.action,
            "business_action": agent._business_action_for(decision.action),
            "reason_code": "quote_flow",
        }
        if emitted:
            delta["steps"] = emitted
        if next_decision is not None:
            delta["quote_transition_count"] = transition_count + 1
        return delta

    def route_quote_effect(graph_state: AgentGraphState) -> str:
        return decide_route(
            "quote_effect", lambda: "continue" if graph_state.get("quote_decision") is not None else "finalize"
        )

    def _general_business_branch(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        user_input = graph_state["user_input"]
        user_id = graph_state["user_id"]
        intent = graph_state["intent"]
        slot_result = graph_state["slot_result"]

        confirmation_response = agent._consume_confirmation(intent, session)
        if confirmation_response:
            session.last_intent = intent.name
            return {
                "session": session,
                "steps": [ReActStep(
                    thought="Resolve a short confirmation against the current pending action.",
                    action="intent_recognition",
                    observation=confirmation_response,
                )],
            }
        if intent.name == "confirm" and session.slots.get("confirmed_intent"):
            intent = IntentResult(
                name=session.slots.pop("confirmed_intent"),
                confidence=0.96,
                reason="Pending action confirmed by user.",
                source="state",
            )
        session.last_intent = intent.name
        node = agent._decide_node(intent.name, session)
        session.node = node.value
        # Knowledge questions never need vehicle or identity fields. Keeping these
        # empty also prevents a later observer from mistaking a RAG-only turn for
        # the beginning of a personal-policy transaction.
        missing = [] if intent.name == "knowledge_qa" else agent._missing_fields(node, session, intent.name)
        session.missing_fields = missing

        # General business actions never carry RAG rows. Advice and knowledge
        # questions are routed through the v2 RetrievalRequest/Bundle boundary.
        rule_decision = judge_rule_constraints(user_input, [])
        steps = [ReActStep(
            thought=(
                f"Classified intent={intent.name}; use stored slots first so the user does not repeat "
                f"{', '.join(graph_state['remembered_before']) or 'previous fields'}."
            ),
            action="intent_recognition",
            observation=(
                f"node={session.node}, confidence={intent.confidence:.2f}, "
                f"user_id={user_id}, state_backend={agent.store.backend}, user_backend={agent.user_store.backend}"
            ),
            business_action="",
        )]

        if rule_decision.blocks_tool_call:
            steps.append(ReActStep(
                thought="A hard insurance-field constraint requires clarification before quoting.",
                action="ask_follow_up",
                observation=rule_decision.user_message,
            ))
            session.slots["rule_decision"] = rule_decision.reason
            return _general_delta(session, intent, steps)

        if intent.name in {"needs_clarification", "out_of_scope"}:
            observation = (
                "没有待确认的业务动作，请说明你想办理正式报价、方案建议、查保单还是其他车险事项。"
                if intent.name == "needs_clarification" and slot_result.control
                else "我可以帮你做车险方案建议、正式报价、绑车、OCR、查保单或发送投保链接。"
                if intent.name == "needs_clarification"
                else "这个问题不在车险办理范围内；我可以继续帮你处理车险相关事项。"
            )
            steps.append(ReActStep(
                thought="Intent is not safe enough for a business action.",
                action="ask_follow_up",
                observation=observation,
            ))
            return _general_delta(session, intent, steps)

        if agent._requires_risky_confirmation(intent, session):
            session.pending_action = agent._pending_action_for(intent.name)
            steps.append(ReActStep(
                thought="This intent can trigger a business action, so require explicit confirmation first.",
                action="ask_confirmation",
                observation=agent._confirmation_prompt(intent.name),
            ))
            return _general_delta(session, intent, steps)

        if missing:
            steps.append(ReActStep(
                thought="Required fields are still missing; ask only for the missing fields.",
                action="ask_follow_up",
                observation=agent._build_follow_up(node, missing, intent.name),
            ))
        else:
            tool_call = agent._build_tool_call(node, intent.name, session)
            steps.append(ReActStep(
                thought="Build a local function-calling request for the selected business tool.",
                action=f"tool_call:{tool_call.name}",
                observation=f"arguments={agent._redact_for_trace(tool_call.arguments)}",
            ))
            tool_result = agent._call_tool(tool_call, session, graph_state.get("invocation"))
            steps.append(ReActStep(
                thought="Execute the function call and store returned business fields.",
                action=tool_result.name,
                observation=tool_result.observation,
            ))
            session.remember(tool_result.data)
            session.pending_action = ""
            if not tool_result.success and tool_result.name.startswith("quote"):
                session.node = ConversationNode.QUOTE_FAILED.value

        return _general_delta(session, intent, steps)

    def general_prepare(graph_state: AgentGraphState) -> dict[str, Any]:
        """Prepare non-quote routing and consume confirmation exactly once."""
        session = graph_state["session"]
        intent = graph_state["intent"]
        slot_result = graph_state["slot_result"]
        confirmation_response = agent._consume_confirmation(intent, session)
        if confirmation_response:
            session.last_intent = intent.name
            return {
                "session": session,
                "general_complete": True,
                "steps": [ReActStep(
                    thought="Resolve a short confirmation against the current pending action.",
                    action="intent_recognition",
                    observation=confirmation_response,
                )],
            }
        if intent.name == "confirm" and session.slots.get("confirmed_intent"):
            intent = IntentResult(
                name=session.slots.pop("confirmed_intent"),
                confidence=0.96,
                reason="Pending action confirmed by user.",
                source="state",
            )
        session.last_intent = intent.name
        node = agent._decide_node(intent.name, session)
        session.node = node.value
        # A RAG-only knowledge turn must not initiate collection of vehicle or
        # identity fields reserved for a personal-policy transaction.
        missing = [] if intent.name == "knowledge_qa" else agent._missing_fields(node, session, intent.name)
        session.missing_fields = missing
        step = ReActStep(
            thought=(
                f"Classified intent={intent.name}; use stored slots first so the user does not repeat "
                f"{', '.join(graph_state['remembered_before']) or 'previous fields'}."
            ),
            action="intent_recognition",
            observation=(
                f"node={session.node}, confidence={intent.confidence:.2f}, "
                f"user_id={graph_state['user_id']}, state_backend={agent.store.backend}, "
                f"user_backend={agent.user_store.backend}"
            ),
            business_action="",
        )
        return {"session": session, "intent": intent, "general_complete": False, "steps": [step]}

    def route_general_prepare(graph_state: AgentGraphState) -> str:
        def decision() -> str:
            if graph_state.get("general_complete"):
                return "finalize"
            if graph_state["intent"].name in {"plan_advice", "knowledge_qa"}:
                return "advice"
            return "action"
        return decide_route("general_prepare", decision)

    def general_action(graph_state: AgentGraphState) -> dict[str, Any]:
        delta = _general_business_branch(graph_state)
        # general_prepare already emitted the contractual intent_recognition step.
        steps = list(delta.get("steps", []))
        if steps and steps[0].action == "intent_recognition":
            delta["steps"] = steps[1:]
        visible = next((item for item in reversed(delta.get("steps", [])) if item.action != "intent_recognition"), None)
        clarify = bool(visible and visible.action in {"ask_follow_up", "ask_confirmation"})
        delta.update({
            "response_mode": "clarify" if clarify else "answer",
            "decision_action": "targeted_clarification" if clarify else (visible.action if visible else "answer"),
            "business_action": "" if clarify else (visible.business_action if visible else ""),
            "reason_code": "clarification_required" if clarify else (visible.reason_code if visible else "answerable"),
        })
        return delta

    def retrieve_knowledge(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        prior_profile = str(session.slots.get("_knowledge_boundary_profile") or "")
        profile = build_contextual_retrieval_profile(graph_state["user_input"], prior_profile)
        if profile.relevance_profile in AREA_CODE_READ_ONLY_PROFILES:
            if graph_state.get("area_code_before_present"):
                session.slots["areaCode"] = str(graph_state.get("area_code_before") or "")
            else:
                session.slots.pop("areaCode", None)
        if profile.relevance_profile in DETERMINISTIC_BOUNDARY_PROFILES:
            session.slots["_knowledge_boundary_profile"] = profile.relevance_profile
        else:
            session.slots.pop("_knowledge_boundary_profile", None)
        evidence_rows: list[dict[str, Any]] = []
        retrieval_reason_code = ""
        bundle = None
        retrieval_request = None
        recorder = current_recorder()
        if recorder:
            recorder.record(
                "decision", node="retrieval_profile", status="success",
                reason_code=profile.reason_code, route=profile.domain,
            )
        try:
            context = graph_state.get("decision_context")
            if context is None:
                raise PermissionError("trusted_invocation_required")
            rewrite = QueryRewriter().rewrite(graph_state["user_input"], context=context)
            corpus_version = os.getenv("RAG_CORPUS_VERSION", "") or str(getattr(agent.retriever, "corpus_version", "") or "")
            manifest_version = os.getenv("RAG_CORPUS_MANIFEST_VERSION", "") or str(getattr(agent.retriever, "manifest_version", "") or "")
            retrieval_request = build_retrieval_request(
                graph_state["invocation"], rewrite, context=context,
                business_type="quote", knowledge_types=profile.knowledge_types,
                corpus_version=corpus_version,
                manifest_version=manifest_version, attempt=1,
            )
            bundle = agent.retriever.retrieve(
                retrieval_request, candidate_k=AGENT_RAG_CANDIDATE_K, top_n=AGENT_RAG_TOP_N,
            )
            sufficiency = assess_sufficiency(bundle, required_groups=profile.required_evidence_groups)
            if sufficiency.retry_allowed:
                progress_terms = " ".join(sufficiency.missing_groups[:5])
                retry_request = replace(
                    retrieval_request,
                    semantic_query=f"{retrieval_request.semantic_query} {progress_terms}"[:1000].strip(),
                    lexical_query=f"{retrieval_request.lexical_query} {progress_terms}"[:1000].strip(),
                    attempt=2,
                    fingerprint="",
                )
                if retry_request.fingerprint != retrieval_request.fingerprint:
                    retrieval_request = retry_request
                    bundle = agent.retriever.retrieve(
                        retry_request, candidate_k=AGENT_RAG_CANDIDATE_K, top_n=AGENT_RAG_TOP_N,
                    )
                    sufficiency = assess_sufficiency(bundle, required_groups=profile.required_evidence_groups)
                    if recorder:
                        recorder.record(
                            "subspan", node="retrieve_knowledge", component="controlled_retry",
                            status=sufficiency.status.value, reason_code=sufficiency.reason_code,
                            attempt=2, fingerprint=retry_request.fingerprint,
                        )
            evidence_rows = [dict(row) for row in bundle.evidence]
        except Exception as exc:
            retrieval_reason_code = "retrieval_unavailable"
            request_id = retrieval_request.request_id if retrieval_request is not None else graph_state["invocation"].request_id
            bundle = VerifiedEvidenceBundle(
                request_id, RetrievalStatus.UNAVAILABLE,
                reason_code="retrieval_unavailable", attempt=getattr(retrieval_request, "attempt", 1),
                fingerprint=getattr(retrieval_request, "fingerprint", ""),
            )
        steps: list[ReActStep] = []
        if evidence_rows or retrieval_reason_code:
            steps.append(ReActStep(
                thought="Retrieve broadly with Milvus, rerank evidence, then apply field and wording constraints.",
                action="knowledge_retrieval",
                observation=(
                    f"candidates={len(evidence_rows)}, sources="
                    f"{[row.get('source_path') for row in evidence_rows]}, reason={retrieval_reason_code or 'none'}"
                ),
            ))
        return {
            "retrieval_profile": profile,
            "retrieval_reason_code": retrieval_reason_code,
            "retrieval_request": retrieval_request,
            "verified_evidence_bundle": bundle,
            "sufficiency": assess_sufficiency(bundle, required_groups=profile.required_evidence_groups) if bundle is not None else None,
            "retrieval_attempt": getattr(retrieval_request, "attempt", 1),
            "retrieval_fingerprint": getattr(retrieval_request, "fingerprint", ""),
            "steps": steps,
        }

    def verify_retrieval(graph_state: AgentGraphState) -> dict[str, Any]:
        profile = graph_state["retrieval_profile"]
        bundle = graph_state.get("verified_evidence_bundle")
        evidence_result, accepted, anchors = verify_evidence_bundle(
            bundle,
            expected_knowledge_types=profile.knowledge_types,
            required_groups=profile.required_evidence_groups,
        )
        generation_rows = agent._prepare_advice_evidence(accepted, include_provenance=True)
        generation_ids = {str(row.get("chunk_id") or row.get("id")) for row in generation_rows}
        generation_refs = [anchor for anchor in anchors if anchor.chunk_id in generation_ids]
        if bundle is not None and evidence_result.status == "passed" and generation_rows and generation_refs:
            authoritative_bundle = VerifiedEvidenceBundle(
                bundle.request_id, RetrievalStatus.PASSED,
                tuple(dict(row) for row in accepted if str(row.get("chunk_id") or row.get("id")) in generation_ids),
                tuple(generation_refs), "evidence_verified", bundle.attempt, bundle.fingerprint,
            )
        elif bundle is not None and bundle.status in {RetrievalStatus.NO_EVIDENCE, RetrievalStatus.UNAVAILABLE}:
            authoritative_bundle = bundle
        else:
            authoritative_bundle = VerifiedEvidenceBundle(
                bundle.request_id if bundle is not None else graph_state["invocation"].request_id,
                RetrievalStatus.DEGRADED, reason_code=evidence_result.reason_code,
                attempt=getattr(bundle, "attempt", 1), fingerprint=getattr(bundle, "fingerprint", ""),
            )
        recorder = current_recorder()
        if recorder:
            recorder.record("verification", node="verify_retrieval", status=evidence_result.status,
                            reason_code=evidence_result.reason_code, verification=evidence_result,
                            citation_refs=list(generation_refs), attempt=graph_state.get("retrieval_attempt", 1), fingerprint=graph_state.get("retrieval_fingerprint", ""))
        return {
            "rule_decision": judge_rule_constraints(graph_state["user_input"], generation_rows),
            "retrieval_verification": evidence_result,
            "evidence_verification": evidence_result,
            "verified_evidence_bundle": authoritative_bundle,
            "citation_refs": generation_refs,
        }

    def route_verified_retrieval(graph_state: AgentGraphState) -> str:
        return decide_route(
            "verify_retrieval",
            lambda: (
                "clarify" if graph_state["rule_decision"].blocks_tool_call
                else "generate" if graph_state.get("verified_evidence_bundle") is not None and graph_state["verified_evidence_bundle"].status == RetrievalStatus.PASSED
                else "no_evidence"
            ),
        )

    def rule_clarification(graph_state: AgentGraphState) -> dict[str, Any]:
        decision = graph_state["rule_decision"]
        return {
            "response_mode": "clarify", "decision_action": "targeted_clarification",
            "business_action": "", "reason_code": decision.reason,
            "steps": [ReActStep(
                thought="A verified insurance constraint requires a precise clarification.",
                action="ask_follow_up", observation=decision.user_message, reason_code=decision.reason,
            )],
        }

    def generate_plan_advice(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        boundary_profile = graph_state["retrieval_profile"].relevance_profile in DETERMINISTIC_BOUNDARY_PROFILES
        if boundary_profile:
            session.pending_action = ""
        elif graph_state["intent"].name == "plan_advice":
            session.pending_action = "formal_quote"
        cursor = invocation_cursor(agent.advice_llm)
        draft = agent._draft_from_verified_bundle(
            graph_state["user_input"], graph_state["verified_evidence_bundle"],
            graph_state.get("retrieval_reason_code", ""), session.slots.get("energy_type", ""),
            response_kind=graph_state["intent"].name,
            relevance_profile=graph_state["retrieval_profile"].relevance_profile,
        )
        record_llm_delta("generation_llm", agent.advice_llm, cursor)
        return {"session": session, "consultation_draft": draft}

    def no_evidence_response(graph_state: AgentGraphState) -> dict[str, Any]:
        """Create a fail-closed draft without entering the generation LLM node."""
        session = graph_state["session"]
        profile = graph_state["retrieval_profile"]
        boundary_profile = profile.relevance_profile in DETERMINISTIC_BOUNDARY_PROFILES
        if boundary_profile:
            session.pending_action = ""
        elif graph_state["intent"].name == "plan_advice":
            session.pending_action = ""
        draft = agent._draft_from_verified_bundle(
            graph_state["user_input"], graph_state["verified_evidence_bundle"],
            graph_state.get("retrieval_reason_code", ""), session.slots.get("energy_type", ""), response_kind=graph_state["intent"].name,
            relevance_profile=graph_state["retrieval_profile"].relevance_profile,
        )
        if profile.relevance_profile in CLARIFICATION_BOUNDARY_PROFILES:
            draft = ConsultationDraft(
                answer=agent._deterministic_policy_boundary_answer(
                    profile.relevance_profile, graph_state["user_input"],
                ),
                citation_ids=[], mode="no_evidence", response_kind="knowledge_qa",
            )
            return {
                "session": session, "consultation_draft": draft,
                "response_mode": "clarify", "decision_action": "targeted_clarification",
                "business_action": "", "reason_code": profile.reason_code,
            }
        needs_target = profile.domain == "unmapped" and profile.target != "out_of_scope"
        if needs_target:
            return {
                "session": session, "consultation_draft": draft,
                "response_mode": "clarify", "decision_action": "targeted_clarification",
                "business_action": "", "reason_code": profile.reason_code,
            }
        evidence_result = graph_state.get("evidence_verification")
        return {
            "session": session, "consultation_draft": draft,
            "response_mode": "no_answer", "decision_action": "no_answer_response",
            "business_action": "",
            "reason_code": getattr(evidence_result, "reason_code", "evidence_not_available"),
        }

    def verify_citations(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        answer, verification = agent._render_from_verified_bundle(
            graph_state["user_input"], graph_state["consultation_draft"],
            graph_state["verified_evidence_bundle"], graph_state.get("retrieval_reason_code", ""),
            session.slots.get("energy_type", ""),
        )
        recorder = current_recorder()
        if recorder:
            recorder.record("verification", node="verify_citations", status=verification.status,
                            reason_code=verification.reason_code, verification=verification)
        consultation_result = None
        bundle = graph_state.get("verified_evidence_bundle")
        if bundle is not None:
            profile = graph_state["retrieval_profile"]
            high_risk = profile.domain.startswith("claims") or any(
                signal in graph_state["user_input"] for signal in ("赔付", "赔偿", "理赔", "免责", "责任认定")
            )
            entailment = getattr(agent, "claim_entailment", None)
            entailment_cursor = invocation_cursor(entailment)
            invocation = graph_state["invocation"]
            decision = validate_consultation_draft(
                answer=answer,
                citation_ids=graph_state["consultation_draft"].citation_ids,
                bundle=bundle,
                entailment=entailment,
                high_risk=high_risk,
                human_review=getattr(agent, "human_review", None),
                request_id=bundle.request_id,
                review_context={
                    "tenant_id": invocation.tenant_id,
                    "subject_id": invocation.subject_id,
                    "trace_id": invocation.trace_id,
                },
            )
            record_llm_delta("entailment_llm", entailment, entailment_cursor)
            consultation_result = result_from_decision(
                decision=decision, answer=answer, bundle=bundle,
                request_id=bundle.request_id, trace_id=str(graph_state["invocation"].trace_id),
            )
            if recorder:
                recorder.record(
                    "subspan", node="verify_citations", component="claim_entailment_gate",
                    status="passed" if decision.allowed else "failed",
                    reason_code=decision.reason_code,
                    independence=decision.entailment_independence,
                )
            if not decision.allowed:
                # A citation-valid draft is still unusable without the claim
                # gate.  Replace it before it can reach the terminal step.
                answer = consultation_result.answer
                verification = GateOutcome("failed", decision.reason_code, {"accepted": 0})
        profile = graph_state["retrieval_profile"].relevance_profile
        boundary_profile = profile in DETERMINISTIC_BOUNDARY_PROFILES
        clarification_boundary = profile in CLARIFICATION_BOUNDARY_PROFILES
        is_advice = graph_state["intent"].name == "plan_advice" and not boundary_profile
        control_mode = str(graph_state.get("response_mode") or "")
        no_evidence_control = graph_state["consultation_draft"].mode == "no_evidence" and control_mode in {
            "clarify", "no_answer",
        }
        if no_evidence_control:
            action = "targeted_clarification" if control_mode == "clarify" else "no_answer_response"
            decision_action = action
            business_action = ""
            reason_code = str(graph_state.get("reason_code") or verification.reason_code)
        elif clarification_boundary:
            action = "targeted_clarification"
            decision_action = action
            business_action = ""
            reason_code = str(graph_state.get("reason_code") or verification.reason_code)
        else:
            action = "plan_advice" if is_advice else "knowledge_qa"
            decision_action = action
            business_action = "plan_advice" if is_advice else ""
            reason_code = verification.reason_code
        if consultation_result is not None and consultation_result.status.value == "pending_human_review":
            action = "human_review"
            decision_action = "human_review"
            business_action = ""
            reason_code = consultation_result.reason_code
        return {
            "citation_verification": verification,
            "consultation_result": consultation_result,
            "response_mode": ("pending_human_review" if consultation_result is not None and consultation_result.status.value == "pending_human_review" else "no_answer" if consultation_result is not None and consultation_result.status.value in {"safe_fallback", "no_evidence", "retrieval_unavailable"} else control_mode if no_evidence_control else ("clarify" if clarification_boundary else "answer")),
            "decision_action": ("no_answer_response" if consultation_result is not None and not consultation_result.risk_route.human_review_required and not consultation_result.status.value == "answered" else decision_action),
            "business_action": "" if consultation_result is not None and not consultation_result.risk_route.human_review_required and consultation_result.status.value != "answered" else business_action,
            "reason_code": (consultation_result.reason_code if consultation_result is not None and consultation_result.reason_code else reason_code),
            "steps": [ReActStep(
                thought="Give a grounded insurance answer only; do not collect PII or call quote/bind tools.",
                action=action, observation=answer,
                business_action=business_action,
                reason_code=reason_code,
            )],
        }

    def finalize(graph_state: AgentGraphState) -> dict[str, Any]:
        session = graph_state["session"]
        user = graph_state["user"]
        intent = graph_state["intent"]
        if graph_state.get("quote_effect_count", 0):
            session.last_intent = "quote" if session.active_process == "quote" else intent.name
        visible_steps = [
            step for step in graph_state.get("steps", [])
            if step.action not in {"intent_recognition", "knowledge_retrieval"}
            and not step.action.startswith("tool_call:")
            and str(step.observation or "").strip()
        ]
        fallback_steps: list[ReActStep] = []
        if not visible_steps:
            user_input = str(graph_state.get("user_input") or "")
            if "不同意" in user_input:
                message = "请说明对方不同意的是事故责任、金额、维修方案还是其他事项；在信息明确前先保留现场和沟通记录。"
            elif intent.name == "confirm":
                message = "当前没有可确认的待办操作；含糊的同意不会被视为下单或付款确认，请明确希望保留方案还是继续办理。"
            elif intent.name in {"deny", "cancel"}:
                message = "当前没有可直接取消或拒绝的已确认操作；请说明要保留、取消的是方案、报价还是订单，我不会据此发起付款或其他操作。"
            else:
                message = "当前信息不足，无法给出可靠结论或执行操作；请补充所指事项和希望处理的车险环节。"
            fallback_steps = [ReActStep(
                thought="Guarantee a non-empty conservative user response at the terminal boundary.",
                action="targeted_clarification", observation=message,
                reason_code="empty_response_fallback",
            )]
        session.trace.extend(agent._trace_payload(step) for step in graph_state.get("steps", []))
        recorder = current_recorder()
        if recorder:
            # Only facts known before the save are persisted. Persistence and
            # finalize outcomes remain available in the current detailed trace.
            persist_execution_trace(session, list(recorder.events))
        # This is the only normal terminal persistence point; order is contractual.
        try:
            agent.store.save(session)
        except Exception as exc:
            if recorder:
                recorder.record("persistence", node="state_save", status="error",
                                reason_code="state_save_failed", error_type=type(exc).__name__)
            raise
        if recorder:
            recorder.record("persistence", node="state_save", status="success", reason_code="state_save_succeeded")
        user.remember(session.slots)
        try:
            agent.user_store.save(user)
        except Exception as exc:
            if recorder:
                recorder.record("persistence", node="user_save", status="error",
                                reason_code="user_save_failed", error_type=type(exc).__name__)
            raise
        if recorder:
            recorder.record("persistence", node="user_save", status="success", reason_code="user_save_succeeded")
        return {
            "session": session, "user": user, "persisted": True,
            "steps": fallback_steps,
            **({
                "response_mode": "clarify", "decision_action": "targeted_clarification",
                "business_action": "", "reason_code": "empty_response_fallback",
            } if fallback_steps else {}),
        }

    builder.add_node("safety_gate", traced_node("safety_gate", safety_gate))
    builder.add_node("blocked_response", traced_node("blocked_response", blocked_response))
    builder.add_node("load_state", traced_node("load_state", load_state))
    builder.add_node("answerability_gate", traced_node("answerability_gate", answerability_gate))
    builder.add_node("answerability_response", traced_node("answerability_response", answerability_response))
    builder.add_node("parse_and_fill", traced_node("parse_and_fill", parse_and_fill))
    builder.add_node("classify_intent", traced_node("classify_intent", classify))
    builder.add_node("quote_decision", traced_node("quote_decision", quote_decision))
    builder.add_node("quote_effect", traced_node("quote_effect", quote_effect))
    builder.add_node("general_prepare", traced_node("general_prepare", general_prepare))
    builder.add_node("general_action", traced_node("general_action", general_action))
    builder.add_node("retrieve_knowledge", traced_node("retrieve_knowledge", retrieve_knowledge))
    builder.add_node("verify_retrieval", traced_node("verify_retrieval", verify_retrieval))
    builder.add_node("rule_clarification", traced_node("rule_clarification", rule_clarification))
    builder.add_node("generate_plan_advice", traced_node("generate_plan_advice", generate_plan_advice))
    builder.add_node("no_evidence_response", traced_node("no_evidence_response", no_evidence_response))
    builder.add_node("verify_citations", traced_node("verify_citations", verify_citations))
    builder.add_node("finalize", traced_node("finalize", finalize))

    builder.add_edge(START, "safety_gate")
    builder.add_conditional_edges("safety_gate", route_safety, {
        "blocked": "blocked_response",
        "load": "load_state",
    })
    builder.add_edge("blocked_response", END)
    builder.add_edge("load_state", "answerability_gate")
    builder.add_conditional_edges("answerability_gate", route_answerability, {
        "respond": "answerability_response",
        "continue": "parse_and_fill",
    })
    builder.add_edge("answerability_response", END)
    builder.add_edge("parse_and_fill", "classify_intent")
    builder.add_edge("classify_intent", "quote_decision")
    builder.add_conditional_edges("quote_decision", route_quote, {
        "quote": "quote_effect",
        "general": "general_prepare",
    })
    builder.add_conditional_edges("quote_effect", route_quote_effect, {
        "continue": "quote_effect",
        "finalize": "finalize",
    })
    builder.add_conditional_edges("general_prepare", route_general_prepare, {
        "advice": "retrieve_knowledge",
        "action": "general_action",
        "finalize": "finalize",
    })
    builder.add_edge("general_action", "finalize")
    builder.add_edge("retrieve_knowledge", "verify_retrieval")
    builder.add_conditional_edges("verify_retrieval", route_verified_retrieval, {
        "clarify": "rule_clarification",
        "generate": "generate_plan_advice",
        "no_evidence": "no_evidence_response",
    })
    builder.add_edge("rule_clarification", "finalize")
    builder.add_edge("generate_plan_advice", "verify_citations")
    builder.add_edge("no_evidence_response", "verify_citations")
    builder.add_edge("verify_citations", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile()


def _general_delta(
    session: Any,
    intent: IntentResult,
    steps: list[ReActStep],
) -> dict[str, Any]:
    return {
        "session": session,
        "intent": intent,
        "steps": steps,
    }
