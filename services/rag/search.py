"""Search the v2 hybrid retrieval contract."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services.agent.agent_core.contracts import InvocationEnvelope
from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from services.rag.hybrid import HybridRetriever

def search(args: argparse.Namespace) -> list[dict[str, object]]:
    retriever = HybridRetriever()
    envelope = InvocationEnvelope.trusted(session_id="search", subject_id="search", tenant_id=args.tenant_id, carrier=args.carrier or "")
    context = DecisionContextAssembler()(envelope)
    rewrite = QueryRewriter().rewrite(args.query, context=context)
    request = build_retrieval_request(
        envelope, rewrite, context=context, business_type=args.business_type,
        corpus_version=args.corpus_version or retriever.corpus_version,
        manifest_version=args.manifest_version or retriever.manifest_version,
        deadline_ms=args.deadline_ms,
    )
    bundle = retriever.retrieve(request, candidate_k=args.candidate_k, top_n=args.top_k)
    return [{**dict(row), "citation": asdict(anchor)} for row, anchor in zip(bundle.evidence, bundle.citations)]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search car insurance knowledge chunks in Milvus.")
    parser.add_argument("query", help="User or tool query text.")
    parser.add_argument("--business-type", default="quote", help="Metadata business_type filter.")
    parser.add_argument("--carrier", help="Trusted carrier filter.")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--corpus-version", default=os.getenv("RAG_CORPUS_VERSION", ""))
    parser.add_argument("--manifest-version", default=os.getenv("RAG_CORPUS_MANIFEST_VERSION", ""))
    parser.add_argument("--candidate-k", type=int, default=20, help="Milvus coarse-recall candidate count.")
    parser.add_argument("--top-k", type=int, default=5, help="Number of reranked chunks to return.")
    parser.add_argument("--search-ef", type=int, default=int(os.getenv("MILVUS_SEARCH_EF", "64")), help="HNSW online ef.")
    parser.add_argument("--deadline-ms", type=int, default=None, help="Retrieval deadline override in milliseconds.")
    return parser.parse_args()


def main() -> int:
    rows = search(parse_args())
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
