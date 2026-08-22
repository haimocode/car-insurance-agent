import unittest

from services.agent.agent_core.consultation import DecisionContextAssembler, QueryRewriter
from services.agent.agent_core.contracts import InvocationEnvelope
from services.rag.retrieval_profile import build_contextual_retrieval_profile


class A1RetrievalProfileTests(unittest.TestCase):
    def test_profile_is_server_bounded_and_contextual(self):
        profile = build_contextual_retrieval_profile("电车车损险怎么选", "")
        self.assertTrue(profile.relevance_profile)
        self.assertTrue(profile.required_evidence_groups is not None)
        envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
        context = DecisionContextAssembler()(envelope)
        rewrite = QueryRewriter().rewrite("我的手机号13800138000，车损险怎么选", context=context)
        self.assertNotIn("13800138000", rewrite.semantic_query)
        self.assertNotIn("13800138000", rewrite.lexical_query)

    def test_rewrite_validator_rejects_filter_injection(self):
        envelope = InvocationEnvelope.trusted(session_id="s", subject_id="u", tenant_id="t")
        context = DecisionContextAssembler()(envelope)
        with self.assertRaises(ValueError):
            rewrite = QueryRewriter().rewrite("tenant_id=other", context=context)
            from services.agent.agent_core.consultation import RewriteValidator
            RewriteValidator().validate(rewrite, context=context)


if __name__ == "__main__":
    unittest.main()
