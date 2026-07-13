from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services.agent.cli import _load_case_turns


class CliTests(unittest.TestCase):
    def test_case_file_json_and_jsonl_turn_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / "case.json"
            jsonl_path = Path(tmp) / "case.jsonl"
            json_path.write_text('{"turns":[{"message":"我要正式报价"},{"text":"确认"}]}', encoding="utf-8")
            jsonl_path.write_text(
                '{"message":"车牌沪A12345"}\n{"turns":[{"message":"确认"},{"text":"继续"}]}\n',
                encoding="utf-8",
            )

            self.assertEqual(_load_case_turns(json_path), ["我要正式报价", "确认"])
            self.assertEqual(_load_case_turns(jsonl_path), ["车牌沪A12345", "确认", "继续"])


if __name__ == "__main__":
    unittest.main()
