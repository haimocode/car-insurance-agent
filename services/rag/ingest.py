"""Knowledge chunking and Milvus ingestion scaffold for insurance rules."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class KnowledgeChunk:
    text: str
    business_type: str
    carrier: str
    field_name: str
    source: str


def chunk_text(text: str, max_chars: int = 1200) -> Iterable[str]:
    """Approximate 300-500 token chunks with a conservative char window."""
    normalized = " ".join(text.split())
    for start in range(0, len(normalized), max_chars):
        yield normalized[start : start + max_chars]


def main() -> None:
    model_name = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
    collection = os.getenv("MILVUS_COLLECTION", "insurance_knowledge_chunks")
    print(f"Ready to embed chunks with {model_name} and write to Milvus collection {collection}.")
    print("Install requirements and connect Milvus before enabling the real ingestion path.")


if __name__ == "__main__":
    main()
