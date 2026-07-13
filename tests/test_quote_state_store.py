from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.agent.agent_core.state import SessionState, StateStore


class QuoteStateStoreTests(unittest.TestCase):
    def test_same_session_id_is_isolated_by_user(self) -> None:
        with tempfile.TemporaryDirectory() as directory, patch(
            "services.agent.agent_core.state.redis", None
        ), patch.dict(
            "os.environ",
            {"STATE_STORE_PATH": str(Path(directory) / "sessions.json")},
        ):
            store = StateStore()
            first = SessionState(session_id="shared", user_id="100001")
            first.slots["plate_no"] = "<plate-a>"
            store.save(first)

            second = store.load("shared", "100002")

        self.assertEqual(second.user_id, "100002")
        self.assertNotIn("plate_no", second.slots)


if __name__ == "__main__":
    unittest.main()
