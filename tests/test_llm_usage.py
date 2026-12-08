from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.services import llm_usage


class _Usage:
    prompt_token_count = 120
    candidates_token_count = 40
    thoughts_token_count = 10
    cached_content_token_count = 5
    total_token_count = 170


class LlmUsageTests(unittest.TestCase):
    def setUp(self):
        self._old_db = llm_usage.DB_PATH
        self._tmp = tempfile.TemporaryDirectory()
        llm_usage.DB_PATH = Path(self._tmp.name) / "usage.db"
        llm_usage.init_llm_usage_db()

    def tearDown(self):
        llm_usage.DB_PATH = self._old_db
        self._tmp.cleanup()

    def test_gemini_usage_is_recorded(self):
        llm_usage.record_gemini_usage("gemini-test", _Usage())
        status = llm_usage.gemini_usage_status()
        self.assertFalse(status["remaining_available"])
        self.assertEqual(status["totals"]["requests"], 1)
        self.assertEqual(status["totals"]["total_tokens"], 170)
        self.assertEqual(status["models"][0]["model"], "gemini-test")

    def test_codex_usage_cache(self):
        sample = {
            "available": True,
            "remaining_available": True,
            "primary": {
                "used_percent": 25,
                "remaining_percent": 75,
            },
        }
        old_cache = llm_usage._codex_cache
        old_cache_at = llm_usage._codex_cache_at
        llm_usage._codex_cache = None
        llm_usage._codex_cache_at = 0.0
        try:
            with patch(
                "nova.services.llm_usage._codex_rpc_rate_limits",
                return_value=sample,
            ) as read:
                first = llm_usage.codex_usage_status()
                second = llm_usage.codex_usage_status()
            self.assertEqual(first["primary"]["remaining_percent"], 75)
            self.assertEqual(second["primary"]["remaining_percent"], 75)
            read.assert_called_once()
        finally:
            llm_usage._codex_cache = old_cache
            llm_usage._codex_cache_at = old_cache_at


if __name__ == "__main__":
    unittest.main()
