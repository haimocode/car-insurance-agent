"""Capacity benchmark and release gate for retrieval plus reranking."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any, Callable
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.contracts import InvocationEnvelope
from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from services.rag.hybrid import HybridRetriever


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(len(ordered) * ratio + 0.999999) - 1))
    return ordered[index]


def parse_concurrency(value: str) -> list[int]:
    try:
        levels = sorted({int(item.strip()) for item in value.split(",") if item.strip()})
    except ValueError as exc:
        raise argparse.ArgumentTypeError("concurrency must be comma-separated integers") from exc
    if not levels or any(level <= 0 for level in levels):
        raise argparse.ArgumentTypeError("concurrency levels must be positive")
    return levels


def failure_code(error: BaseException) -> str:
    value = f"{type(error).__name__}:{error}".lower()
    if "deadline" in value:
        return "deadline_exceeded"
    if "timeout" in value or isinstance(error, TimeoutError):
        return "timeout"
    if "bulkhead" in value:
        return "bulkhead_rejected"
    return "request_failed"


def benchmark_profile(
    runner: Callable[[str], Any],
    queries: list[str],
    *,
    runs: int,
    concurrency: int,
    slo_ms: float,
    max_error_rate: float,
    max_timeout_rate: float,
) -> dict[str, Any]:
    def invoke(index: int) -> tuple[float, str | None]:
        started = perf_counter()
        try:
            runner(queries[index % len(queries)])
            return (perf_counter() - started) * 1000, None
        except Exception as exc:  # the benchmark records adapter failures; it never hides them
            return (perf_counter() - started) * 1000, failure_code(exc)

    wall_started = perf_counter()
    rows: list[tuple[float, str | None]] = []
    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="rag-benchmark") as pool:
        futures = [pool.submit(invoke, index) for index in range(runs)]
        for future in as_completed(futures):
            rows.append(future.result())
    wall_seconds = max(perf_counter() - wall_started, 0.000001)

    durations = [duration for duration, _ in rows]
    failures = Counter(code for _, code in rows if code)
    error_count = sum(failures.values())
    timeout_count = failures["timeout"] + failures["deadline_exceeded"]
    error_rate = error_count / runs
    timeout_rate = timeout_count / runs
    p95_ms = percentile(durations, 0.95)
    return {
        "concurrency": concurrency,
        "requests": runs,
        "successes": runs - error_count,
        "failures": dict(sorted(failures.items())),
        "throughput_qps": round(runs / wall_seconds, 3),
        "p50_ms": round(median(durations), 2),
        "p95_ms": round(p95_ms, 2),
        "p99_ms": round(percentile(durations, 0.99), 2),
        "error_rate": round(error_rate, 6),
        "timeout_rate": round(timeout_rate, 6),
        "gate_met": (
            p95_ms <= slo_ms
            and error_rate <= max_error_rate
            and timeout_rate <= max_timeout_rate
        ),
    }


def hardware_record(label: str) -> dict[str, Any]:
    endpoint_host = urlparse(os.getenv("RERANKER_ENDPOINT", "")).hostname or ""
    return {
        "label": label,
        "os": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "logical_cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "accelerator": os.getenv("RAG_BENCHMARK_ACCELERATOR", "unspecified"),
        "runtime_mode": os.getenv("AGENT_RUNTIME_MODE", "production").strip().lower(),
        "reranker_mode": os.getenv("RERANKER_MODE", "").strip().lower(),
        "reranker_host": endpoint_host,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark warm retrieval/rerank latency, capacity, and failures.")
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--runs", type=int, default=100, help="Total requests at each concurrency level.")
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--top-n", type=int, default=5)
    parser.add_argument("--mode", choices=("cold", "warm", "both"), default="both")
    parser.add_argument("--concurrency", type=parse_concurrency, default=parse_concurrency("1,4,8"))
    parser.add_argument("--slo-ms", type=float, default=300.0)
    parser.add_argument("--max-error-rate", type=float, default=0.0)
    parser.add_argument("--max-timeout-rate", type=float, default=0.0)
    parser.add_argument("--hardware-label", default=os.getenv("RAG_BENCHMARK_HARDWARE_LABEL", ""))
    parser.add_argument("--release-gate", action="store_true", help="Require production remote reranker, hardware label, and concurrency 1/4/8.")
    args = parser.parse_args()
    if args.runs <= 0 or args.warmup < 0:
        parser.error("runs must be positive and warmup must be non-negative")
    if not 0 <= args.max_error_rate <= 1 or not 0 <= args.max_timeout_rate <= 1:
        parser.error("error and timeout rates must be between 0 and 1")

    queries = ["交强险调高", "三者险买多少合适", "报价缺少车型怎么办", "车船税为什么在报价里"]
    retriever = HybridRetriever()

    def run_query(query: str) -> Any:
        envelope = InvocationEnvelope.trusted(
            session_id="benchmark", subject_id="benchmark",
            tenant_id=os.getenv("AGENT_TENANT_ID", "benchmark"),
        )
        context = DecisionContextAssembler()(envelope)
        rewrite = QueryRewriter().rewrite(query, context=context)
        request = build_retrieval_request(
            envelope, rewrite, context=context,
            corpus_version=os.getenv("RAG_CORPUS_VERSION", "") or retriever.corpus_version,
            manifest_version=os.getenv("RAG_CORPUS_MANIFEST_VERSION", "") or retriever.manifest_version,
        )
        return retriever.retrieve(request, candidate_k=args.candidate_k, top_n=args.top_n)

    cold: dict[str, Any] | None = None
    if args.mode in {"cold", "both"}:
        started = perf_counter()
        try:
            run_query(queries[0])
            cold = {"latency_ms": round((perf_counter() - started) * 1000, 2), "failure": None}
        except Exception as exc:
            cold = {"latency_ms": round((perf_counter() - started) * 1000, 2), "failure": failure_code(exc)}
        cold["timings_ms"] = dict(retriever.last_timings_ms)
    if args.mode == "cold":
        print(json.dumps({"mode": "cold", "cold": cold, "hardware": hardware_record(args.hardware_label)}, ensure_ascii=False, indent=2))
        return 0 if cold and cold["failure"] is None else 2

    for index in range(args.warmup):
        try:
            run_query(queries[index % len(queries)])
        except Exception:
            pass

    profiles = [
        benchmark_profile(
            run_query, queries, runs=args.runs, concurrency=level, slo_ms=args.slo_ms,
            max_error_rate=args.max_error_rate, max_timeout_rate=args.max_timeout_rate,
        )
        for level in args.concurrency
    ]
    hardware = hardware_record(args.hardware_label)
    production_parity = (
        hardware["runtime_mode"] == "production"
        and hardware["reranker_mode"] == "remote"
        and bool(hardware["reranker_host"])
    )
    release_evidence_complete = (
        bool(args.hardware_label.strip())
        and {1, 4, 8}.issubset(set(args.concurrency))
        and production_parity
    )
    gate_met = all(profile["gate_met"] for profile in profiles)
    if args.release_gate:
        gate_met = gate_met and release_evidence_complete
    result = {
        "mode": args.mode,
        "warmup": args.warmup,
        "runs_per_concurrency": args.runs,
        "candidate_k": args.candidate_k,
        "top_n": args.top_n,
        "thresholds": {
            "p95_ms": args.slo_ms,
            "max_error_rate": args.max_error_rate,
            "max_timeout_rate": args.max_timeout_rate,
        },
        "hardware": hardware,
        "production_parity": production_parity,
        "release_evidence_complete": release_evidence_complete,
        "release_gate_requested": args.release_gate,
        "gate_met": gate_met,
        "cold": cold,
        "profiles": profiles,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if gate_met else 2


if __name__ == "__main__":
    raise SystemExit(main())
