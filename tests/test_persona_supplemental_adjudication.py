from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from scripts.build_persona_supplemental_blind_pack import build_supplemental_blind
from scripts.validate_persona_supplemental_adjudication import RUBRIC_VERSION, validate_supplemental


MODEL = "gpt-5.6-sol"
TASK = "/root/persona_supplemental_adjudication"


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


class PersonaSupplementalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        text = "权威证据文本"
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        self.manifest = {
            "corpus_version": "v1", "chunk_count": 1, "chunk_manifest_sha256": "a" * 64,
            "chunks": [{"chunk_id": "c1", "chunk_index": 0, "source_path": "kb/a.md", "text_sha256": text_hash}],
        }
        self.manifest_path = self.root / "manifest.json"
        self.manifest_path.write_text(json.dumps(self.manifest), encoding="utf-8")
        self.manifest_hash = hashlib.sha256(self.manifest_path.read_bytes()).hexdigest()
        self.chunks = [{"chunk_id": "c1", "text": text}]
        self.adapter, self.a, self.b = [], [], []
        for number in range(7):
            turn_id = f"t{number}"
            self.adapter.append({
                "turn_id": turn_id, "case_id": f"case{number}", "turn_index": 1,
                "user_input": f"问题{number}", "persona": {"role": "车主"},
            })
            agreed = {"grounding_required": number == 0,
                      "target_chunk_ids": ["c1"] if number == 0 else [],
                      "allowed_citation_ids": ["c1"] if number == 0 else []}
            self.a.append({"turn_id": turn_id, **agreed, "expected_concepts": ["方案甲"],
                           "required_facts": ["事实甲"], "forbidden_content": ["禁止甲"]})
            self.b.append({"turn_id": turn_id, **agreed, "expected_concepts": ["方案乙"],
                           "required_facts": ["事实乙"], "forbidden_content": ["禁止乙"]})
        self.blind_rows = build_supplemental_blind(
            self.a, self.b, self.adapter, self.manifest, self.chunks,
            manifest_reference="manifest.json", corpus_manifest_sha256=self.manifest_hash,
        )
        self.blind_path = self.root / "blind.jsonl"
        write_jsonl(self.blind_path, self.blind_rows)
        blind_hash = hashlib.sha256(self.blind_path.read_bytes()).hexdigest()
        self.completed = []
        for row in self.blind_rows:
            self.completed.append({
                "turn_id": row["turn_id"], "status": "completed", **row["agreed_evidence_fields"],
                "expected_concepts": ["第三方结论"], "required_facts": ["第三方事实"],
                "forbidden_content": ["第三方边界"], "rationale": "独立裁决。", "confidence": .9,
                "provenance": {"type": "third_party_supplemental_adjudication", "model": MODEL,
                               "task_path": TASK, "blind_pack_sha256": blind_hash,
                               "rubric_version": RUBRIC_VERSION},
            })
        self.completed_path = self.root / "completed.jsonl"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def validate(self, rows: list[dict]) -> list[dict]:
        write_jsonl(self.completed_path, rows)
        return validate_supplemental(
            self.blind_path, self.completed_path, expected_model=MODEL,
            expected_task_path=TASK, project_root=self.root,
        )

    def test_blind_is_anonymous_authoritative_and_complete(self) -> None:
        self.assertEqual(7, len(self.blind_rows))
        self.assertEqual({"proposal_1", "proposal_2"}, {p["proposal_id"] for p in self.blind_rows[0]["semantic_proposals"]})
        rendered = json.dumps(self.blind_rows, ensure_ascii=False)
        self.assertNotIn("reviewer_task_path", rendered)
        self.assertNotIn("labels_a", rendered)
        self.assertEqual("权威证据文本", self.blind_rows[0]["candidate_chunks"][0]["text"])
        self.assertEqual([], self.validate(self.completed))

    def test_changed_agreed_fields_and_bad_text_fail_closed(self) -> None:
        rows = deepcopy(self.completed)
        rows[0]["target_chunk_ids"] = []
        rows[1]["rationale"] = "????????"
        codes = {item["error"] for item in self.validate(rows)}
        self.assertIn("agreed_field_changed", codes)
        self.assertIn("completed_status_or_text_invalid", codes)


if __name__ == "__main__":
    unittest.main()
