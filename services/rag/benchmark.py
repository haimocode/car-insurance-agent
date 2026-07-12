"""Warm-path benchmark for the retrieval + rerank SLO."""

from __future__ import annotations

import argparse
import json
from statistics import median
from time import perf_counter

try:
    from .retriever import TwoStageRetriever
except ImportError:
    from retriever import TwoStageRetriever


def percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(len(ordered) * ratio + 0.999999) - 1))
    return ordered[index]


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark warm Milvus retrieval plus BGE rerank.")
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--top-n", type=int, default=5)
    args = parser.parse_args()
    queries = ["交强险调高", "三者险买多少合适", "报价缺少车型怎么办", "车船税为什么在报价里"]
    retriever = TwoStageRetriever()

    for index in range(args.warmup):
        retriever.retrieve(queries[index % len(queries)], candidate_k=args.candidate_k, top_n=args.top_n)
    durations: list[float] = []
    for index in range(args.runs):
        start = perf_counter()
        retriever.retrieve(queries[index % len(queries)], candidate_k=args.candidate_k, top_n=args.top_n)
        durations.append((perf_counter() - start) * 1000)

    result = {
        "warmup": args.warmup,
        "runs": args.runs,
        "candidate_k": args.candidate_k,
        "top_n": args.top_n,
        "p50_ms": round(median(durations), 2),
        "p95_ms": round(percentile(durations, 0.95), 2),
        "p99_ms": round(percentile(durations, 0.99), 2),
        "slo_ms": 300,
        "slo_met": percentile(durations, 0.95) <= 300,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["slo_met"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
