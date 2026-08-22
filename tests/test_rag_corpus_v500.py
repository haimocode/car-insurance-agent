from __future__ import annotations

import json
import re
import unittest
from collections import Counter
from pathlib import Path

from services.rag.corpus_quality import duplicate_report, load_source_manifest, sha256_file, validate_chunk_sources
from services.rag.ingest import DEFAULT_SOURCE_DIRS, build_chunks, discover_documents, read_document
from tests.runners.rag_eval_runner import load_qrels


ROOT = Path(__file__).resolve().parents[1]
KB = ROOT / "knowledge-base"


class RagCorpusV500Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.chunks = []
        for path in discover_documents(KB, DEFAULT_SOURCE_DIRS):
            cls.chunks.extend(build_chunks(read_document(path), KB, 300, 500))

    def test_corpus_is_in_v500_band_and_quality_clean(self) -> None:
        self.assertGreaterEqual(len(self.chunks), 480)
        self.assertLessEqual(len(self.chunks), 520)
        self.assertFalse([chunk for chunk in self.chunks if chunk.token_count > 500])
        self.assertFalse([chunk for chunk in self.chunks if chunk.pii_warnings])
        findings = duplicate_report(self.chunks)
        self.assertEqual([], findings["exact_duplicates"])
        self.assertEqual([], findings["near_duplicates"])
        self.assertFalse(any(re.fullmatch(r"##\s+jsonl_line_\d+", chunk.text.strip()) for chunk in self.chunks))

    def test_external_sources_are_auditable_and_hash_verified(self) -> None:
        manifest_path = KB / "manifests" / "sources-v500.json"
        sources, errors = load_source_manifest(manifest_path, KB)
        self.assertEqual([], errors)
        self.assertEqual(7, len(sources))
        self.assertTrue(all(row["official_url"].startswith("https://") for row in sources.values()))
        self.assertTrue(all(row["download_url"].startswith("https://") for row in sources.values()))
        self.assertTrue(all(row["transform_type"] == "article_level_official_text" for row in sources.values()))
        self.assertEqual([], validate_chunk_sources(self.chunks, sources))

    def test_corpus_manifest_is_bound_to_actual_chunk_ids(self) -> None:
        manifest = json.loads((KB / "manifests" / "corpus-v500.json").read_text(encoding="utf-8"))
        self.assertEqual(len(self.chunks), manifest["chunk_count"])
        self.assertEqual({chunk.id for chunk in self.chunks}, {row["chunk_id"] for row in manifest["chunks"]})
        self.assertTrue(manifest["collection_name"].endswith(manifest["chunk_manifest_sha256"][:12]))
        self.assertEqual(
            sha256_file(KB / "manifests" / "sources-v500.json"),
            manifest["source_manifest_sha256"],
        )

    def test_query_mix_and_holdout_are_exact(self) -> None:
        queries = [json.loads(line) for line in (ROOT / "tests/fixtures/rag_queries_500.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(150, len(queries))
        self.assertEqual(100, sum(row["split"] == "dev" for row in queries))
        self.assertEqual(50, sum(row["split"] == "holdout" for row in queries))
        self.assertEqual({
            "standard": 50, "colloquial": 30, "ambiguous_clarification": 20,
            "typo_alias_disorder": 15, "hard_negative": 15,
            "temporal_carrier_privacy": 10, "no_answer": 10,
        }, dict(Counter(row["category"] for row in queries)))
        self.assertTrue(all(row["frozen"] for row in queries if row["split"] == "holdout"))
        self.assertEqual(150, len({row["query"] for row in queries}))
        self.assertTrue(all(row["chunk_manifest_sha256"] for row in queries))

    def test_seed_qrels_reference_real_chunks_and_do_not_claim_recall(self) -> None:
        qrels = load_qrels(ROOT / "tests/fixtures/rag_qrels_500.jsonl")
        real_ids = {chunk.id for chunk in self.chunks}
        self.assertEqual(140, sum(len(rows) for rows in qrels.values()))
        self.assertTrue(all(chunk_id in real_ids for rows in qrels.values() for chunk_id in rows))
        self.assertTrue(all(
            not row["relevant_set_complete"] and row["judgment_scope"] == "seed_positive_only"
            for rows in qrels.values() for row in rows.values()
        ))
        manifest = json.loads((KB / "manifests" / "corpus-v500.json").read_text(encoding="utf-8"))
        self.assertTrue(all(
            row["corpus_version"] == manifest["corpus_version"]
            and row["chunk_manifest_sha256"] == manifest["chunk_manifest_sha256"]
            for rows in qrels.values() for row in rows.values()
        ))

    def test_official_article_rows_are_unique_and_substantive(self) -> None:
        paths = list((KB / "regulations").glob("*.articles.jsonl"))
        paths += list((KB / "consumer-protection").glob("*.articles.jsonl"))
        paths += list((KB / "claims-and-liability").glob("*.articles.jsonl"))
        self.assertEqual(7, len(paths))
        total = 0
        for path in paths:
            rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
            texts = [row["official_text"] for row in rows]
            self.assertEqual(len(texts), len(set(texts)), path)
            self.assertTrue(all(len(text) >= 20 for text in texts), path)
            self.assertTrue(all(row["metadata"]["official_url"].startswith("https://") for row in rows), path)
            total += len(rows)
        self.assertEqual(366, total)


if __name__ == "__main__":
    unittest.main()
