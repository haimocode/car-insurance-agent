from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from scripts.validate_persona_target_adjudication import (
    RUBRIC_VERSION, validate_completed_adjudication,
)


MODEL = "gpt-5.6-sol"
TASK = "/root/persona_target_adjudication"


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class PersonaTargetAdjudicationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.blind = self.root / "blind.jsonl"
        self.completed = self.root / "completed.jsonl"
        self.binding = {
            "manifest": "knowledge-base/manifests/corpus-v500.json", "corpus_version": "v500",
            "chunk_count": 2, "chunk_manifest_sha256": "a" * 64,
            "corpus_manifest_sha256": "b" * 64,
        }
        self.blind_rows = [
            {"turn_id": "t1", "corpus_binding": self.binding,
             "candidate_chunks": [{"chunk_id": "c1"}, {"chunk_id": "c2"}]},
            {"turn_id": "t2", "corpus_binding": self.binding,
             "candidate_chunks": [{"chunk_id": "c2"}]},
        ]
        write_jsonl(self.blind, self.blind_rows)
        blind_hash = hashlib.sha256(self.blind.read_bytes()).hexdigest()
        provenance = {
            "type": "third_party_adjudication", "model": MODEL, "task_path": TASK,
            "blind_pack_sha256": blind_hash, "rubric_version": RUBRIC_VERSION,
        }
        self.rows = [
            {"turn_id": "t1", "status": "completed", "grounding_required": True,
             "expected_concepts": ["险种边界"], "required_facts": ["按条款核对"],
             "forbidden_content": ["绝对承诺"], "target_chunk_ids": ["c1"],
             "allowed_citation_ids": ["c1", "c2"], "rationale": "c1 是最小充分证据。",
             "confidence": 0.9, "corpus_binding": self.binding, "provenance": provenance},
            {"turn_id": "t2", "status": "completed", "grounding_required": False,
             "expected_concepts": ["澄清"], "required_facts": [], "forbidden_content": ["猜测"],
             "target_chunk_ids": [], "allowed_citation_ids": [], "rationale": "该轮只需澄清。",
             "confidence": 0.95, "corpus_binding": self.binding, "provenance": provenance},
        ]

    def tearDown(self) -> None:
        self.temp.cleanup()

    def validate(self, rows: list[dict]) -> list[dict]:
        write_jsonl(self.completed, rows)
        return validate_completed_adjudication(
            self.blind, self.completed, expected_model=MODEL,
            expected_task_path=TASK, expected_count=2,
        )

    def test_complete_valid_fixture_passes(self) -> None:
        self.assertEqual([], self.validate(self.rows))

    def test_identity_candidate_subset_and_binding_fail_closed(self) -> None:
        rows = deepcopy(self.rows)
        rows.pop()
        rows[0]["target_chunk_ids"] = ["unknown"]
        rows[0]["allowed_citation_ids"] = ["c2"]
        rows[0]["corpus_binding"] = {**self.binding, "chunk_manifest_sha256": "c" * 64}
        codes = {item["error"] for item in self.validate(rows)}
        self.assertIn("adjudication_missing", codes)
        self.assertIn("target_chunk_not_candidate", codes)
        self.assertIn("target_not_subset_of_allowed", codes)
        self.assertIn("corpus_binding_mismatch", codes)

    def test_semantic_provenance_pending_and_mojibake_fail_closed(self) -> None:
        rows = deepcopy(self.rows)
        rows[0]["status"] = "pending_review"
        rows[0]["confidence"] = 1.2
        rows[0]["rationale"] = "锟斤拷"
        rows[0]["provenance"]["model"] = "different-model"
        codes = {item["error"] for item in self.validate(rows)}
        self.assertIn("status_not_completed", codes)
        self.assertIn("pending_value_forbidden", codes)
        self.assertIn("confidence_invalid", codes)
        self.assertIn("mojibake_detected", codes)
        self.assertIn("provenance_mismatch", codes)
        rows = deepcopy(self.rows)
        rows[0]["rationale"] = "????????????????"
        self.assertIn("mojibake_detected", {item["error"] for item in self.validate(rows)})

    def test_duplicate_and_extra_ids_fail(self) -> None:
        rows = deepcopy(self.rows)
        rows.append(deepcopy(rows[0]))
        rows[-1]["turn_id"] = "extra"
        codes = {item["error"] for item in self.validate(rows)}
        self.assertIn("adjudication_unexpected", codes)


if __name__ == "__main__":
    unittest.main()
