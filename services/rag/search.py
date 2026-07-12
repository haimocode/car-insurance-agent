"""Search Milvus with BGE-M3 and rerank candidates with bge-reranker-v2-m3."""

from __future__ import annotations

import argparse
import os
import json

try:
    from .retriever import DEFAULT_COLLECTION, DEFAULT_EMBEDDING_MODEL, DEFAULT_RERANKER_MODEL, TwoStageRetriever
except ImportError:  # Direct CLI execution.
    from retriever import DEFAULT_COLLECTION, DEFAULT_EMBEDDING_MODEL, DEFAULT_RERANKER_MODEL, TwoStageRetriever


def search(args: argparse.Namespace) -> list[dict[str, object]]:
    retriever = TwoStageRetriever(
        milvus_host=args.milvus_host,
        milvus_port=args.milvus_port,
        collection=args.collection,
        embedding_model=args.model,
        reranker_model=args.reranker_model,
        search_ef=args.search_ef,
    )
    return retriever.retrieve(
        args.query,
        business_type=args.business_type,
        carrier=args.carrier,
        field_name=args.field_name,
        candidate_k=args.candidate_k,
        top_n=args.top_k,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search car insurance knowledge chunks in Milvus.")
    parser.add_argument("query", help="User or tool query text.")
    parser.add_argument("--business-type", default="quote", help="Metadata business_type filter.")
    parser.add_argument("--carrier", help="Carrier filter; common chunks are included automatically.")
    parser.add_argument("--field-name", help="Optional field_name filter.")
    parser.add_argument("--candidate-k", type=int, default=20, help="Milvus coarse-recall candidate count.")
    parser.add_argument("--top-k", type=int, default=5, help="Number of reranked chunks to return.")
    parser.add_argument("--search-ef", type=int, default=int(os.getenv("MILVUS_SEARCH_EF", "64")), help="HNSW online ef.")
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL), help="Embedding model name.")
    parser.add_argument("--reranker-model", default=os.getenv("RERANKER_MODEL", DEFAULT_RERANKER_MODEL), help="Cross-encoder reranker model name.")
    parser.add_argument("--collection", default=os.getenv("MILVUS_COLLECTION", DEFAULT_COLLECTION), help="Milvus collection name.")
    parser.add_argument("--milvus-host", default=os.getenv("MILVUS_HOST", "localhost"), help="Milvus host.")
    parser.add_argument("--milvus-port", default=os.getenv("MILVUS_PORT", "19530"), help="Milvus port.")
    return parser.parse_args()


def main() -> int:
    rows = search(parse_args())
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
