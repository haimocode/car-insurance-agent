from __future__ import annotations

import unittest

from services.agent.agent_core.tools import BusinessToolRegistry, ToolCall, ToolContext


class ToolAuthorizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tools = BusinessToolRegistry()

    def test_query_policy_requires_trusted_context(self) -> None:
        result = self.tools.call(ToolCall("query_policy", {"plate_no": "粤A12345"}), {})
        self.assertFalse(result.success)
        self.assertEqual("authorization_denied", result.data["tool_error"])
        self.assertNotIn("DEMO-POLICY", result.observation)

    def test_query_policy_rejects_cross_subject_claim(self) -> None:
        context = ToolContext("u-1", tenant_id="tenant-a", scopes=frozenset({"policy:read"}), authn_level="authenticated")
        result = self.tools.call(ToolCall("query_policy", {"subject_id": "u-2"}), {}, context)
        self.assertFalse(result.success)
        self.assertEqual("cross_subject_request", result.data["reason_code"])

    def test_query_policy_rejects_cross_tenant_and_missing_scope(self) -> None:
        scoped = ToolContext("u-1", tenant_id="tenant-a", scopes=frozenset({"policy:read"}), authn_level="authenticated")
        cross_tenant = self.tools.call(ToolCall("query_policy", {"tenant_id": "tenant-b"}), {}, scoped)
        self.assertFalse(cross_tenant.success)
        self.assertEqual("cross_tenant_request", cross_tenant.data["reason_code"])

        no_scope = ToolContext("u-1", tenant_id="tenant-a", scopes=frozenset(), authn_level="authenticated")
        denied = self.tools.call(ToolCall("query_policy", {}), {}, no_scope)
        self.assertFalse(denied.success)
        self.assertEqual("insufficient_authorization", denied.data["reason_code"])

    def test_query_policy_allows_authenticated_subject(self) -> None:
        context = ToolContext("u-1", tenant_id="tenant-a", scopes=frozenset({"policy:read"}), authn_level="authenticated")
        result = self.tools.call(ToolCall("query_policy", {}), {}, context)
        self.assertTrue(result.success)

    def test_every_business_tool_requires_its_own_scope(self) -> None:
        context = ToolContext("u-1", tenant_id="tenant-a", scopes=frozenset({"policy:read"}), authn_level="authenticated")
        for tool_name in ("bind_vehicle", "quote", "ocr", "create_order_link"):
            with self.subTest(tool=tool_name):
                result = self.tools.call(ToolCall(tool_name, {}), {}, context)
                self.assertFalse(result.success)
                self.assertEqual("insufficient_authorization", result.data["reason_code"])


if __name__ == "__main__":
    unittest.main()
