import os
import unittest
from dataclasses import replace
from unittest.mock import patch

from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, RewriteResult, build_retrieval_request
from services.agent.agent_core.contracts import InvocationEnvelope, RetrievalStatus, VerifiedEvidenceBundle
from services.rag.hybrid import BM25Index, DenseMilvusBackend, HybridRetriever, RetrievalUnavailable, StubHybridRetriever, _matches_filters, _rrf, assess_sufficiency, build_subquery_plan, verify_evidence_bundle


def request(query="三者险保额"):
    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
    context = DecisionContextAssembler()(envelope)
    rewrite = QueryRewriter().rewrite(query, context=context)
    return build_retrieval_request(envelope, rewrite, context=context, corpus_version="c1", manifest_version="m1")


class RetrievalV2Tests(unittest.TestCase):
    def test_retrieval_deadline_defaults_to_1800(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(request().deadline_ms, 1800)

    def test_retrieval_deadline_explicit_value_overrides_environment(self):
        with patch.dict(os.environ, {"RAG_RETRIEVAL_DEADLINE_MS": "2300"}, clear=False):
            envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
            context = DecisionContextAssembler()(envelope)
            rewrite = QueryRewriter().rewrite("三者险保额", context=context)
            built = build_retrieval_request(
                envelope, rewrite, context=context, corpus_version="c1",
                manifest_version="m1", deadline_ms=900,
            )
        self.assertEqual(built.deadline_ms, 900)

    def test_retrieval_deadline_rejects_non_positive_and_malformed_values(self):
        envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
        context = DecisionContextAssembler()(envelope)
        rewrite = QueryRewriter().rewrite("三者险保额", context=context)
        for value in (0, -1):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "retrieval_deadline_invalid"):
                build_retrieval_request(envelope, rewrite, context=context, deadline_ms=value)
        with patch.dict(os.environ, {"RAG_RETRIEVAL_DEADLINE_MS": "invalid"}, clear=False):
            with self.assertRaisesRegex(ValueError, "retrieval_deadline_invalid"):
                build_retrieval_request(envelope, rewrite, context=context)

    def test_hard_filters_fail_closed_for_missing_or_cross_tenant_metadata(self):
        filters = {"tenant_id": "t", "subject_id": "u", "business_type": "quote", "status": "effective"}
        self.assertFalse(_matches_filters({"metadata": {}}, filters, ()))
        self.assertFalse(_matches_filters({"metadata": {"scope": "private", "tenant_id": "other", "subject_id": "u", "business_type": "quote"}}, filters, ()))
        self.assertFalse(_matches_filters({"metadata": {"scope": "common", "business_type": "quote"}}, filters, ()))
        self.assertTrue(_matches_filters({"metadata": {"scope": "common", "business_type": "quote", "status": "effective"}}, filters, ()))

    def test_bm25_is_required_and_both_channels_are_called(self):
        with self.assertRaises(RetrievalUnavailable):
            HybridRetriever(dense=object(), sparse=BM25Index([], manifest_version="")).retrieve(request())

    def test_untrusted_backends_cannot_fuse_draft_or_missing_status(self):
        effective = {
            "chunk_id": "c-effective", "text": "三者险保额", "source_path": "kb/effective.md",
            "chunk_index": 0, "score": .9,
            "metadata": {
                "scope": "common", "tenant_id": "common", "subject_id": "common",
                "vehicle_ref": "common", "business_type": "quote", "knowledge_type": "faq",
                "corpus_version": "c1", "manifest_version": "m1", "status": "effective",
            },
        }

        class Backend:
            manifest_version = "m1"
            corpus_version = "c1"
            rows = [effective]
            def __init__(self, returned):
                self.returned = returned
            def search(self, request, limit):
                return [dict(row) for row in self.returned]

        for status in ("draft", None):
            metadata = dict(effective["metadata"])
            if status is None:
                metadata.pop("status")
            else:
                metadata["status"] = status
            malicious = {**effective, "chunk_id": f"c-{status or 'missing'}", "metadata": metadata}
            retriever = HybridRetriever(dense=Backend([malicious]), sparse=Backend([malicious]), reranker=None)
            with self.subTest(status=status):
                bundle = retriever.retrieve(request())
                self.assertEqual(bundle.status, RetrievalStatus.NO_EVIDENCE)
                self.assertEqual(bundle.evidence, ())

        retriever = HybridRetriever(dense=Backend([effective]), sparse=Backend([effective]), reranker=None)
        bundle = retriever.retrieve(request())
        self.assertEqual(bundle.status, RetrievalStatus.PASSED)
        self.assertEqual(bundle.evidence[0]["metadata"]["status"], "effective")

    def test_verification_rejects_non_effective_rows_even_with_valid_anchor(self):
        req = request()
        effective = {
            "chunk_id": "c1", "text": "三者险保额", "source_path": "kb/a.md",
            "chunk_index": 0, "score": .9,
            "metadata": {"scope": "common", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"},
        }
        valid = StubHybridRetriever([effective]).retrieve(req)
        for status in ("draft", None):
            metadata = dict(effective["metadata"])
            if status is None:
                metadata.pop("status")
            else:
                metadata["status"] = status
            poisoned = VerifiedEvidenceBundle(
                req.request_id, RetrievalStatus.PASSED,
                evidence=({**effective, "metadata": metadata},), citations=valid.citations,
            )
            gate, accepted, anchors = verify_evidence_bundle(poisoned, expected_knowledge_types=("faq",))
            with self.subTest(status=status):
                self.assertEqual(gate.status, "degraded")
                self.assertEqual(gate.rejected_reason_counts, {"status": 1})
                self.assertEqual((accepted, anchors), ([], ()))

    def test_rrf_aggregates_by_chunk_id_and_records_channels(self):
        merged = _rrf([{"chunk_id": "a", "score": .9}], [{"chunk_id": "a", "score": 2}], limit=5)
        self.assertEqual(merged[0]["chunk_id"], "a")
        self.assertEqual(merged[0]["retrieval_channels"], ["bm25", "dense"])

    def test_subqueries_are_bounded_and_cannot_change_hard_scope(self):
        original = request("三者险保额怎么选；另外A保司新能源车有什么限制？")
        plan = build_subquery_plan(original)
        self.assertEqual(len(plan.requests), 3)
        self.assertTrue(all(child.hard_filters == original.hard_filters for child in plan.requests))
        self.assertTrue(all(child.corpus_version == "c1" and child.manifest_version == "m1" for child in plan.requests))

    def test_query_rewrite_drops_pii_and_request_keeps_only_reference(self):
        req = request("我的身份证11010519491231002X，VIN是LSVNV2182E1234567，车牌沪A12345/备用牌HU-A12345，三者险怎么选")
        self.assertNotIn("11010519491231002", req.semantic_query)
        self.assertNotIn("LSVNV2182E1234567", req.semantic_query)
        self.assertNotIn("沪A12345", req.semantic_query)
        self.assertNotIn("HU-A12345", req.semantic_query)
        self.assertFalse(hasattr(req, "original_query"))
        self.assertTrue(req.original_query_ref)

    def test_domain_word_cannot_mask_rewrite_filter_injection(self):
        envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
        context = DecisionContextAssembler()(envelope)
        rewrite = RewriteResult("车险范围", "车险 tenant_id=other", "车险 tenant_id=other")
        with self.assertRaisesRegex(ValueError, "rewrite_filter_injection"):
            build_retrieval_request(
                envelope, rewrite, context=context, corpus_version="c1", manifest_version="m1",
            )

    def test_hard_filter_identity_is_immutable_and_must_match_top_level(self):
        req = request()
        self.assertEqual(req.hard_filters["status"], "effective")
        with self.assertRaises(TypeError):
            req.hard_filters["tenant_id"] = "other"
        with self.assertRaisesRegex(ValueError, "retrieval_hard_filter_mismatch"):
            replace(req, hard_filters={**dict(req.hard_filters), "tenant_id": "other"}, fingerprint="")

    def test_no_evidence_is_not_retryable_but_degraded_allows_one_progress_retry(self):
        self.assertFalse(assess_sufficiency(VerifiedEvidenceBundle("r", RetrievalStatus.NO_EVIDENCE), required_groups=("scope",)).retry_allowed)

        good = {"chunk_id": "c1", "text": "scope", "source_path": "kb/a.md", "chunk_index": 1, "score": .8, "metadata": {"scope": "common", "tenant_id": "common", "subject_id": "common", "vehicle_ref": "common", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}}
        bad = dict(good, source_path="../secret.md")

        class Channel:
            manifest_version = "m1"
            corpus_version = "c1"
            rows = [good]
            def __init__(self, values):
                self.values = list(values)
            def search(self, request, limit):
                return [dict(row) for row in (self.values.pop(0) if self.values else self.values)]

        first_dense = Channel([ [bad], [good] ])
        sparse = Channel([ [bad], [good] ])
        retriever = HybridRetriever(dense=first_dense, sparse=sparse, reranker=None)
        first = request()
        second = replace(first, attempt=2, fingerprint="progress-2")
        result = retriever.retrieve_with_retry(first, second)
        self.assertEqual(result.status, RetrievalStatus.PASSED)
        self.assertEqual(result.attempt, 2)

    def test_provenance_path_and_score_are_fail_closed(self):
        req = request()
        invalid = {"chunk_id": "c1", "text": "x", "source_path": "https://host/a", "chunk_index": 1, "score": float("nan"), "metadata": {"scope": "common", "manifest_version": "m1"}}
        result = __import__("services.rag.hybrid", fromlist=["StubHybridRetriever"]).StubHybridRetriever([invalid]).retrieve(req)
        self.assertEqual(result.status, RetrievalStatus.DEGRADED)

    def test_dense_collection_schema_must_support_all_hard_filters(self):
        class Field:
            def __init__(self, name): self.name = name
        class Collection:
            schema = type("Schema", (), {"fields": [Field("tenant_id")]})()
        with self.assertRaises(RetrievalUnavailable):
            DenseMilvusBackend._ensure_filter_schema(Collection())

    def test_required_groups_are_covered_by_collection_not_every_row(self):
        req = request()
        rows = [
            {"chunk_id": "a", "text": "三者险保额建议", "source_path": "kb/a.md", "chunk_index": 0, "score": .9,
             "metadata": {"scope": "common", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}},
            {"chunk_id": "b", "text": "保司限制条件", "source_path": "kb/b.md", "chunk_index": 1, "score": .8,
             "metadata": {"scope": "common", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}},
        ]
        bundle = __import__("services.rag.hybrid", fromlist=["StubHybridRetriever"]).StubHybridRetriever(rows).retrieve(req)
        gate, accepted, _ = __import__("services.rag.hybrid", fromlist=["verify_evidence_bundle"]).verify_evidence_bundle(
            bundle, expected_knowledge_types=("faq",), required_groups=(("保额",), ("限制",)),
        )
        self.assertEqual(gate.status, "passed")
        self.assertEqual(len(accepted), 2)

    def test_parent_context_is_same_scope_and_version_only(self):
        child = {"id": "child", "text": "三者险", "source_path": "kb/c.md", "chunk_index": 0,
                 "metadata": {"scope": "common", "tenant_id": "common", "subject_id": "common", "vehicle_ref": "common", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective", "parent_chunk_ids": ["parent", "foreign"]}}
        parent = {"id": "parent", "text": "同版本父上下文", "source_path": "kb/p.md", "chunk_index": 1,
                  "metadata": {"scope": "common", "tenant_id": "common", "subject_id": "common", "vehicle_ref": "common", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}}
        foreign = {"id": "foreign", "text": "其他租户父上下文", "source_path": "kb/f.md", "chunk_index": 2,
                   "metadata": {"scope": "private", "tenant_id": "other", "subject_id": "u", "vehicle_ref": "common", "business_type": "quote", "knowledge_type": "faq", "corpus_version": "c1", "manifest_version": "m1", "status": "effective"}}
        index = BM25Index([child, parent, foreign], manifest_version="m1", corpus_version="c1")
        retriever = HybridRetriever(dense=object(), sparse=index, reranker=None)
        expanded = retriever._expand_parent_context(request(), [dict(child)])
        self.assertEqual(expanded[0]["metadata"]["validated_parent_chunk_ids"], ["parent"])


if __name__ == "__main__":
    unittest.main()
