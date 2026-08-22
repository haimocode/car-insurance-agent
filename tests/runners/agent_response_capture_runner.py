"""Capture real Agent turns with in-memory state and zero external side effects.

The runner calls ``AutoInsuranceReActAgent.run_detailed``. Retrieval and the
configured advice LLM may be real, while every business tool is replaced by a
contract-compatible recorder. Frozen output is atomically replaced after each
turn so an interrupted 341-turn run can resume safely.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from services.agent.agent_core.execution_trace import ADVICE_SCHEMA_FAILURE_CODES, INTENT_SCHEMA_FAILURE_CODES
from services.agent.agent_core.llm import DeepSeekClient
from services.agent.agent_core.react_agent import AutoInsuranceReActAgent
from services.agent.agent_core.state import SessionState, UserProfile
from services.rag.hybrid import (
    HybridRetriever,
)
from services.rag.retrieval_profile import (
    AGENT_RAG_CANDIDATE_K,
    AGENT_RAG_TOP_N,
    RAG_QUERY_POLICY_VERSION,
    RAG_RELEVANCE_POLICY_VERSION,
)
from tests.runners.response_eval_runner import ZeroSideEffectMockTools


def retrieval_focus_enabled() -> bool:
    return os.getenv("RAG_QUERY_FOCUS_V1", "0").strip().lower() in {"1", "true", "yes", "on"}


ROOT = Path(__file__).resolve().parents[2]
CITATION = re.compile(r"#([A-Za-z0-9_.:-]+)")


class MemoryStateStore:
    backend = "memory"

    def __init__(self) -> None:
        self.states: dict[str, SessionState] = {}
        self.access_log: list[str] = []

    @staticmethod
    def key(session_id: str, user_id: str = "") -> str:
        return f"{user_id}:{session_id}" if user_id else session_id

    def load(self, session_id: str, user_id: str = "") -> SessionState:
        key = self.key(session_id, user_id)
        self.access_log.append(key)
        return copy.deepcopy(self.states.get(key, SessionState(session_id=session_id, user_id=user_id)))

    def save(self, state: SessionState) -> None:
        key = self.key(state.session_id, state.user_id)
        self.access_log.append(key)
        self.states[key] = copy.deepcopy(state)


class MemoryUserStore:
    backend = "memory"

    def __init__(self) -> None:
        self.users: dict[str, UserProfile] = {}
        self.access_log: list[str] = []

    def load(self, user_id: str) -> UserProfile:
        self.access_log.append(user_id)
        return copy.deepcopy(self.users.get(user_id, UserProfile(user_id=user_id)))

    def save(self, profile: UserProfile) -> None:
        self.access_log.append(profile.user_id)
        self.users[profile.user_id] = copy.deepcopy(profile)


class DisabledLLM:
    enabled = False

    def complete_json(self, system_prompt: str, user_prompt: str) -> None:
        return None


LLM_CONTRACT_VERSION = "deepseek-business-json-v2"
_SAFE_EVIDENCE_KEYS = {
    "attempted", "success", "provider", "model", "base_host", "latency_ms",
    "parsed", "schema_valid", "fallback_reason", "http_status", "attempt_count",
    "retry_count", "prompt_tokens", "completion_tokens", "total_tokens",
    "request_id", "response_model", "schema_failure_code",
}


def load_project_environment(dotenv_path: Path = ROOT / ".env") -> bool:
    """Load project configuration at runner entry, never at module import.

    ``override=False`` intentionally preserves process values, including an
    explicitly empty value, so CI/production injection always wins over .env.
    """
    from dotenv import load_dotenv

    return bool(load_dotenv(dotenv_path=dotenv_path, override=False))


def classify_llm_layer(events: list[dict[str, Any]]) -> str:
    invocations = [event for event in events if event.get("event") == "llm_invocation"]
    if not invocations:
        return "deterministic_only"
    real = [
        event for event in invocations
        if event.get("attempted") is True and event.get("success") is True
        and event.get("schema_valid") is True
    ]
    if len(real) == len(invocations):
        return "configured_real"
    if real:
        return "partial_real_fallback"
    return "deterministic_fallback"


def sanitize_llm_evidence(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    result = {key: raw[key] for key in _SAFE_EVIDENCE_KEYS if key in raw and key != "schema_failure_code"}
    fallback_reason = raw.get("fallback_reason")
    allowed_codes = (
        INTENT_SCHEMA_FAILURE_CODES if fallback_reason == "intent_schema_invalid"
        else ADVICE_SCHEMA_FAILURE_CODES if fallback_reason == "advice_schema_invalid"
        else frozenset()
    )
    if raw.get("schema_failure_code") in allowed_codes:
        result["schema_failure_code"] = raw["schema_failure_code"]
    return result


def validate_preflight_payload(payload: Any) -> bool:
    return (
        isinstance(payload, dict)
        and set(payload) == {"intent", "confidence", "entities", "requires_confirmation"}
        and payload.get("intent") == "knowledge_qa"
        and isinstance(payload.get("confidence"), (int, float))
        and not isinstance(payload.get("confidence"), bool)
        and 0 <= float(payload["confidence"]) <= 1
        and payload.get("entities") == {}
        and payload.get("requires_confirmation") is False
    )


def run_llm_preflight(client: Any) -> dict[str, Any]:
    payload = client.complete_json(
        "Return exactly one strict JSON object for the supplied intent-classification contract.",
        json.dumps({
            "contract": {
                "intent": "knowledge_qa", "confidence": 0.99,
                "entities": {}, "requires_confirmation": False,
            },
            "instruction": "Return the contract object only.",
        }, separators=(",", ":")),
    )
    valid = validate_preflight_payload(payload)
    raw = getattr(client, "last_invocation", None)
    if isinstance(raw, dict):
        raw["schema_valid"] = valid
        if not valid:
            raw["fallback_reason"] = raw.get("fallback_reason") or "preflight_schema_invalid"
    evidence = sanitize_llm_evidence(raw)
    evidence["contract_version"] = LLM_CONTRACT_VERSION
    evidence["passed"] = bool(
        evidence.get("attempted") is True and evidence.get("success") is True and valid
    )
    return evidence


def require_llm_preflight(client: Any) -> dict[str, Any]:
    evidence = run_llm_preflight(client)
    if not evidence.get("passed"):
        raise RuntimeError(f"llm_preflight_failed:{evidence.get('fallback_reason') or 'unknown'}")
    return evidence


def effective_timeout_seconds(client: Any) -> float:
    """Return the validated effective timeout as a stable JSON number."""
    value = getattr(getattr(client, "config", None), "timeout_seconds", 0.0)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(number, 3) if math.isfinite(number) and number > 0 else 0.0


def validate_resume_binding(
    prior: dict[str, Any], expected: dict[str, Any], *, require_real_llm: bool,
    legacy: dict[str, Any],
) -> None:
    prior_binding = prior.get("run_binding")
    if isinstance(prior_binding, dict):
        if prior_binding != expected:
            raise ValueError("resume_manifest_binding_mismatch")
        return
    if require_real_llm or any(prior.get(key) != value for key, value in legacy.items()):
        raise ValueError("resume_manifest_binding_mismatch")


def ensure_new_output_policy(output: Path, manifest: Path, *, resume: bool) -> None:
    if resume:
        if output.exists() and not manifest.exists():
            raise FileNotFoundError("resume_manifest_required_for_existing_output")
        return
    if output.exists():
        raise FileExistsError("capture_output_exists_use_resume_or_new_path")
    if manifest.exists():
        raise FileExistsError("capture_manifest_exists_use_resume_or_new_path")


def completed_resume_cases(
    turns: list[dict[str, Any]], frozen: list[dict[str, Any]], *, require_real_llm: bool,
) -> set[str]:
    expected_by_case: dict[str, set[int]] = {}
    for turn in turns:
        expected_by_case.setdefault(str(turn["case_id"]), set()).add(int(turn["turn_index"]))
    frozen_by_case: dict[str, set[int]] = {}
    ineligible: set[str] = set()
    for row in frozen:
        case_id = str(row.get("case_id"))
        frozen_by_case.setdefault(case_id, set()).add(int(row.get("turn_index", 0)))
        if row.get("llm_layer") not in {"configured_real", "deterministic_only"}:
            ineligible.add(case_id)
    return {
        case_id for case_id, expected in expected_by_case.items()
        if frozen_by_case.get(case_id) == expected
        and (not require_real_llm or case_id not in ineligible)
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_collection_binding(
    retriever: HybridRetriever, corpus_manifest_path: Path,
) -> dict[str, Any]:
    """Resolve and validate the live collection identity before capture."""
    manifest = json.loads(corpus_manifest_path.read_text(encoding="utf-8"))
    expected_collection = str(manifest.get("collection_name") or "")
    if not expected_collection or retriever.collection != expected_collection:
        raise ValueError("collection_manifest_mismatch")
    from pymilvus import Collection, connections

    connections.connect(
        alias="default", host=retriever.milvus_host, port=retriever.milvus_port,
    )
    collection = Collection(retriever.collection)
    collection.load()
    fields = []
    vector_dimension = None
    for field in collection.schema.fields:
        params = dict(getattr(field, "params", {}) or {})
        fields.append({
            "name": str(field.name), "dtype": str(field.dtype),
            "primary": bool(getattr(field, "is_primary", False)), "params": params,
        })
        if str(field.name) == "embedding":
            raw_dimension = params.get("dim")
            if isinstance(raw_dimension, int) and not isinstance(raw_dimension, bool):
                vector_dimension = raw_dimension
    entity_count = int(collection.num_entities)
    if entity_count != int(manifest.get("chunk_count", -1)):
        raise ValueError("collection_entity_count_mismatch")
    configured_dimension = int(os.getenv("EMBEDDING_DIM", "1024"))
    if vector_dimension != configured_dimension:
        raise ValueError("collection_vector_dimension_mismatch")
    schema_payload = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {
        "schema_version": 2,
        "collection": retriever.collection,
        "entity_count": entity_count,
        "vector_dimension": vector_dimension,
        "collection_schema_sha256": hashlib.sha256(schema_payload.encode("utf-8")).hexdigest(),
        "corpus_version": str(manifest.get("corpus_version") or ""),
        "chunk_manifest_sha256": str(manifest.get("chunk_manifest_sha256") or ""),
        "corpus_manifest_sha256": sha256(corpus_manifest_path),
        "embedding_model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
        "reranker_model": os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
        "search_ef": retriever.search_ef,
    }


def atomic_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Windows Defender/indexers may briefly hold the destination after the
        # previous checkpoint. Retry the atomic swap without weakening the
        # same-directory durability guarantee.
        for attempt in range(10):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.1 * (attempt + 1))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def selected_turns_binding(
    turns: list[dict[str, Any]], *, source_sha256: str, split: str, limit: int | None,
) -> dict[str, Any]:
    identities = [str(turn.get("turn_id") or "") for turn in turns]
    encoded = json.dumps(identities, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return {
        "turns_source_sha256": source_sha256,
        "selected_turn_ids_sha256": hashlib.sha256(encoded).hexdigest(),
        "selected_turn_ids": identities,
        "split": split,
        "limit": limit,
        "turns_expected": len(turns),
    }


def aggregate_llm(rows: list[dict[str, Any]]) -> dict[str, Any]:
    details = [
        detail for row in rows for detail in row.get("llm_invocations", [])
        if isinstance(detail, dict)
    ]
    layers: dict[str, int] = {}
    for row in rows:
        layer = str(row.get("llm_layer") or "unknown")
        layers[layer] = layers.get(layer, 0) + 1
    return {
        "turn_layers": layers,
        "invocations": len(details),
        "attempts": sum(int(item.get("attempt_count") or 0) for item in details),
        "successes": sum(item.get("success") is True for item in details),
        "failures": sum(item.get("attempted") is True and item.get("success") is not True for item in details),
        "retries": sum(int(item.get("retry_count") or 0) for item in details),
        "prompt_tokens": sum(int(item.get("prompt_tokens") or 0) for item in details),
        "completion_tokens": sum(int(item.get("completion_tokens") or 0) for item in details),
        "total_tokens": sum(int(item.get("total_tokens") or 0) for item in details),
    }


def _nonnegative_attempts(value: Any) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, parsed)


def client_history_attempts(clients: tuple[Any, ...] | list[Any]) -> int:
    """Count current-process calls once even when two roles share a client."""
    seen: set[int] = set()
    total = 0
    for client in clients:
        if id(client) in seen:
            continue
        seen.add(id(client))
        total += sum(
            _nonnegative_attempts(item.get("attempt_count"))
            for item in getattr(client, "invocation_history", [])
            if isinstance(item, dict)
        )
    return total


def resume_attempt_baseline(prior: dict[str, Any], raw_frozen: list[dict[str, Any]]) -> int:
    """Restore all external-call cost, including partial cases later replayed.

    ``output_turn_attempts`` prevents retained frozen rows from being added to
    the cumulative total twice. The delta covers an output row atomically
    written just before a crash but not yet reflected in the manifest.
    """
    raw_turn_attempts = _nonnegative_attempts(aggregate_llm(raw_frozen).get("attempts"))
    budget = prior.get("llm_attempt_budget") if isinstance(prior, dict) else None
    if isinstance(budget, dict) and "attempts_consumed" in budget:
        consumed = _nonnegative_attempts(budget.get("attempts_consumed"))
        accounted_output = _nonnegative_attempts(budget.get("output_turn_attempts"))
        return consumed + max(0, raw_turn_attempts - accounted_output)
    # Legacy manifests had only turn aggregates plus a separately recorded
    # preflight. Count both once when establishing the first cumulative base.
    preflight = prior.get("llm_preflight") if isinstance(prior, dict) else None
    preflight_attempts = _nonnegative_attempts(
        preflight.get("attempt_count") if isinstance(preflight, dict) else 0
    )
    return raw_turn_attempts + preflight_attempts


def _client_history_offsets(agent: Any) -> tuple[list[Any], dict[int, int]]:
    clients: list[Any] = []
    offsets: dict[int, int] = {}
    for client in (getattr(agent, "intent_llm", None), getattr(agent, "advice_llm", None)):
        history = getattr(client, "invocation_history", None)
        if isinstance(history, list) and id(client) not in offsets:
            clients.append(client)
            offsets[id(client)] = len(history)
    return clients, offsets


def _new_client_evidence(clients: list[Any], offsets: dict[int, int]) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for client in clients:
        history = getattr(client, "invocation_history", [])
        details.extend(
            sanitized for item in history[offsets[id(client)]:]
            if (sanitized := sanitize_llm_evidence(item))
        )
    return details


def validate_turn_llm_alignment(
    execution_trace: list[dict[str, Any]], llm_invocations: list[dict[str, Any]],
) -> None:
    trace_count = sum(
        event.get("event") == "llm_invocation" for event in execution_trace if isinstance(event, dict)
    )
    if trace_count != len(llm_invocations):
        raise RuntimeError("turn_llm_invocation_count_mismatch")


def state_summary(state: SessionState) -> dict[str, Any]:
    return {
        "node": str(state.node), "last_intent": state.last_intent,
        "missing_fields": sorted(state.missing_fields), "pending_action": state.pending_action,
        "active_process": state.active_process, "quote_stage": state.quote_stage,
        "slot_keys": sorted(state.slots), "state_revision": state.state_revision,
    }


def state_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(set(before) | set(after)) if before.get(key) != after.get(key)
    }


def visible_step(steps: list[Any]) -> Any | None:
    hidden = {"intent_recognition", "knowledge_retrieval"}
    return next((step for step in reversed(steps) if step.action not in hidden and not step.action.startswith("tool_call:")), None)


def capture_turn(
    agent: AutoInsuranceReActAgent, store: MemoryStateStore, users: MemoryUserStore,
    tools: ZeroSideEffectMockTools, turn: dict[str, Any], *, llm_mode: str,
) -> dict[str, Any]:
    user_id, session_id = str(turn["user_id"]), str(turn["session_id"])
    initial = turn.get("initial_state") if isinstance(turn.get("initial_state"), dict) else {}
    if int(turn["turn_index"]) == 1 and isinstance(initial.get("slots"), dict):
        seeded = SessionState(session_id=session_id, user_id=user_id, slots=dict(initial["slots"]))
        store.states[store.key(session_id, user_id)] = seeded
    before = state_summary(store.load(session_id, user_id))
    state_start, user_start, tool_start = len(store.access_log), len(users.access_log), len(tools.calls)
    llm_clients, llm_offsets = _client_history_offsets(agent)
    started = time.perf_counter()
    result = agent.run_detailed(session_id, str(turn["user_input"]), user_id)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 3)
    after = state_summary(store.load(session_id, user_id))
    step = visible_step(result.steps)
    answer = "" if step is None else str(step.observation)
    evidence_refs = [
        ref for event in result.execution_trace for ref in event.get("evidence_refs", [])
        if isinstance(ref, dict)
    ]
    evidence_ids = list(dict.fromkeys(str(ref.get("chunk_id")) for ref in evidence_refs if ref.get("chunk_id")))
    citations = CITATION.findall(answer)
    actions = [step.action for step in result.steps]
    business_action = result.business_action
    response_mode = result.response_mode
    turn_tool_calls = tools.calls[tool_start:]
    accessed_state = store.access_log[state_start:]
    accessed_users = users.access_log[user_start:]
    expected_key = store.key(session_id, user_id)
    llm_layer = classify_llm_layer(result.execution_trace)
    llm_invocations = _new_client_evidence(llm_clients, llm_offsets)
    validate_turn_llm_alignment(result.execution_trace, llm_invocations)
    return {
        "schema_version": 1, "case_id": turn["case_id"], "turn_id": turn["turn_id"],
        "turn_index": turn["turn_index"], "split": turn["split"], "user_id": user_id,
        "session_id": session_id, "status": result.status, "error_type": result.error_type,
        "response": answer, "response_mode": response_mode, "business_action": business_action,
        "decision_action": result.decision_action, "reason_code": result.reason_code,
        "citation_ids": citations, "retrieved_evidence_ids": evidence_ids,
        "verification_evidence": [event for event in result.execution_trace if event.get("event") == "verification"],
        "tool_calls": turn_tool_calls, "external_side_effect": any(row.get("external_side_effect") for row in turn_tool_calls),
        "confirmed": any(action == "confirm" for action in actions),
        "state_before": before, "state_after": after, "state_diff": state_diff(before, after),
        "isolation_evidence": {
            "expected_state_key": expected_key, "accessed_state_keys": sorted(set(accessed_state)),
            "accessed_user_ids": sorted(set(accessed_users)),
            "cross_session_access": any(key != expected_key for key in accessed_state),
        },
        "trace_id": result.trace_id, "execution_trace": result.execution_trace,
        "latency_ms": elapsed_ms,
        "llm_layer": llm_layer,
        "llm_invocations": llm_invocations,
        "business_tools_layer": "zero_side_effect_recording_fake",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_turns_v1.jsonl")
    parser.add_argument("--output", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_responses_v1.jsonl")
    parser.add_argument("--manifest", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_responses_manifest.json")
    parser.add_argument("--split", choices=("dev", "frozen_holdout", "all"), default="dev")
    parser.add_argument("--llm-mode", choices=("configured", "disabled"), default="configured")
    parser.add_argument("--require-real-llm", action="store_true")
    parser.add_argument("--max-llm-attempts", type=int, default=1000)
    parser.add_argument("--collection", required=True, help="Explicit immutable Milvus collection; no default is allowed.")
    parser.add_argument(
        "--corpus-manifest", type=Path,
        default=ROOT / "knowledge-base/manifests/corpus-v500.json",
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    # This is intentionally an entry-point action. Importing this runner must
    # never mutate the process environment.
    load_project_environment(ROOT / ".env")
    if args.require_real_llm and args.llm_mode != "configured":
        raise ValueError("require_real_llm_requires_configured_mode")
    if args.max_llm_attempts < 1:
        raise ValueError("invalid_max_llm_attempts")
    ensure_new_output_policy(args.output, args.manifest, resume=args.resume)
    turns = read_jsonl(args.turns)
    if args.split != "all":
        turns = [turn for turn in turns if turn["split"] == args.split]
    if args.limit is not None:
        turns = turns[:max(0, args.limit)]
    turns_hash = sha256(args.turns)
    turn_binding = selected_turns_binding(
        turns, source_sha256=turns_hash, split=args.split, limit=args.limit,
    )
    intent_llm: Any
    advice_llm: Any
    if args.llm_mode == "configured":
        intent_llm = DeepSeekClient()
        advice_llm = AutoInsuranceReActAgent._default_advice_llm()
        intent_llm.validate_config(strict=True)
        advice_llm.validate_config(strict=True)
    else:
        intent_llm = DisabledLLM()
        advice_llm = DisabledLLM()
    retriever = HybridRetriever(collection=args.collection)
    collection_binding = resolve_collection_binding(retriever, args.corpus_manifest)
    config = getattr(intent_llm, "config", None)
    run_binding = {
        "turn_selection": turn_binding,
        "collection_binding": collection_binding,
        "llm_mode": args.llm_mode,
        "require_real_llm": args.require_real_llm,
        "provider": str(getattr(config, "provider", "disabled")),
        "model": str(getattr(config, "model", "disabled")),
        "base_host": str(getattr(config, "safe_base_host", "")),
        "intent_llm_timeout_seconds": effective_timeout_seconds(intent_llm),
        "advice_llm_timeout_seconds": effective_timeout_seconds(advice_llm),
        "llm_contract_version": LLM_CONTRACT_VERSION,
        "rag_query_policy_version": RAG_QUERY_POLICY_VERSION,
        "rag_relevance_policy_version": RAG_RELEVANCE_POLICY_VERSION,
        "rag_candidate_k": AGENT_RAG_CANDIDATE_K,
        "rag_top_n": AGENT_RAG_TOP_N,
        "retrieval_focus_v2": False,
        "max_llm_attempts": args.max_llm_attempts,
    }
    prior: dict[str, Any] = {}
    if args.resume and args.manifest.is_file():
        prior = json.loads(args.manifest.read_text(encoding="utf-8"))
        validate_resume_binding(
            prior, run_binding, require_real_llm=args.require_real_llm,
            legacy={
                "collection": args.collection, "turns_source_sha256": turns_hash,
                "collection_binding": collection_binding,
            },
        )
    raw_frozen = read_jsonl(args.output) if args.resume and args.output.is_file() else []
    historical_attempts = resume_attempt_baseline(prior, raw_frozen) if args.resume else 0
    frozen = raw_frozen
    selected_turn_ids = set(turn_binding["selected_turn_ids"])
    if any(str(row.get("turn_id") or "") not in selected_turn_ids for row in frozen):
        raise ValueError("resume_output_binding_mismatch")
    # Resume only at a case boundary. A partial multi-turn case cannot be
    # resumed from a redacted state summary, so discard its frozen prefix and
    # replay that synthetic case from turn one.
    completed_cases = completed_resume_cases(
        turns, frozen, require_real_llm=args.require_real_llm,
    )
    frozen = [row for row in frozen if str(row.get("case_id")) in completed_cases]
    if args.resume and args.output.is_file():
        atomic_jsonl(args.output, frozen)
    store, users, tools = MemoryStateStore(), MemoryUserStore(), ZeroSideEffectMockTools()
    preflight: dict[str, Any] = {
        "contract_version": LLM_CONTRACT_VERSION,
        "passed": args.llm_mode == "disabled",
        "status": "skipped_disabled" if args.llm_mode == "disabled" else "pending",
    }
    preflight_reservations = 0
    preflight_history_credit = 0

    def current_process_attempts() -> int:
        history_attempts = client_history_attempts((intent_llm, advice_llm))
        # A persisted preflight reservation is the charge. If the corresponding
        # request reached the client history, credit that one history entry so
        # the same external call is not counted twice.
        return preflight_reservations + max(0, history_attempts - preflight_history_credit)

    def attempts_consumed() -> int:
        return historical_attempts + current_process_attempts()

    def manifest_payload(status: str) -> dict[str, Any]:
        turn_aggregate = aggregate_llm(frozen)
        current_attempts = current_process_attempts()
        consumed = historical_attempts + current_attempts
        return {
            "schema_version": 2, "status": status,
            "split": args.split, "llm_layer": args.llm_mode,
            "business_tools_layer": "zero_side_effect_recording_fake",
            "turns_expected": len(turns), "turns_captured": len(frozen),
            "turns_source_sha256": turns_hash, "collection": args.collection,
            "collection_binding": collection_binding, "run_binding": run_binding,
            "llm_preflight": preflight, "llm_aggregate": turn_aggregate,
            "llm_attempt_budget": {
                "limit": args.max_llm_attempts,
                "attempts_consumed": consumed,
                "remaining": max(0, args.max_llm_attempts - consumed),
                "historical_attempts": historical_attempts,
                "current_process_attempts": current_attempts,
                "output_turn_attempts": _nonnegative_attempts(turn_aggregate.get("attempts")),
                "preflight_reservations": preflight_reservations,
                "preflight_included": True,
                "discarded_partial_attempts_preserved": True,
            },
            "frozen_outputs_sha256": sha256(args.output) if args.output.is_file() else None,
            "semantic_labels_status": "not_evaluated_by_capture_runner",
            "judge_status": "agent_judged_incomplete",
        }

    if args.llm_mode == "configured":
        if args.max_llm_attempts - attempts_consumed() < 1:
            preflight.update({"passed": False, "status": "skipped_budget_exhausted"})
            atomic_json(args.manifest, manifest_payload("llm_attempt_budget_exhausted"))
            return 4
        # Reserve and persist before the external call. This is deliberately
        # conservative: even a crash after the request but before its result is
        # recorded cannot restore the consumed budget on resume.
        preflight_reservations += 1
        preflight["status"] = "reserved"
        atomic_json(args.manifest, manifest_payload("preflight_reserved"))
        history_before_preflight = client_history_attempts((intent_llm, advice_llm))
        try:
            # Preflight is deliberately executed by the same intent client and
            # therefore uses the exact timeout captured in the run binding.
            preflight = require_llm_preflight(intent_llm)
        except RuntimeError:
            preflight = sanitize_llm_evidence(getattr(intent_llm, "last_invocation", None))
            history_after_preflight = client_history_attempts((intent_llm, advice_llm))
            preflight_history_credit += min(
                preflight_reservations,
                max(0, history_after_preflight - history_before_preflight),
            )
            preflight.update({
                "contract_version": LLM_CONTRACT_VERSION, "passed": False, "status": "failed",
            })
            atomic_json(args.manifest, manifest_payload("preflight_failed"))
            raise RuntimeError(f"llm_preflight_failed:{preflight.get('fallback_reason') or 'unknown'}")
        history_after_preflight = client_history_attempts((intent_llm, advice_llm))
        preflight_history_credit += min(
            preflight_reservations,
            max(0, history_after_preflight - history_before_preflight),
        )
        preflight["status"] = "passed"
    atomic_json(args.manifest, manifest_payload("capture_started"))
    agent = AutoInsuranceReActAgent(
        store=store, user_store=users, tools=tools, retriever=retriever,
        advice_llm=advice_llm, intent_llm=intent_llm,
    )
    for turn in turns:
        if str(turn["case_id"]) in completed_cases:
            continue
        attempts_used = attempts_consumed()
        # A normal answer can invoke intent + generation. Reserve both before
        # entering the graph so the shared budget cannot be silently exceeded.
        if args.llm_mode == "configured" and args.max_llm_attempts - attempts_used < 2:
            atomic_json(args.manifest, manifest_payload("llm_attempt_budget_exhausted"))
            return 4
        row = capture_turn(agent, store, users, tools, turn, llm_mode=args.llm_mode)
        frozen.append(row)
        atomic_jsonl(args.output, frozen)
        if args.require_real_llm and row["llm_layer"] in {
            "partial_real_fallback", "deterministic_fallback",
        }:
            payload = manifest_payload("llm_gate_failed")
            atomic_json(args.manifest, payload)
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 3
        atomic_json(args.manifest, manifest_payload("capture_in_progress"))
    payload = manifest_payload("capture_complete" if len(frozen) == len(turns) else "incomplete")
    atomic_json(args.manifest, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["status"] == "capture_complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
