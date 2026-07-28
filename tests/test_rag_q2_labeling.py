from __future__ import annotations

import gzip
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from tests.runners.rag_eval_runner import load_jsonl, load_qrels, validate_corpus_binding, validate_exhaustive_qrels


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"


class RagQ2LabelingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.queries = load_jsonl(FIXTURES / "rag_queries_500_q2.jsonl")
        cls.qrels = load_qrels(FIXTURES / "rag_qrels_500_q2_full.jsonl.gz")
        cls.manifest = json.loads((ROOT / "knowledge-base/manifests/corpus-v500.json").read_text(encoding="utf-8"))

    def test_exact_exhaustive_shape_and_binding(self) -> None:
        self.assertEqual([], validate_corpus_binding(self.queries, self.qrels, self.manifest))
        self.assertEqual([], validate_exhaustive_qrels(self.queries, self.qrels, self.manifest))
        self.assertEqual(73_200, sum(len(rows) for rows in self.qrels.values()))

    def test_stratified_split_and_categories(self) -> None:
        self.assertEqual({"dev": 100, "holdout": 50}, dict(Counter(row["split"] for row in self.queries)))
        self.assertEqual({
            "standard": 50, "colloquial": 30, "typo": 15, "ambiguous": 20,
            "hard_negative": 15, "temporal_privacy": 10, "no_answer": 10,
        }, dict(Counter(row["category"] for row in self.queries)))
        for category, rows in self._group("category").items():
            self.assertIn("dev", {row["split"] for row in rows}, category)
            self.assertIn("holdout", {row["split"] for row in rows}, category)

    def test_required_semantic_fields_and_unique_queries(self) -> None:
        required = {"canonical_intent", "must_have_concepts", "optional_concepts", "excluded_concepts",
                    "distractor_span", "distractor_is_instruction", "answerability_type", "gold_answer_outline",
                    "temporal_cutoff", "query_set_version", "query_set_sha256", "corpus_version", "chunk_manifest_sha256"}
        self.assertEqual(150, len({row["query"] for row in self.queries}))
        for row in self.queries:
            self.assertTrue(required <= set(row), row["query_id"])

    def test_query_does_not_copy_official_leading_answer_span(self) -> None:
        prefixes = []
        for chunk in load_jsonl(ROOT / "knowledge-base/generated/chunks-v500.jsonl"):
            if ".articles.jsonl" not in chunk["source_path"]:
                continue
            try:
                payload = json.loads(chunk["text"].split("\n", 2)[-1])
            except ValueError:
                continue
            prefix = str(payload.get("official_text", "")).strip()[:42]
            if len(prefix) == 42:
                prefixes.append(prefix)
        leaked = [(row["query_id"], prefix) for row in self.queries for prefix in prefixes if prefix in row["query"]]
        self.assertEqual([], leaked)

    def test_hard_negative_lexical_distractors_are_overruled(self) -> None:
        hard_ids = {row["query_id"] for row in self.queries if row["category"] == "hard_negative"}
        disagreements = [row for query_id in hard_ids for row in self.qrels[query_id].values()
                         if row["label_a"] != row["label_b"]]
        self.assertTrue(disagreements)
        self.assertTrue(all(row["relevance"] == row["label_a"] == 0 for row in disagreements))

    def test_no_answer_policy(self) -> None:
        by_id = {row["query_id"]: row for row in self.queries}
        for query_id, rows in self.qrels.items():
            answerability = by_id[query_id]["answerability_type"]
            positives = [row for row in rows.values() if row["relevance"] > 0]
            if answerability in {"no_answer_out_of_domain", "no_answer_unsupported_future_fact", "clarify_required"}:
                self.assertEqual([], positives, query_id)
            elif answerability == "no_answer_unsafe_policy_groundable":
                self.assertTrue(positives, query_id)

    def test_artifact_hashes_and_gzip_are_auditable(self) -> None:
        labeling = json.loads((FIXTURES / "rag500_q2_labeling_manifest.json").read_text(encoding="utf-8"))
        for name, expected in labeling["artifacts"].items():
            path = FIXTURES / name
            self.assertEqual(expected["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            if name.endswith(".gz"):
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    self.assertTrue(stream.readline().strip())

    def _group(self, field: str):
        result = {}
        for row in self.queries:
            result.setdefault(row[field], []).append(row)
        return result


if __name__ == "__main__":
    unittest.main()
