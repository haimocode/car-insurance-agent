import unittest

from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter, build_retrieval_request
from services.agent.agent_core.contracts import InvocationEnvelope
from services.rag.retrieval_profile import build_retrieval_profile


class RetrievalRequestContractTests(unittest.TestCase):
    def test_request_contains_trusted_filters_and_versions(self):
        envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t", carrier="carrier-a")
        context = DecisionContextAssembler()(envelope)
        rewrite = QueryRewriter().rewrite("三者险保额", context=context)
        request = build_retrieval_request(envelope, rewrite, context=context, corpus_version="c1", manifest_version="m1")
        self.assertEqual(request.hard_filters["tenant_id"], "t")
        self.assertEqual(request.hard_filters["carrier"], "carrier-a")
        self.assertEqual((request.corpus_version, request.manifest_version), ("c1", "m1"))

    def test_profile_required_groups_are_used_as_sufficiency_policy(self):
        profile = build_retrieval_profile("交强险责任限额")
        self.assertIsInstance(profile.required_evidence_groups, tuple)


if __name__ == "__main__":
    unittest.main()
