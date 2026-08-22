"""Test runtime uses the explicit local invocation adapter."""

import os

os.environ.setdefault("AGENT_RUNTIME_MODE", "test")
os.environ.setdefault("AGENT_TENANT_ID", "test-tenant")
