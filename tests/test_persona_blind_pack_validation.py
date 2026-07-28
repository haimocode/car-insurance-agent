from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.rebuild_persona_target_blind_pack import rebuild
from scripts.validate_persona_blind_pack import validate_blind_pack


class BlindPackValidationTests(unittest.TestCase):
    def test_identity_contract_and_mojibake(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest_path = root / "manifest.json"
            text = "交强险用于提供法定的基础第三方责任保障。"
            manifest_path.write_text(json.dumps({
                "chunk_manifest_sha256": "abc", "chunks": [{
                    "chunk_id": "c1", "chunk_index": 2, "source_path": "kb/a.md",
                    "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }],
            }), encoding="utf-8")
            valid = {
                "turn_id": "t1", "corpus_binding": {"manifest": "manifest.json", "chunk_manifest_sha256": "abc"},
                "candidate_chunks": [{
                    "chunk_id": "c1", "chunk_index": 2, "source_path": "kb/a.md", "text": text,
                }],
                "annotation_contract": {
                    "target_chunk_ids": "minimal sufficient evidence set",
                    "allowed_citation_ids": "acceptable citation superset",
                },
                "target_chunk_ids": ["c1"], "allowed_citation_ids": ["c1"],
            }
            pack = root / "pack.jsonl"
            pack.write_text(json.dumps(valid, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertEqual([], validate_blind_pack(pack, project_root=root))
            valid["candidate_chunks"][0]["chunk_index"] = 3
            valid["note"] = "äº¤å¼º险"
            pack.write_text(json.dumps(valid, ensure_ascii=False) + "\n", encoding="utf-8")
            codes = {item["error"] for item in validate_blind_pack(pack, project_root=root)}
            self.assertIn("chunk_index_mismatch", codes)
            self.assertIn("mojibake_detected", codes)

            valid["candidate_chunks"][0]["text"] = "被篡改的正文"
            pack.write_text(json.dumps(valid, ensure_ascii=False) + "\n", encoding="utf-8")
            codes = {item["error"] for item in validate_blind_pack(pack, project_root=root)}
            self.assertIn("candidate_text_hash_mismatch", codes)

    def test_rebuild_repairs_identity_without_adjudicating(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text = "三者险用于补充第三方责任保障。"
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "corpus_version": "v500", "chunk_count": 1,
                "chunk_manifest_sha256": "chunk-hash",
                "chunks": [{
                    "chunk_id": "c1", "chunk_index": 7, "source_path": "faq/a.md",
                    "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }],
            }), encoding="utf-8")
            source = root / "source.jsonl"
            source.write_text(json.dumps({
                "turn_id": "t1", "candidate_chunks": [{
                    "chunk_id": "c1", "source_path": "stale.md", "text": text,
                }],
            }, ensure_ascii=False) + "\n", encoding="utf-8")

            rows = rebuild(source, manifest, manifest_reference="manifest.json")

            self.assertEqual(7, rows[0]["candidate_chunks"][0]["chunk_index"])
            self.assertEqual("faq/a.md", rows[0]["candidate_chunks"][0]["source_path"])
            self.assertEqual("pending_third_party_adjudication", rows[0]["repack_provenance"]["adjudication_status"])
            self.assertNotIn("target_chunk_ids", rows[0])


if __name__ == "__main__":
    unittest.main()
