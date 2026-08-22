import unittest

from services.agent.agent_core.contracts import InvocationEnvelope, RetrievalStatus, VerifiedEvidenceBundle
from services.agent.agent_core.grounding import validate_consultation_draft
from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from services.rag.hybrid import StubHybridRetriever, verify_citation_ids_v2


class Entailment:
    def __init__(self, result):
        self.result = result

    def verify(self, claims, evidence):
        return self.result


class RaisingEntailment:
    def verify(self, claims, evidence):
        raise TimeoutError("judge unavailable")


class ReviewQueue:
    def __init__(self):
        self.payload = None

    def enqueue(self, **kwargs):
        self.payload = kwargs["payload"]
        return "queue-12345678"


def valid_request():
    envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
    context = DecisionContextAssembler()(envelope)
    return build_retrieval_request(envelope, QueryRewriter().rewrite("三者险保额", context=context), context=context, corpus_version="c1", manifest_version="m1")


class A3GroundingTests(unittest.TestCase):
    @staticmethod
    def valid_bundle():
        req = valid_request()
        row = {"chunk_id": "chunk-a", "text": "三者险保额建议", "source_path": "kb/quote.md", "chunk_index": 1, "score": .8, "metadata": {"scope": "common", "business_type": "quote", "knowledge_type": "plan", "manifest_version": "m1", "status": "effective"}}
        return req, StubHybridRetriever([row]).retrieve(req)

    def test_generation_boundary_accepts_only_verified_bundle_citations(self):
        req = valid_request()
        row = {"chunk_id": "chunk-a", "text": "三者险保额建议", "source_path": "kb/quote.md", "chunk_index": 1, "score": .8, "metadata": {"scope": "common", "business_type": "quote", "knowledge_type": "plan", "manifest_version": "m1", "status": "effective"}}
        bundle = StubHybridRetriever([row]).retrieve(req)
        self.assertEqual(bundle.status, RetrievalStatus.PASSED)
        gate = verify_citation_ids_v2(["chunk-a"], bundle.citations)
        self.assertEqual(gate.status, "passed")

    def test_entailment_missing_high_risk_requires_real_review_or_safe_fallback(self):
        req = valid_request()
        row = {"chunk_id": "chunk-a", "text": "三者险保额建议", "source_path": "kb/quote.md", "chunk_index": 1, "score": .8, "metadata": {"scope": "common", "business_type": "quote", "knowledge_type": "plan", "manifest_version": "m1", "status": "effective"}}
        bundle = StubHybridRetriever([row]).retrieve(req)
        decision = validate_consultation_draft(answer="建议选择三者险", citation_ids=["chunk-a"], bundle=bundle, entailment=None, high_risk=True)
        self.assertEqual(decision.status.value, "safe_fallback")
        review = ReviewQueue()
        queued = validate_consultation_draft(
            answer="建议选择三者险", citation_ids=["chunk-a"], bundle=bundle,
            entailment=None, high_risk=True, human_review=review, request_id=req.request_id,
            review_context={"tenant_id": "tenant-secret", "subject_id": "subject-secret", "trace_id": "trace-secret"},
        )
        self.assertEqual(queued.status.value, "pending_human_review")
        serialized = str(review.payload)
        self.assertIn("answer_hash", review.payload)
        self.assertIn("tenant_id_hash", review.payload)
        self.assertIn("subject_id_hash", review.payload)
        self.assertNotIn("建议选择三者险", serialized)
        self.assertNotIn("tenant-secret", serialized)
        self.assertNotIn("subject-secret", serialized)

    def test_no_evidence_has_no_citation_authority(self):
        req = valid_request()
        bundle = StubHybridRetriever().retrieve(req)
        self.assertEqual(bundle.status, RetrievalStatus.NO_EVIDENCE)
        decision = validate_consultation_draft(answer="建议", citation_ids=[], bundle=bundle, entailment=Entailment(True))
        self.assertEqual(decision.status.value, "no_evidence")

    def test_output_dlp_blocks_vin_and_plate(self):
        _, bundle = self.valid_bundle()
        decision = validate_consultation_draft(
            answer="车辆LSVNV2182E1234567，车牌沪A12345，备用牌HU-A12345，建议选择三者险",
            citation_ids=["chunk-a"], bundle=bundle, entailment=Entailment(True),
        )
        self.assertEqual(decision.reason_code, "output_dlp_blocked")
        self.assertEqual(decision.status.value, "safe_fallback")

    def test_entailment_exception_fails_closed_after_claim_split(self):
        _, bundle = self.valid_bundle()
        decision = validate_consultation_draft(
            answer="第一项建议有证据。第二项建议仍需核对。",
            citation_ids=["chunk-a"], bundle=bundle, entailment=RaisingEntailment(),
        )
        self.assertEqual(decision.reason_code, "claim_entailment_unavailable")
        self.assertEqual(decision.status.value, "safe_fallback")

    def test_final_degraded_bundle_never_enters_generation(self):
        req = valid_request()
        bundle = VerifiedEvidenceBundle(req.request_id, RetrievalStatus.DEGRADED, reason_code="evidence_groups_missing")
        decision = validate_consultation_draft(
            answer="建议", citation_ids=[], bundle=bundle, entailment=Entailment(True),
        )
        self.assertEqual(decision.reason_code, "evidence_insufficient")
        self.assertEqual(decision.status.value, "no_evidence")


if __name__ == "__main__":
    unittest.main()
