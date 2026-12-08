"""LLM provider/model/reasoning configuration tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nova import llm_provider_config as config


class LlmProviderConfigTests(unittest.TestCase):
    def setUp(self):
        self._original_path = config.CONFIG_PATH
        self._tmp = tempfile.TemporaryDirectory()
        config.CONFIG_PATH = Path(self._tmp.name) / "llm_provider.json"

    def tearDown(self):
        config.CONFIG_PATH = self._original_path
        self._tmp.cleanup()

    def test_defaults_are_backward_compatible(self):
        data = config.get_llm_config()
        self.assertEqual(data["provider"], "local")
        self.assertEqual(data["gemini"]["model"], "gemini-3.8-flash")
        self.assertEqual(data["gemini"]["reasoning"], "medium")
        self.assertEqual(data["codex"]["model"], "auto")
        self.assertEqual(data["codex"]["reasoning"], "auto")

    def test_provider_and_model_settings_persist_together(self):
        config.update_llm_config(
            provider="gemini",
            gemini_model="gemini-3.5-flash-lite",
            gemini_reasoning="minimal",
            codex_model="gpt-6-luna",
            codex_reasoning="high",
        )
        data = config.get_llm_config()

        self.assertEqual(data["provider"], "gemini")
        self.assertEqual(data["gemini"]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(data["gemini"]["reasoning"], "minimal")
        self.assertEqual(data["codex"]["model"], "gpt-6-luna")
        self.assertEqual(data["codex"]["reasoning"], "high")

    def test_switching_gemini_model_repairs_unsupported_reasoning(self):
        config.update_llm_config(
            gemini_model="gemini-3.6-flash",
            gemini_reasoning="minimal",
        )
        data = config.update_llm_config(gemini_model="gemini-3.8-flash")
        self.assertEqual(data["gemini"]["reasoning"], "medium")

    def test_rejects_reasoning_not_supported_by_selected_gemini_model(self):
        with self.assertRaisesRegex(ValueError, "지원하지 않는"):
            config.update_llm_config(
                gemini_model="gemini-3.8-flash",
                gemini_reasoning="minimal",
            )


if __name__ == "__main__":
    unittest.main()
