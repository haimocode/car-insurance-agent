"""Invocation-scoped, PII-free execution trace recording."""

from __future__ import annotations

import math
import re
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from .contracts import GateOutcome, CitationAnchor, digest


EXECUTION_TRACE_SCHEMA_VERSION = 6
MAX_PERSISTED_TRACE_GROUPS = 12
ADVICE_SCHEMA_FAILURE_CODES = frozenset({
    "payload_type", "keys", "answer_type", "answer_length", "energy_type_type",
    "energy_type_mismatch", "citations_type", "citations_count", "citations_unknown",
    "citations_duplicate", "unsafe_answer", "new_energy_context", "claims_boundary",
})
INTENT_SCHEMA_FAILURE_CODES = frozenset({
    "intent_payload_type", "intent_keys", "intent_name_type", "intent_name_value",
    "intent_confidence_type", "intent_confidence_range", "intent_secondary_type",
    "intent_secondary_item_type", "intent_secondary_item_value", "intent_entities_type",
    "intent_entity_key", "intent_entity_value_type", "intent_energy_type_value",
    "intent_confirmation_type", "intent_reason_type", "intent_reason_length",
})
LLM_SCHEMA_FAILURE_CODES = ADVICE_SCHEMA_FAILURE_CODES | INTENT_SCHEMA_FAILURE_CODES
ALLOWED_EVENTS = frozenset({
    "run_start", "run_success", "run_error", "node_start", "node_success",
    "node_error", "route", "verification", "persistence", "decision", "llm_invocation", "subspan",
})
ALLOWED_STATUSES = frozenset({
    "started", "success", "blocked", "error", "passed", "degraded", "failed", "skipped",
})
_current_recorder: ContextVar["ExecutionTraceRecorder | None"] = ContextVar("agent_execution_recorder", default=None)
_SAFE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,79}$")
_SAFE_REASON = re.compile(r"^[a-z][a-z0-9_:-]{0,95}$")
_SAFE_TRACE_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _schema_failure_code_allowed(node: str, code: str) -> bool:
    if node == "intent_llm":
        return code in INTENT_SCHEMA_FAILURE_CODES
    if node == "generation_llm":
        return code in ADVICE_SCHEMA_FAILURE_CODES
    if node == "entailment_llm":
        return bool(re.fullmatch(r"[a-z0-9_:-]{1,96}", code))
    return False


def _duration(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 3) if math.isfinite(number) and number >= 0 else None


@dataclass
class ExecutionTraceRecorder:
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    events: list[dict[str, Any]] = field(default_factory=list)
    steps: list[Any] = field(default_factory=list)
    _sequence: int = 0

    def record(
        self,
        event: str,
        *,
        node: str = "",
        status: str = "",
        reason_code: str = "",
        route: str = "",
        duration_ms: float | None = None,
        error_type: str = "",
        verification: GateOutcome | None = None,
        citation_refs: list[CitationAnchor] | None = None,
        response_mode: str = "",
        citation_policy: str = "",
        persist_policy: str = "",
        allows_business_action: bool | None = None,
        attempted: bool | None = None,
        success: bool | None = None,
        schema_valid: bool | None = None,
        provider: str = "",
        model: str = "",
        fallback_reason: str = "",
        schema_failure_code: str = "",
        component: str = "",
        independence: str = "",
        attempt: int | None = None,
        fingerprint: str = "",
    ) -> dict[str, Any]:
        self._sequence += 1
        item: dict[str, Any] = {
            "schema_version": EXECUTION_TRACE_SCHEMA_VERSION,
            "trace_id": self.trace_id,
            "sequence": self._sequence,
            "event": event if event in ALLOWED_EVENTS else "verification",
            "occurred_at": datetime.now(UTC).isoformat(),
        }
        try:
            from opentelemetry import trace as otel_trace

            span_context = otel_trace.get_current_span().get_span_context()
        except Exception:  # Observability must never block the business path.
            span_context = None
        if span_context is not None and getattr(span_context, "is_valid", False):
            item["otel"] = {
                "trace_id": f"{span_context.trace_id:032x}",
                "span_id": f"{span_context.span_id:016x}",
            }
        if node:
            item["node"] = str(node)[:80]
        if status in ALLOWED_STATUSES:
            item["status"] = status
        if reason_code:
            item["reason_code"] = str(reason_code)[:96]
        if route:
            item["route"] = str(route)[:80]
        clean_duration = _duration(duration_ms)
        if clean_duration is not None:
            item["duration_ms"] = clean_duration
        if error_type:
            item["error_type"] = str(error_type)[:64]
        if verification is not None:
            item["verification"] = verification.to_dict()
        if citation_refs:
            item["evidence_ids"] = [str(ref.evidence_id) for ref in citation_refs[:20] if getattr(ref, "evidence_id", "")]
        if component:
            item["component"] = str(component)[:80]
        if independence in {"independent", "non_independent", "legacy_bool", "missing", "unknown"}:
            item["independence"] = independence
        if isinstance(attempt, int) and 1 <= attempt <= 2:
            item["attempt"] = attempt
        if fingerprint:
            item["fingerprint"] = digest(fingerprint)
        for key, value, allowed in (
            ("response_mode", response_mode, {"answer", "clarify", "safe_refusal", "no_answer", "pending_human_review"}),
            ("citation_policy", citation_policy, {"none", "optional_safety", "required"}),
            ("persist_policy", persist_policy, {"none", "existing_only", "allowed"}),
        ):
            if value in allowed:
                item[key] = value
        for key, value in (
            ("allows_business_action", allows_business_action), ("attempted", attempted),
            ("success", success), ("schema_valid", schema_valid),
        ):
            if isinstance(value, bool):
                item[key] = value
        for key, value in (("provider", provider), ("model", model), ("fallback_reason", fallback_reason)):
            if value:
                item[key] = str(value)[:96]
        if _schema_failure_code_allowed(node, schema_failure_code):
            item["schema_failure_code"] = schema_failure_code
        self.events.append(item)
        return item

    def capture_steps(self, values: Any) -> None:
        if isinstance(values, list):
            self.steps.extend(values)

    def bind(self) -> Token:
        return _current_recorder.set(self)

    @staticmethod
    def reset(token: Token) -> None:
        _current_recorder.reset(token)


def current_recorder() -> ExecutionTraceRecorder | None:
    return _current_recorder.get()


def sanitize_execution_trace(payload: Any) -> list[dict[str, Any]]:
    """Accept v1-v4/future payloads but retain only complete safe trace groups."""
    if not isinstance(payload, list):
        return []
    groups: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for raw in payload:
        if not isinstance(raw, dict):
            continue
        trace_id = str(raw.get("trace_id") or "")
        event = str(raw.get("event") or "")
        if not _SAFE_TRACE_ID.fullmatch(trace_id) or event not in ALLOWED_EVENTS:
            continue
        try:
            sequence = int(raw.get("sequence"))
        except (TypeError, ValueError):
            continue
        if sequence < 1:
            continue
        item: dict[str, Any] = {
            "schema_version": EXECUTION_TRACE_SCHEMA_VERSION,
            "trace_id": trace_id,
            "sequence": sequence,
            "event": event,
        }
        occurred_at = raw.get("occurred_at")
        if isinstance(occurred_at, str) and 10 <= len(occurred_at) <= 48:
            item["occurred_at"] = occurred_at
        otel = raw.get("otel")
        if isinstance(otel, dict):
            otel_trace_id = str(otel.get("trace_id") or "")
            otel_span_id = str(otel.get("span_id") or "")
            if re.fullmatch(r"[0-9a-f]{32}", otel_trace_id) and re.fullmatch(r"[0-9a-f]{16}", otel_span_id):
                item["otel"] = {"trace_id": otel_trace_id, "span_id": otel_span_id}
        for key, limit in (("node", 80), ("route", 80)):
            value = raw.get(key)
            if isinstance(value, str) and value and _SAFE_NAME.fullmatch(value):
                item[key] = value[:limit]
        reason_code = raw.get("reason_code")
        if isinstance(reason_code, str) and _SAFE_REASON.fullmatch(reason_code):
            item["reason_code"] = reason_code
        error_type = raw.get("error_type")
        if isinstance(error_type, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,63}", error_type):
            item["error_type"] = error_type
        status = raw.get("status")
        if status in ALLOWED_STATUSES:
            item["status"] = status
        duration = _duration(raw.get("duration_ms"))
        if duration is not None:
            item["duration_ms"] = duration
        raw_verification = raw.get("verification")
        if isinstance(raw_verification, dict):
            try:
                verification = GateOutcome(
                    status=raw_verification.get("status"),
                    reason_code=raw_verification.get("reason_code"),
                    details=raw_verification.get("details") if isinstance(raw_verification.get("details"), dict) else {},
                    rejected_reason_counts=(
                        raw_verification.get("rejected_reason_counts")
                        if isinstance(raw_verification.get("rejected_reason_counts"), dict) else {}
                    ),
                )
            except (TypeError, ValueError):
                pass
            else:
                item["verification"] = verification.to_dict()
        raw_ids = raw.get("evidence_ids")
        if isinstance(raw_ids, list):
            ids = [str(value) for value in raw_ids[:20] if re.fullmatch(r"[A-Fa-f0-9]{16,128}", str(value))]
            if ids:
                item["evidence_ids"] = ids
        for key in ("component",):
            value = raw.get(key)
            if isinstance(value, str) and value:
                item[key] = value[:80]
        if raw.get("independence") in {"independent", "non_independent", "legacy_bool", "missing", "unknown"}:
            item["independence"] = raw["independence"]
        attempt = raw.get("attempt")
        if isinstance(attempt, int) and 1 <= attempt <= 2:
            item["attempt"] = attempt
        fingerprint = raw.get("fingerprint")
        if isinstance(fingerprint, str) and fingerprint:
            item["fingerprint"] = digest(fingerprint)
        for key, allowed in (
            ("response_mode", {"answer", "clarify", "safe_refusal", "no_answer", "pending_human_review"}),
            ("citation_policy", {"none", "optional_safety", "required"}),
            ("persist_policy", {"none", "existing_only", "allowed"}),
        ):
            if raw.get(key) in allowed:
                item[key] = raw[key]
        for key in ("allows_business_action", "attempted", "success", "schema_valid"):
            if isinstance(raw.get(key), bool):
                item[key] = raw[key]
        for key in ("provider", "model", "fallback_reason"):
            value = raw.get(key)
            if isinstance(value, str) and value and len(value) <= 96:
                item[key] = value
        schema_failure_code = raw.get("schema_failure_code")
        if _schema_failure_code_allowed(str(item.get("node") or ""), str(schema_failure_code or "")):
            item["schema_failure_code"] = schema_failure_code
        if trace_id not in groups:
            groups[trace_id] = []
            order.append(trace_id)
        groups[trace_id].append(item)
    retained: list[dict[str, Any]] = []
    for trace_id in order[-MAX_PERSISTED_TRACE_GROUPS:]:
        events = sorted(groups[trace_id], key=lambda item: item["sequence"])
        if events and events[0]["event"] == "run_start":
            retained.extend(events)
    return retained


def merge_trace_groups(history: Any, current_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sanitize_execution_trace([*sanitize_execution_trace(history), *current_events])


def started_timer() -> float:
    return perf_counter()


def elapsed_ms(start: float) -> float:
    return (perf_counter() - start) * 1000
