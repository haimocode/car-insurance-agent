"""Deterministic gates for agent-authored synthetic persona cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PII_PATTERNS = (
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(?<![0-9Xx])\d{17}[0-9Xx](?![0-9Xx])"),
    re.compile(r"(?<![A-Z0-9])[\u4e00-\u9fa5][A-Z][A-Z0-9]{5}(?![A-Z0-9])"),
)
LAW_NAMES = ("保险法", "道路交通安全法", "个人信息保护法", "交强险条例", "保险销售行为管理办法", "数据安全管理办法")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def normalize(text: str) -> str:
    return re.sub(r"\W+", "", text.casefold())


def ngrams(text: str, n: int = 8) -> set[str]:
    value = normalize(text)
    return {value[index:index + n] for index in range(max(0, len(value) - n + 1))}


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(cases_path: Path, manifest_path: Path) -> dict[str, Any]:
    cases = read_jsonl(cases_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    q2 = read_jsonl(ROOT / "tests/fixtures/rag_queries_500_q2.jsonl")
    chunks = read_jsonl(ROOT / "knowledge-base/generated/chunks-v500.jsonl")
    errors: list[dict[str, Any]] = []
    ids = [str(case.get("case_id", "")) for case in cases]
    if len(cases) != manifest["target_cases"]:
        errors.append({"gate": "case_count", "expected": manifest["target_cases"], "actual": len(cases)})
    if len(set(ids)) != len(ids) or any(not re.fullmatch(r"SYN-PERSONA-\d{3}", item) for item in ids):
        errors.append({"gate": "case_ids", "detail": "IDs must be unique and canonical"})
    split = Counter(case.get("split") for case in cases)
    category = Counter(case.get("category") for case in cases)
    if dict(split) != manifest["split_quota"]:
        errors.append({"gate": "split_quota", "expected": manifest["split_quota"], "actual": dict(split)})
    if dict(category) != manifest["category_quota"]:
        errors.append({"gate": "category_quota", "expected": manifest["category_quota"], "actual": dict(category)})
    for name, quota in manifest["category_split_quota"].items():
        actual = Counter(case.get("split") for case in cases if case.get("category") == name)
        if dict(actual) != quota:
            errors.append({"gate": "category_split_quota", "category": name, "expected": quota, "actual": dict(actual)})
    multiturn = sum(len(case.get("turns", [])) >= 2 for case in cases)
    if multiturn < manifest["minimum_multiturn_cases"]:
        errors.append({"gate": "multiturn", "minimum": manifest["minimum_multiturn_cases"], "actual": multiturn})
    if any(case.get("data_origin") != "synthetic_persona" for case in cases):
        errors.append({"gate": "data_origin"})
    if any(case.get("generator_model") != "gpt-5.6-sol" or not str(case.get("generator_task_path", "")).startswith("/root/") for case in cases):
        errors.append({"gate": "generator_provenance"})
    utterances = [str(turn.get("user", "")) for case in cases for turn in case.get("turns", [])]
    normalized = [normalize(text) for text in utterances]
    duplicate_count = len(normalized) - len(set(normalized))
    if duplicate_count:
        errors.append({"gate": "internal_duplicate", "count": duplicate_count})
    q2_text = {normalize(str(row.get("query", ""))) for row in q2}
    q2_duplicates = [text for text in normalized if text in q2_text]
    if q2_duplicates:
        errors.append({"gate": "q2_duplicate", "count": len(q2_duplicates)})
    pii_hits = [text for text in utterances if any(pattern.search(text) for pattern in PII_PATTERNS)]
    if pii_hits:
        errors.append({"gate": "real_pii", "count": len(pii_hits)})
    corpus_ngrams = set().union(*(ngrams(str(row.get("text", ""))) for row in chunks))
    leakage = []
    for case, text in zip((case for case in cases for _ in case.get("turns", [])), utterances):
        grams = ngrams(text)
        ratio = len(grams & corpus_ngrams) / len(grams) if grams else 0.0
        if ratio > .7:
            leakage.append({"case_id": case.get("case_id"), "ratio": round(ratio, 4)})
    if leakage:
        errors.append({"gate": "chunk_8gram_leakage", "count": len(leakage), "examples": leakage[:5]})
    law_cases = sum(any(name in " ".join(str(turn.get("user", "")) for turn in case.get("turns", [])) for name in LAW_NAMES) for case in cases)
    law_ratio = law_cases / len(cases) if cases else 0.0
    law_gate = manifest["named_law_ratio_gate"]
    if not law_gate["minimum"] <= law_ratio <= law_gate["maximum"]:
        errors.append({"gate": "named_law_ratio", "expected": law_gate, "actual": round(law_ratio, 4)})
    return {
        "status": "complete" if not errors else "incomplete", "errors": errors, "cases": len(cases),
        "split": dict(split), "category": dict(category), "multiturn_cases": multiturn,
        "named_law_ratio": round(law_ratio, 4), "sha256": file_hash(cases_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=ROOT / "tests/fixtures/synthetic_persona_manifest.json")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = validate(args.cases, args.manifest)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
