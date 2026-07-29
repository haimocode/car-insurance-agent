from __future__ import annotations

import unittest

from services.rag.query_plan import (
    CLAIMS_KNOWLEDGE_TYPES,
    CLAIMS_GENERAL_PROFILE,
    CLAIMS_LOSS_ASSESSMENT_PROFILE,
    DRIVER_ARRANGEMENT_PROFILE,
    NON_LISTED_DRIVER_CLAIM_PROFILE,
    POLICY_ENDORSEMENT_PROFILE,
    POLICY_RELOCATION_PROFILE,
    REGION_SELECTION_PROFILE,
    RAG_QUERY_POLICY_VERSION,
    build_contextual_rag_query_plan,
    build_rag_query_plan,
)


class RagQueryPlanTests(unittest.TestCase):
    def test_v7_overconclusion_queries_use_deterministic_boundary_profiles(self) -> None:
        cases = (
            (
                "保单没写指定司机，他们一个月开两三次。",
                "driver_arrangement", DRIVER_ARRANGEMENT_PROFILE,
            ),
            (
                "登记在老家，车一直在北京开，投保地区填哪个？",
                "underwriting_region_selection", REGION_SELECTION_PROFILE,
            ),
            (
                "下个月搬广州，保单要不要跟着改？",
                "policy_relocation_change", POLICY_RELOCATION_PROFILE,
            ),
            (
                "他有驾照，我的保单没写限定司机。",
                "non_listed_driver_claim", NON_LISTED_DRIVER_CLAIM_PROFILE,
            ),
            (
                "公司车换司机又调去成都，保单要改哪几项，今天能生效吗？",
                "policy_endorsement_clarification", POLICY_ENDORSEMENT_PROFILE,
            ),
        )
        for query, target, profile in cases:
            with self.subTest(query=query):
                plan = build_rag_query_plan(query)
                self.assertEqual(target, plan.target)
                self.assertEqual(profile, plan.relevance_profile)
                self.assertTrue(plan.required_evidence_groups)
                self.assertEqual(plan, build_rag_query_plan(query))

    def test_v7_contextual_followups_keep_the_established_boundary_profile(self) -> None:
        cases = (
            ("系统只让我选一个城市。", REGION_SELECTION_PROFILE),
            ("牌照暂时不迁，车会一直在广州开。", POLICY_RELOCATION_PROFILE),
            ("用途没变，还是公司日常办事。", POLICY_ENDORSEMENT_PROFILE),
        )
        for query, prior_profile in cases:
            with self.subTest(query=query):
                plan = build_contextual_rag_query_plan(query, prior_profile)
                self.assertEqual(prior_profile, plan.relevance_profile)
                self.assertTrue(plan.reason_code.startswith("context_"))

    def test_claims_query_expands_retrieval_only(self) -> None:
        query = "维修后发现还有暗伤，能不能申请补充定损？"
        plan = build_rag_query_plan(query)

        self.assertEqual(query, plan.original_query)
        self.assertNotEqual(query, plan.retrieval_query)
        self.assertIn("维修后发现还有暗伤", plan.retrieval_query)
        self.assertIn("损失程度证明资料", plan.retrieval_query)
        self.assertIn("重新核定", plan.retrieval_query)
        self.assertEqual("claims_loss_assessment", plan.domain)
        self.assertEqual(CLAIMS_KNOWLEDGE_TYPES, plan.knowledge_types)
        self.assertEqual(CLAIMS_LOSS_ASSESSMENT_PROFILE, plan.relevance_profile)
        self.assertEqual("loss_assessment", plan.target)
        self.assertEqual(RAG_QUERY_POLICY_VERSION, plan.policy_version)

    def test_loss_assessment_synonyms_are_deterministic(self) -> None:
        for query in (
            "保险公司核损后发现新的损失还能补充材料吗？",
            "维修拆解后发现暗伤还要做什么？",
        ):
            with self.subTest(query=query):
                first = build_rag_query_plan(query)
                self.assertEqual(first, build_rag_query_plan(query))
                self.assertEqual("claims_loss_assessment_query_expanded", first.reason_code)

    def test_general_claims_never_injects_supplemental_loss_assessment(self) -> None:
        for query in ("事故后怎么报案理赔？", "保险理赔还需要补充材料吗？"):
            with self.subTest(query=query):
                plan = build_rag_query_plan(query)
                self.assertEqual("claims_general", plan.domain)
                self.assertEqual(CLAIMS_GENERAL_PROFILE, plan.relevance_profile)
                self.assertNotIn("补充定损", plan.retrieval_query)
                self.assertNotIn("损失程度证明资料", plan.retrieval_query)

    def test_claim_targets_add_query_specific_evidence_groups(self) -> None:
        contact = build_rag_query_plan("报案电话多少？")
        self.assertEqual("claim_contact", contact.target)
        self.assertIn(("电话", "热线", "联系方式", "客服电话", "联系号码"), contact.required_evidence_groups)

        report = build_rag_query_plan("事故后怎么报案理赔？")
        self.assertEqual("claim_report_process", report.target)
        self.assertIn("报案", report.required_evidence_groups[-1])

        application = build_rag_query_plan("保险理赔需要提交什么材料？")
        self.assertEqual("claim_application", application.target)
        self.assertEqual(("申请", "请求"), application.required_evidence_groups[-2])
        self.assertEqual(("资料", "证明", "核定"), application.required_evidence_groups[-1])

        liability = build_rag_query_plan("交通事故责任怎么划分？")
        self.assertEqual("claims_liability", liability.domain)
        self.assertEqual("liability_determination", liability.target)

    def test_plan_and_quote_queries_are_not_claims_expanded(self) -> None:
        for query in ("新能源车怎么买车险？", "我要正式报价", "三者险保额怎么选？"):
            with self.subTest(query=query):
                plan = build_rag_query_plan(query)
                self.assertNotIn(plan.domain, {"claims_loss_assessment", "claims_general", "claims_liability"})
                self.assertEqual((), plan.knowledge_types)
                self.assertNotIn("车险理赔补充定损", plan.retrieval_query)

    def test_unmapped_general_topic_is_fail_closed_profile(self) -> None:
        plan = build_rag_query_plan("这个怎么处理？")
        self.assertEqual("unmapped", plan.domain)
        self.assertEqual("unmapped_insurance_topic_v1", plan.relevance_profile)
        self.assertEqual((), plan.required_evidence_groups)

    def test_ambiguous_claim_words_do_not_select_claims_profiles(self) -> None:
        for query in (
            "道路交通事故造成财产损失如何协商损害赔偿？",
            "定损员工资多少？",
            "维修后怎样保养车辆？",
            "医疗事故责任怎么划分？",
            "生产事故责任如何认定？",
            "校园事故责任怎么划分？",
        ):
            with self.subTest(query=query):
                plan = build_rag_query_plan(query)
                self.assertEqual("unmapped", plan.domain)
                self.assertEqual("unmapped_insurance_topic_v1", plan.relevance_profile)

    def test_staffing_targets_are_out_of_scope_before_claim_domain_selection(self) -> None:
        for query in (
            "事故定损员工资多少？", "交通事故定损员怎么考证？", "理赔员工资多少？",
            "保险公司赔偿部门怎么招聘？",
        ):
            with self.subTest(query=query):
                plan = build_rag_query_plan(query)
                self.assertEqual("out_of_scope", plan.target)
                self.assertEqual("unmapped", plan.domain)

    def test_explicit_focus_is_composed_before_claims_expansion(self) -> None:
        query = "保费不是重点，我真正想问的是维修后发现暗伤怎么补充定损？"
        plan = build_rag_query_plan(query)
        self.assertEqual("claims_loss_assessment", plan.domain)
        self.assertIn("维修后发现暗伤怎么补充定损", plan.retrieval_query)
        self.assertNotIn("保费不是重点", plan.retrieval_query)


if __name__ == "__main__":
    unittest.main()
