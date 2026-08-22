"""Real, secret-free smoke for the v2 entailment and review adapters.

This runner intentionally performs network writes only when executed as a
script.  It never changes ``.env``: the primary DeepSeek settings are copied
to the claim-judge namespace in this process so a same-model *local smoke* can
be identified as ``non_independent``.  Stdout is one JSON object containing
only operational metadata, hashes/IDs and verification counts.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.contracts import digest
from services.agent.agent_core.integrations import DeepSeekClaimEntailment, RedisHumanReviewQueue


_SAFE_NAME = re.compile(r"^[A-Za-z0-9._:/-]{1,128}$")
_DETAIL_FIELDS = {
    "queue_id", "request_id_hash", "reason_code", "answer_hash", "evidence_ids",
    "tenant_id_hash", "subject_id_hash", "review_context_hashes", "expires_at",
    "status", "attempts", "lease_owner_hash", "lease_until", "decision_hash",
    "failure_reason_hash", "hmac_key_id", "record_hmac",
}


def _safe_name(value: Any, default: str = "unavailable") -> str:
    text = str(value or "")
    return text if _SAFE_NAME.fullmatch(text) else default


def _map_process_local_config() -> None:
    """Map existing settings without writing them or returning their values."""
    mapping = {
        "CLAIM_ENTAILMENT_PROVIDER": "LLM_PROVIDER",
        "CLAIM_ENTAILMENT_API_KEY": "DEEPSEEK_API_KEY",
        "CLAIM_ENTAILMENT_BASE_URL": "DEEPSEEK_BASE_URL",
        "CLAIM_ENTAILMENT_MODEL": "DEEPSEEK_MODEL",
        "CLAIM_ENTAILMENT_TIMEOUT_SECONDS": "LLM_TIMEOUT_SECONDS",
        "CLAIM_ENTAILMENT_ALLOWED_HOSTS": "DEEPSEEK_ALLOWED_HOSTS",
    }
    for target, source in mapping.items():
        value = os.getenv(source, "")
        if value:
            os.environ[target] = value
        else:
            os.environ.pop(target, None)
    os.environ["AGENT_RUNTIME_MODE"] = "local"
    os.environ["CLAIM_ENTAILMENT_MODE"] = "deepseek"
    os.environ["HUMAN_REVIEW_MODE"] = "redis"
    os.environ["HUMAN_REVIEW_NAMESPACE"] = os.getenv(
        "HUMAN_REVIEW_SMOKE_NAMESPACE", "agent:v2:human-review:smoke:v2",
    )


def _claim_smoke() -> tuple[dict[str, Any], tuple[str, ...]]:
    claim = "车险方案建议应先确认交强险合规。"
    evidence_text = "制定车险方案时，应先确认交强险合规，再按风险和预算选择商业险。"
    evidence_id = "smoke-evidence-v1"
    result: dict[str, Any] = {
        "status": "failed",
        "provider": _safe_name(os.getenv("CLAIM_ENTAILMENT_PROVIDER", "deepseek")),
        "model": _safe_name(os.getenv("CLAIM_ENTAILMENT_MODEL", "")),
        "latency_ms": 0.0,
        "schema_valid": False,
        "independence": "not_started",
        "citation_count": 1,
        "verification_count": 1,
    }
    try:
        judge = DeepSeekClaimEntailment.from_env(runtime_mode="local")
        verified = judge.verify(
            (claim,),
            ({"chunk_id": evidence_id, "text": evidence_text, "metadata": {"status": "effective"}},),
        )
        invocation = judge.last_invocation
        latency = invocation.get("latency_ms", 0.0)
        try:
            latency_number = float(latency)
        except (TypeError, ValueError):
            latency_number = 0.0
        result.update({
            "status": "passed" if (
                verified and invocation.get("attempted") is True
                and invocation.get("success") is True and invocation.get("schema_valid") is True
            ) else "failed",
            "provider": _safe_name(invocation.get("provider"), result["provider"]),
            "model": _safe_name(invocation.get("model"), result["model"]),
            "latency_ms": round(latency_number, 3) if math.isfinite(latency_number) and latency_number >= 0 else 0.0,
            "schema_valid": invocation.get("schema_valid") is True,
            "independence": judge.independence,
        })
    except Exception:
        result["status"] = "configuration_or_call_failed"
    return result, (claim, evidence_text, evidence_id)


def _redis_smoke(raw_claim_material: tuple[str, ...]) -> dict[str, Any]:
    request_id = "v2-external-smoke-v1"
    reason_code = "claim_entailment_smoke"
    answer_marker = "local smoke answer material"
    evidence_ids = [raw_claim_material[-1]]
    answer_hash = digest(answer_marker)
    payload = {
        "answer_hash": answer_hash,
        "evidence_ids": evidence_ids,
        "tenant_id_hash": digest("smoke-tenant"),
        "subject_id_hash": digest("smoke-subject"),
        "review_context_hashes": {"trace_id": digest("smoke-trace")},
    }
    output: dict[str, Any] = {
        "status": "failed", "queue_id": "", "detail_ttl_seconds": 0,
        "dedupe_ttl_seconds": 0, "status_ttl_seconds": 0,
        "replay_same_queue_id": False, "pending_member_present": False,
        "pending_score_matches_expiry": False, "payload_raw_free": False,
    }
    try:
        queue = RedisHumanReviewQueue.from_env()
        first = queue.enqueue(request_id=request_id, reason_code=reason_code, payload=payload)
        second = queue.enqueue(request_id=request_id, reason_code=reason_code, payload=payload)

        identity = "|".join((request_id, reason_code, answer_hash, *sorted(evidence_ids)))
        fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        detail_key = f"{queue.namespace}:detail:{first}"
        dedupe_key = f"{queue.namespace}:dedupe:{fingerprint}"
        status_key = f"{queue.namespace}:status:{first}"
        pending_key = f"{queue.namespace}:pending"
        detail = queue.client.hgetall(detail_key)
        detail_ttl = int(queue.client.ttl(detail_key))
        dedupe_ttl = int(queue.client.ttl(dedupe_key))
        status_ttl = int(queue.client.ttl(status_key))
        pending_score = queue.client.zscore(pending_key, first)
        expires_at = int(detail.get("expires_at", 0)) if isinstance(detail, dict) else 0
        serialized = json.dumps(detail, ensure_ascii=False, sort_keys=True)
        raw_values = (*raw_claim_material[:-1], answer_marker, "smoke-tenant", "smoke-subject", "smoke-trace")
        raw_free = set(detail) == _DETAIL_FIELDS and not any(value in serialized for value in raw_values)
        score_matches = pending_score is not None and int(float(pending_score)) == expires_at
        ttls = (detail_ttl, dedupe_ttl, status_ttl)
        ttl_valid = all(0 < value <= queue.ttl_seconds for value in ttls) and max(ttls) - min(ttls) <= 2
        replay_same = first == second
        output.update({
            "status": "passed" if replay_same and ttl_valid and score_matches and raw_free else "failed",
            "queue_id": first,
            "detail_ttl_seconds": detail_ttl,
            "dedupe_ttl_seconds": dedupe_ttl,
            "status_ttl_seconds": status_ttl,
            "replay_same_queue_id": replay_same,
            "pending_member_present": pending_score is not None,
            "pending_score_matches_expiry": score_matches,
            "payload_raw_free": raw_free,
        })
    except Exception:
        output["status"] = "configuration_or_call_failed"
    return output


def main() -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    _map_process_local_config()
    claim_result, raw_claim_material = _claim_smoke()
    redis_result = _redis_smoke(raw_claim_material)
    report = {
        "schema_version": 1,
        "status": "passed" if claim_result["status"] == redis_result["status"] == "passed" else "failed",
        "claim_entailment": claim_result,
        "human_review_queue": redis_result,
    }
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
