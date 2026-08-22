"""Chunk knowledge-base documents, embed with BGE-M3, and write to Milvus.

The default mode is a safe dry run: it scans documents, creates semantic chunks,
validates metadata, and writes JSONL artifacts without loading the embedding
model or touching Milvus. Use ``--write`` when Milvus is running.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


DEFAULT_COLLECTION = "insurance_knowledge_chunks"
DEFAULT_MODEL = "BAAI/bge-m3"
DEFAULT_SOURCE_DIRS = (
    "quote-rules",
    "product-requirements",
    "carrier-fields",
    "failure-reasons",
    "faq",
    "plan-templates",
    "regulations",
    "industry-standards",
    "consumer-protection",
    "claims-and-liability",
)

PII_PATTERNS = {
    "id_no": re.compile(r"\b[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx]\b"),
    "mobile": re.compile(r"\b1[3-9]\d{9}\b"),
    "vin": re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b"),
    "plate_no": re.compile(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{5,6}"),
}


@dataclass(frozen=True)
class KnowledgeDocument:
    path: Path
    metadata: dict[str, Any]
    body: str
    raw: str


@dataclass
class KnowledgeChunk:
    id: str
    text: str
    token_count: int
    source_path: str
    chunk_index: int
    metadata: dict[str, Any] = field(default_factory=dict)
    pii_warnings: list[str] = field(default_factory=list)

    def milvus_row(self, embedding: list[float]) -> dict[str, Any]:
        # V2 intentionally does not preserve the legacy collection schema.
        # Every authorization and corpus gate is materialized as a scalar so
        # Milvus can enforce it before returning any document.
        metadata_json = dict(self.metadata)
        metadata_json["chunk_index"] = self.chunk_index
        return {
            "id": self.id,
            "embedding": embedding,
            "text": self.text,
            "knowledge_type": stringify_meta(self.metadata.get("knowledge_type", "")),
            "business_type": stringify_meta(self.metadata.get("business_type", "")),
            "tenant_id": stringify_meta(self.metadata.get("tenant_id", "")),
            "subject_id": stringify_meta(self.metadata.get("subject_id", "")),
            "vehicle_ref": stringify_meta(self.metadata.get("vehicle_ref", "")),
            "scope": stringify_meta(self.metadata.get("scope", "")),
            "carrier": stringify_meta(self.metadata.get("carrier", "")),
            "corpus_version": stringify_meta(self.metadata.get("corpus_version", "")),
            "manifest_version": stringify_meta(self.metadata.get("manifest_version", "")),
            "status": stringify_meta(self.metadata.get("status", "unapproved")),
            "chunk_index": self.chunk_index,
            "field_name": stringify_meta(self.metadata.get("field_name", "")),
            "priority": stringify_meta(self.metadata.get("priority", "")),
            "scenario": stringify_meta(self.metadata.get("scenario", "")),
            "related_tool": stringify_meta(self.metadata.get("related_tool", "")),
            "risk_code": stringify_meta(self.metadata.get("risk_code", "")),
            "kind_code": stringify_meta(self.metadata.get("kind_code", "")),
            "normalized_failure_code": stringify_meta(self.metadata.get("normalized_failure_code", "")),
            "effective_from": stringify_meta(self.metadata.get("effective_from", "")),
            "source": stringify_meta(self.metadata.get("source", "")),
            "source_path": self.source_path,
            "metadata_json": json.dumps(metadata_json, ensure_ascii=False, sort_keys=True, allow_nan=False),
            "updated_at": int(time.time()),
        }


def stringify_meta(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return ",".join(str(item) for item in value)
    return str(value)


def parse_front_matter(raw: str) -> tuple[dict[str, Any], str]:
    if not raw.startswith("---"):
        return {}, raw

    lines = raw.splitlines()
    if len(lines) < 3:
        return {}, raw

    end_index = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end_index = index
            break

    if end_index is None:
        return {}, raw

    metadata = parse_simple_yaml(lines[1:end_index])
    body = "\n".join(lines[end_index + 1 :]).strip()
    return metadata, body


def parse_simple_yaml(lines: list[str]) -> dict[str, Any]:
    """Parse the small YAML subset used by the knowledge docs."""
    metadata: dict[str, Any] = {}
    current_list_key: str | None = None

    for raw_line in lines:
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue

        stripped = line.strip()
        if current_list_key and stripped.startswith("- "):
            metadata.setdefault(current_list_key, []).append(clean_scalar(stripped[2:]))
            continue

        current_list_key = None
        if ":" not in line:
            continue

        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            metadata[key] = []
            current_list_key = key
        else:
            metadata[key] = clean_scalar(value)

    return metadata


def clean_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def discover_documents(root: Path, source_dirs: Iterable[str]) -> list[Path]:
    paths: list[Path] = []
    for source_dir in source_dirs:
        base = root / source_dir
        if not base.exists():
            continue
        for pattern in ("*.md", "*.json", "*.jsonl"):
            paths.extend(base.rglob(pattern))
    return sorted(path for path in paths if "generated" not in path.parts)


def read_document(path: Path) -> KnowledgeDocument:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".md":
        metadata, body = parse_front_matter(raw)
        return KnowledgeDocument(path=path, metadata=metadata, body=body, raw=raw)
    return KnowledgeDocument(path=path, metadata=infer_metadata_from_path(path), body=raw, raw=raw)


def infer_metadata_from_path(path: Path) -> dict[str, Any]:
    parts = [part.lower() for part in path.parts]
    metadata: dict[str, Any] = {
        "source": path.name,
        "version": "unknown",
        "sensitivity": "redacted",
    }
    if "quote-rules" in parts:
        metadata["knowledge_type"] = "quote_rule"
        metadata["business_type"] = "quote"
    elif "product-requirements" in parts:
        metadata["knowledge_type"] = "product_requirement"
        metadata["business_type"] = "quote"
    elif "carrier-fields" in parts:
        metadata["knowledge_type"] = "carrier_field"
        metadata["business_type"] = "quote"
    elif "failure-reasons" in parts:
        metadata["knowledge_type"] = "failure_reason"
        metadata["business_type"] = "quote"
    elif "faq" in parts:
        metadata["knowledge_type"] = "faq"
        metadata["business_type"] = "quote"
    elif "regulations" in parts:
        metadata["knowledge_type"] = "regulation"
        metadata["business_type"] = "quote"
    elif "industry-standards" in parts:
        metadata["knowledge_type"] = "industry_standard"
        metadata["business_type"] = "quote"
    elif "consumer-protection" in parts:
        metadata["knowledge_type"] = "consumer_protection"
        metadata["business_type"] = "quote"
    elif "claims-and-liability" in parts:
        metadata["knowledge_type"] = "claims_liability"
        metadata["business_type"] = "quote"

    metadata["carrier"] = infer_carrier(path)
    metadata["field_name"] = infer_field_name(path)
    return metadata


def infer_carrier(path: Path) -> str:
    parts = path.parts
    lowered = [part.lower() for part in parts]
    if "carriers" in lowered:
        index = lowered.index("carriers")
        if index + 1 < len(parts):
            return parts[index + 1].upper()
    if "common" in lowered:
        return "common"
    return "common"


def infer_field_name(path: Path) -> str:
    stem = path.stem.lower()
    mapping = {
        "quote-request-initial-rules": "quote_request",
        "quote-flow-and-failure-rules": "quote_flow",
        "quote-response-fields": "quote_response",
        "car-insurance-product-requirements": "product_requirements",
        "product-plan-templates.initial": "plan_template",
        "ext-sale-company-products.initial": "extSaleList",
        "car-insurance-faq": "faq",
    }
    return mapping.get(stem, stem.replace("-", "_"))


def split_markdown_units(body: str) -> list[tuple[str, str]]:
    units: list[tuple[str, str]] = []
    current_heading = "正文"
    current_lines: list[str] = []

    for line in body.splitlines():
        if line.startswith("#"):
            if current_lines:
                units.append((current_heading, "\n".join(current_lines).strip()))
                current_lines = []
            current_heading = line.lstrip("#").strip() or current_heading
        else:
            current_lines.append(line)

    if current_lines:
        units.append((current_heading, "\n".join(current_lines).strip()))
    return [(heading, text) for heading, text in units if text]


def json_units(raw: str, path: Path) -> list[tuple[str, str, dict[str, Any]]]:
    if path.suffix.lower() == ".jsonl":
        units = []
        for line_no, line in enumerate(raw.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                units.append((f"jsonl_line_{line_no}", line.strip(), {"json_line": line_no}))
                continue
            body = item
            if isinstance(item, dict) and isinstance(item.get("metadata"), dict):
                body = {key: value for key, value in item.items() if key != "metadata"}
            units.append((f"jsonl_line_{line_no}", json.dumps(body, ensure_ascii=False, sort_keys=True), flatten_json_metadata(item)))
        return units

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return [("json_raw", raw, {})]

    if isinstance(parsed, list):
        return [
            (f"json_item_{index}", json.dumps(item, ensure_ascii=False, sort_keys=True), flatten_json_metadata(item))
            for index, item in enumerate(parsed)
        ]

    if isinstance(parsed, dict):
        base_meta = flatten_json_metadata(parsed.get("metadata", parsed))
        units: list[tuple[str, str, dict[str, Any]]] = []
        for key, value in parsed.items():
            if isinstance(value, list):
                for index, item in enumerate(value):
                    meta = base_meta | flatten_json_metadata(item)
                    units.append((f"{key}_{index}", json.dumps(item, ensure_ascii=False, sort_keys=True), meta))
            elif isinstance(value, dict) and key != "metadata":
                meta = base_meta | flatten_json_metadata(value)
                units.append((key, json.dumps(value, ensure_ascii=False, sort_keys=True), meta))
        if units:
            return units
        return [("json_object", json.dumps(parsed, ensure_ascii=False, sort_keys=True), base_meta)]

    return [("json_value", json.dumps(parsed, ensure_ascii=False), {})]


def flatten_json_metadata(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    metadata = value.get("metadata", value)
    if not isinstance(metadata, dict):
        return {}

    allowed = {
        "knowledge_type",
        "business_type",
        "carrier",
        "company_id",
        "field_name",
        "source",
        "version",
        "priority",
        "scenario",
        "related_tool",
        "sensitivity",
        "effective_from",
        "risk_code",
        "kind_code",
        "normalized_failure_code",
        "source_id",
        "publisher",
        "document_no",
        "official_url",
        "published_at",
        "effective_to",
        "status",
        "jurisdiction",
        "retrieved_at",
        "reviewer",
    }
    return {key: metadata[key] for key in allowed if key in metadata}


def token_count(text: str) -> int:
    # Chinese characters are counted individually; latin/number runs count as one token.
    return len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_./:-]+|[^\s]", text))


def split_oversized_text(text: str, max_tokens: int) -> list[str]:
    sentences = re.split(r"(?<=[。！？.!?])\s+|\n{2,}", text)
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0

    for sentence in [item.strip() for item in sentences if item.strip()]:
        sentence_tokens = token_count(sentence)
        if sentence_tokens > max_tokens:
            words = re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9_./:-]+|[^\s]", sentence)
            for start in range(0, len(words), max_tokens):
                chunks.append("".join(words[start : start + max_tokens]))
            continue
        if current and current_tokens + sentence_tokens > max_tokens:
            chunks.append("\n\n".join(current))
            current = []
            current_tokens = 0
        current.append(sentence)
        current_tokens += sentence_tokens

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def build_chunks(
    document: KnowledgeDocument,
    root: Path,
    min_tokens: int,
    max_tokens: int,
) -> list[KnowledgeChunk]:
    if document.path.suffix.lower() == ".md":
        raw_units = [(heading, text, {}) for heading, text in split_markdown_units(document.body)]
    else:
        raw_units = json_units(document.raw, document.path)

    # JSON/JSONL records are curated semantic units. Merging adjacent records
    # makes qrels unstable and can combine unrelated provisions, so each record
    # owns its chunk identity (oversized records are still split safely).
    if document.path.suffix.lower() in {".json", ".jsonl"}:
        chunks: list[KnowledgeChunk] = []
        for heading, text, unit_meta in raw_units:
            unit_text = f"## {heading}\n\n{text}".strip()
            parts = split_oversized_text(unit_text, max_tokens) if token_count(unit_text) > max_tokens else [unit_text]
            for part in parts:
                # An oversized one-line JSON value can cause the heading and
                # body to be split separately. A heading-only fragment has no
                # retrievable knowledge and must not enter the corpus.
                if re.fullmatch(r"##\s+[^\r\n]+", part.strip()):
                    continue
                meta = document.metadata | unit_meta | {"section": heading}
                chunks.extend(create_chunk_records(part, document, root, len(chunks), meta))
        return chunks

    pending: list[str] = []
    pending_meta: dict[str, Any] = {}
    chunks: list[KnowledgeChunk] = []

    def flush(extra_meta: dict[str, Any] | None = None) -> None:
        nonlocal pending, pending_meta
        if not pending:
            return
        text = "\n\n".join(pending).strip()
        meta = document.metadata | pending_meta | (extra_meta or {})
        chunks.extend(create_chunk_records(text, document, root, len(chunks), meta))
        pending = []
        pending_meta = {}

    for heading, text, unit_meta in raw_units:
        unit_text = f"## {heading}\n\n{text}".strip()
        unit_tokens = token_count(unit_text)
        pending_tokens = token_count("\n\n".join(pending))

        if unit_tokens > max_tokens:
            flush()
            for split_part in split_oversized_text(unit_text, max_tokens):
                meta = document.metadata | unit_meta | {"section": heading}
                chunks.extend(create_chunk_records(split_part, document, root, len(chunks), meta))
            continue

        if pending and pending_tokens + unit_tokens > max_tokens:
            flush()

        pending.append(unit_text)
        pending_meta = pending_meta | unit_meta | {"section": heading}

    flush()
    return chunks


def create_chunk_records(
    text: str,
    document: KnowledgeDocument,
    root: Path,
    start_index: int,
    metadata: dict[str, Any],
) -> list[KnowledgeChunk]:
    source_path = document.path.relative_to(root).as_posix()
    # IDs must not depend on whether --knowledge-root was relative or absolute.
    chunk_id = make_chunk_id(Path(source_path), text)
    return [
        KnowledgeChunk(
            id=chunk_id,
            text=text,
            token_count=token_count(text),
            source_path=source_path,
            chunk_index=start_index,
            metadata=normalize_metadata(metadata, document.path),
            pii_warnings=scan_pii(text),
        )
    ]


def normalize_metadata(metadata: dict[str, Any], path: Path) -> dict[str, Any]:
    inferred = infer_metadata_from_path(path)
    normalized = inferred | {key: value for key, value in metadata.items() if value not in (None, "", [])}
    if "company_id" in normalized and "carrier" not in normalized:
        normalized["carrier"] = normalized["company_id"]
    normalized.setdefault("business_type", "quote")
    normalized.setdefault("carrier", infer_carrier(path))
    normalized.setdefault("field_name", infer_field_name(path))
    normalized.setdefault("source", path.name)
    normalized.setdefault("version", "unknown")
    normalized.setdefault("sensitivity", "redacted")
    # Approval is fail-closed. Only explicitly curated effective/draft values
    # survive normalization; absent or unknown values cannot become retrievable.
    status = str(normalized.get("status") or "").strip().lower()
    normalized["status"] = status if status in {"effective", "draft"} else "unapproved"
    return normalized


def make_chunk_id(path: Path, text: str) -> str:
    digest = hashlib.sha256(f"{path.as_posix()}\n{text}".encode("utf-8")).hexdigest()[:24]
    return f"kb_{digest}"


def scan_pii(text: str) -> list[str]:
    return [name for name, pattern in PII_PATTERNS.items() if pattern.search(text)]


def validate_chunks(chunks: list[KnowledgeChunk], min_tokens: int, max_tokens: int) -> dict[str, Any]:
    required_meta = (
        "knowledge_type", "business_type", "carrier", "field_name", "source", "version",
        "tenant_id", "subject_id", "vehicle_ref", "scope", "corpus_version", "manifest_version",
        "status",
    )
    missing_meta = [
        {"id": chunk.id, "source_path": chunk.source_path, "missing": [key for key in required_meta if not chunk.metadata.get(key)]}
        for chunk in chunks
    ]
    missing_meta = [item for item in missing_meta if item["missing"]]
    short_chunks = [
        {"id": chunk.id, "source_path": chunk.source_path, "token_count": chunk.token_count}
        for chunk in chunks
        if chunk.token_count < min_tokens
    ]
    oversized_chunks = [
        {"id": chunk.id, "source_path": chunk.source_path, "token_count": chunk.token_count}
        for chunk in chunks
        if chunk.token_count > max_tokens
    ]
    pii_warnings = [
        {"id": chunk.id, "source_path": chunk.source_path, "warnings": chunk.pii_warnings}
        for chunk in chunks
        if chunk.pii_warnings
    ]
    distribution: dict[str, int] = {}
    for chunk in chunks:
        key = "|".join(
            [
                stringify_meta(chunk.metadata.get("knowledge_type", "")),
                stringify_meta(chunk.metadata.get("carrier", "")),
                stringify_meta(chunk.metadata.get("field_name", "")),
            ]
        )
        distribution[key] = distribution.get(key, 0) + 1
    return {
        "chunk_count": len(chunks),
        "missing_metadata": missing_meta,
        "short_chunks": short_chunks,
        "oversized_chunks": oversized_chunks,
        "pii_warnings": pii_warnings,
        "distribution": dict(sorted(distribution.items())),
    }


def write_jsonl(chunks: list[KnowledgeChunk], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as file:
        for chunk in chunks:
            file.write(json.dumps(asdict(chunk), ensure_ascii=False, sort_keys=True) + "\n")


def connect_milvus(host: str, port: str, collection_name: str, dimension: int, hnsw_m: int, hnsw_ef_construction: int):
    from pymilvus import Collection, CollectionSchema, DataType, FieldSchema, connections, utility

    connections.connect(alias="default", host=host, port=port)

    if utility.has_collection(collection_name):
        collection = Collection(collection_name)
        validate_collection(collection, dimension)
        return collection

    fields = [
        FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=64),
        FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=dimension),
        FieldSchema(name="text", dtype=DataType.VARCHAR, max_length=8192),
        FieldSchema(name="knowledge_type", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="business_type", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="tenant_id", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="subject_id", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="vehicle_ref", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="scope", dtype=DataType.VARCHAR, max_length=32),
        FieldSchema(name="carrier", dtype=DataType.VARCHAR, max_length=64),
        FieldSchema(name="corpus_version", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="manifest_version", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="status", dtype=DataType.VARCHAR, max_length=32),
        FieldSchema(name="chunk_index", dtype=DataType.INT64),
        FieldSchema(name="field_name", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="priority", dtype=DataType.VARCHAR, max_length=32),
        FieldSchema(name="scenario", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="related_tool", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="risk_code", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="kind_code", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="normalized_failure_code", dtype=DataType.VARCHAR, max_length=128),
        FieldSchema(name="effective_from", dtype=DataType.VARCHAR, max_length=32),
        FieldSchema(name="source", dtype=DataType.VARCHAR, max_length=512),
        FieldSchema(name="source_path", dtype=DataType.VARCHAR, max_length=512),
        FieldSchema(name="metadata_json", dtype=DataType.VARCHAR, max_length=8192),
        FieldSchema(name="updated_at", dtype=DataType.INT64),
    ]
    schema = CollectionSchema(fields=fields, description="Car insurance AI assistant knowledge chunks")
    collection = Collection(name=collection_name, schema=schema)
    collection.create_index(
        field_name="embedding",
        index_params={
            "index_type": "HNSW",
            "metric_type": "COSINE",
            "params": {"M": hnsw_m, "efConstruction": hnsw_ef_construction},
        },
    )
    return collection


def validate_collection(collection: Any, expected_dimension: int) -> None:
    expected_fields = {
        "id",
        "embedding",
        "text",
        "knowledge_type",
        "business_type",
        "tenant_id",
        "subject_id",
        "vehicle_ref",
        "scope",
        "carrier",
        "corpus_version",
        "manifest_version",
        "status",
        "chunk_index",
        "field_name",
        "priority",
        "scenario",
        "related_tool",
        "risk_code",
        "kind_code",
        "normalized_failure_code",
        "effective_from",
        "source",
        "source_path",
        "metadata_json",
        "updated_at",
    }
    fields = {field.name: field for field in collection.schema.fields}
    missing = sorted(expected_fields - set(fields))
    if missing:
        raise RuntimeError(
            f"Milvus collection {collection.name} schema is missing fields {missing}. "
            "Drop/recreate it or ingest into a new collection."
        )
    embedding_field = fields["embedding"]
    dimension = int(embedding_field.params.get("dim", 0))
    if dimension != expected_dimension:
        raise RuntimeError(
            f"Milvus collection {collection.name} embedding dim is {dimension}, expected {expected_dimension}."
        )


def embed_texts(texts: list[str], model_name: str, batch_size: int) -> list[list[float]]:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name)
    embeddings = model.encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=True,
    )
    return [embedding.tolist() for embedding in embeddings]


def write_to_milvus(chunks: list[KnowledgeChunk], args: argparse.Namespace) -> None:
    if not chunks:
        return
    embeddings = embed_texts([chunk.text for chunk in chunks], args.model, args.batch_size)
    dimension = len(embeddings[0])
    collection = connect_milvus(
        host=args.milvus_host,
        port=args.milvus_port,
        collection_name=args.collection,
        dimension=dimension,
        hnsw_m=args.hnsw_m,
        hnsw_ef_construction=args.hnsw_ef_construction,
    )

    rows = [chunk.milvus_row(embedding) for chunk, embedding in zip(chunks, embeddings)]
    for start in range(0, len(rows), args.batch_size):
        collection.upsert(rows[start : start + args.batch_size])
    collection.flush()
    collection.load()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build BGE-M3/Milvus knowledge chunks for car insurance agent.")
    parser.add_argument("--knowledge-root", default="knowledge-base", help="Knowledge-base root directory.")
    parser.add_argument("--source-dir", action="append", dest="source_dirs", help="Source subdirectory to scan. Can repeat.")
    parser.add_argument("--output", default="knowledge-base/generated/chunks.jsonl", help="Dry-run chunk JSONL output path.")
    parser.add_argument("--min-tokens", type=int, default=300, help="Target minimum chunk token count.")
    parser.add_argument("--max-tokens", type=int, default=500, help="Target maximum chunk token count.")
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL), help="SentenceTransformer model name.")
    parser.add_argument("--collection", default=os.getenv("MILVUS_COLLECTION", DEFAULT_COLLECTION), help="Milvus collection name.")
    parser.add_argument("--milvus-host", default=os.getenv("MILVUS_HOST", "localhost"), help="Milvus host.")
    parser.add_argument("--milvus-port", default=os.getenv("MILVUS_PORT", "19530"), help="Milvus port.")
    parser.add_argument("--batch-size", type=int, default=int(os.getenv("RAG_BATCH_SIZE", "32")), help="Embedding/upsert batch size.")
    parser.add_argument("--hnsw-m", type=int, default=int(os.getenv("MILVUS_HNSW_M", "16")), help="HNSW M parameter.")
    parser.add_argument("--hnsw-ef-construction", type=int, default=int(os.getenv("MILVUS_HNSW_EF_CONSTRUCTION", "200")), help="HNSW efConstruction parameter.")
    parser.add_argument("--search-ef", type=int, default=int(os.getenv("MILVUS_SEARCH_EF", "64")), help="Recommended online HNSW search ef.")
    parser.add_argument("--write", action="store_true", help="Embed chunks and upsert them into Milvus.")
    parser.add_argument("--validate-only", action="store_true", help="Validate chunks without writing JSONL or Milvus.")
    parser.add_argument("--strict-pii", action="store_true", help="Exit non-zero when PII-like values are detected.")
    parser.add_argument("--strict-quality", action="store_true", help="Fail on missing metadata, PII, oversized, exact, or near duplicate chunks.")
    parser.add_argument("--source-manifest", type=Path, help="Auditable source manifest JSON for external knowledge.")
    parser.add_argument("--corpus-version", default=os.getenv("RAG_CORPUS_VERSION", "agent_v2"), help="Stable v2 corpus gate name, for example v500.")
    parser.add_argument("--scope", choices=("common", "tenant", "subject"), default="common", help="Visibility of every chunk in this immutable corpus build.")
    parser.add_argument("--tenant-id", default="common", help="Trusted tenant owner; use common only with --scope common.")
    parser.add_argument("--subject-id", default="common", help="Trusted subject owner; use common unless --scope subject.")
    parser.add_argument("--vehicle-ref", default="common", help="Trusted vehicle owner; use common for public corpora.")
    parser.add_argument("--corpus-manifest-output", type=Path, help="Write chunk identity/hash manifest for immutable ingestion.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.knowledge_root)
    if args.write and not args.source_manifest:
        raise SystemExit("--write requires --source-manifest; production corpora cannot use source_manifest_sha256=none")
    if args.write and not args.corpus_manifest_output:
        raise SystemExit("--write requires --corpus-manifest-output for immutable release evidence")
    source_dirs = tuple(args.source_dirs or DEFAULT_SOURCE_DIRS)
    documents = [read_document(path) for path in discover_documents(root, source_dirs)]

    chunks: list[KnowledgeChunk] = []
    for document in documents:
        chunks.extend(build_chunks(document, root, args.min_tokens, args.max_tokens))
    if args.scope == "common" and any(value != "common" for value in (args.tenant_id, args.subject_id, args.vehicle_ref)):
        raise SystemExit("common scope requires common tenant/subject/vehicle identifiers")
    if args.scope != "common" and args.tenant_id == "common":
        raise SystemExit("private corpus scope requires an explicit --tenant-id")
    if args.scope == "subject" and args.subject_id == "common":
        raise SystemExit("subject scope requires an explicit --subject-id")
    for chunk in chunks:
        chunk.metadata.update({
            "scope": args.scope,
            "tenant_id": args.tenant_id,
            "subject_id": args.subject_id,
            "vehicle_ref": args.vehicle_ref,
            "corpus_version": args.corpus_version,
            "parent_chunk_ids": list(chunk.metadata.get("parent_chunk_ids") or ()),
            "exact_spans": [[0, len(chunk.text)]],
        })
    from services.rag.corpus_quality import (
        corpus_manifest, duplicate_report, load_source_manifest, sha256_file,
        validate_chunk_sources, write_json,
    )

    duplicate_findings = duplicate_report(chunks)
    source_manifest_errors: list[dict[str, Any]] = []
    source_manifest_hash = "none"
    if args.source_manifest:
        source_rows, source_manifest_errors = load_source_manifest(args.source_manifest, root)
        source_manifest_errors.extend(validate_chunk_sources(chunks, source_rows))
        source_manifest_hash = sha256_file(args.source_manifest)
    if args.write and source_manifest_errors:
        print(json.dumps({
            "quality_gate": "failed",
            "reason": "source_manifest_invalid",
            "source_manifest_error_samples": source_manifest_errors[:5],
        }, ensure_ascii=False, indent=2))
        return 2
    manifest = corpus_manifest(
        chunks,
        corpus_version=args.corpus_version,
        source_manifest_sha256=source_manifest_hash,
        schema_version=3,
    )
    for chunk in chunks:
        chunk.metadata["manifest_version"] = manifest["chunk_manifest_sha256"]
    report = validate_chunks(chunks, args.min_tokens, args.max_tokens)
    if args.corpus_manifest_output:
        write_json(args.corpus_manifest_output, manifest)
    expected_collection = manifest["collection_name"]
    if args.collection == DEFAULT_COLLECTION:
        args.collection = expected_collection
    elif args.collection != expected_collection:
        raise SystemExit(
            f"immutable collection mismatch: expected {expected_collection}, got {args.collection}"
        )
    if not args.validate_only:
        write_jsonl(chunks, Path(args.output))

    print(json.dumps({
        "mode": "write" if args.write else "dry_run",
        "documents": len(documents),
        "chunks": report["chunk_count"],
        "output": None if args.validate_only else args.output,
        "collection": args.collection,
        "embedding_model": args.model,
        "hnsw": {"M": args.hnsw_m, "efConstruction": args.hnsw_ef_construction, "search_ef": args.search_ef},
        "short_chunks": len(report["short_chunks"]),
        "oversized_chunks": len(report["oversized_chunks"]),
        "missing_metadata": len(report["missing_metadata"]),
        "pii_warnings": len(report["pii_warnings"]),
        "exact_duplicates": len(duplicate_findings["exact_duplicates"]),
        "near_duplicates": len(duplicate_findings["near_duplicates"]),
        "source_manifest_errors": len(source_manifest_errors),
        "corpus_version": args.corpus_version,
        "chunk_manifest_sha256": manifest["chunk_manifest_sha256"],
        "distribution": report["distribution"],
    }, ensure_ascii=False, indent=2))

    if report["missing_metadata"]:
        print("Missing metadata samples:")
        print(json.dumps(report["missing_metadata"][:5], ensure_ascii=False, indent=2))
    if report["short_chunks"]:
        print("Short chunk samples:")
        print(json.dumps(report["short_chunks"][:5], ensure_ascii=False, indent=2))
    if report["oversized_chunks"]:
        print("Oversized chunk samples:")
        print(json.dumps(report["oversized_chunks"][:5], ensure_ascii=False, indent=2))
    if report["pii_warnings"]:
        print("PII warning samples:")
        print(json.dumps(report["pii_warnings"][:5], ensure_ascii=False, indent=2))

    if args.strict_pii and report["pii_warnings"]:
        return 2

    if args.strict_quality and (
        report["missing_metadata"]
        or report["oversized_chunks"]
        or report["pii_warnings"]
        or duplicate_findings["exact_duplicates"]
        or duplicate_findings["near_duplicates"]
        or source_manifest_errors
    ):
        print(json.dumps({
            "quality_gate": "failed",
            "duplicate_samples": {
                "exact": duplicate_findings["exact_duplicates"][:5],
                "near": duplicate_findings["near_duplicates"][:5],
            },
            "source_manifest_error_samples": source_manifest_errors[:5],
        }, ensure_ascii=False, indent=2))
        return 2

    if args.write and args.validate_only:
        raise SystemExit("--write cannot be used together with --validate-only.")

    if args.write:
        write_to_milvus(chunks, args)
        print(f"Upserted {len(chunks)} chunks into Milvus collection {args.collection}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
