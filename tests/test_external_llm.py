from types import SimpleNamespace
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from nova import external_llm


class ExternalLlmTests(unittest.TestCase):
    def test_gemini_default_model_is_current_flash(self):
        self.assertEqual(external_llm.DEFAULT_GEMINI_MODEL, "gemini-3.8-flash")

    def test_gemini_output_limit_reserves_room_for_thinking(self):
        self.assertEqual(external_llm._gemini_output_limit(64, 0), (0, 64))
        self.assertEqual(external_llm._gemini_output_limit(512, 128), (128, 640))
        self.assertEqual(external_llm._gemini_output_limit(512, 384), (384, 896))
        self.assertEqual(external_llm._gemini_output_limit(512, -1), (-1, 2048))

    def test_gemini_response_text_falls_back_to_non_thought_parts(self):
        response = SimpleNamespace(
            text="",
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(thought=True, text="internal"),
                            SimpleNamespace(thought=False, text="NOVA Gemini 연결 정상"),
                        ]
                    )
                )
            ],
        )
        self.assertEqual(
            external_llm._gemini_response_text(response),
            "NOVA Gemini 연결 정상",
        )

    def test_codex_binary_uses_npm_global_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            fallback = Path(tmp) / ".npm-global" / "bin" / "codex"
            fallback.parent.mkdir(parents=True)
            fallback.write_text("#!/bin/sh\n", encoding="utf-8")
            with (
                patch("nova.external_llm.shutil.which", return_value=None),
                patch("nova.external_llm.Path.home", return_value=Path(tmp)),
            ):
                self.assertEqual(external_llm.codex_binary(), str(fallback))

    def test_codex_login_status_accepts_stderr_output(self):
        result = SimpleNamespace(
            returncode=0,
            stdout="",
            stderr="Logged in using ChatGPT\n",
        )
        with (
            patch("nova.external_llm.shutil.which", return_value="/usr/bin/codex"),
            patch("nova.external_llm.subprocess.run", return_value=result),
        ):
            self.assertTrue(external_llm.codex_logged_in())

    def test_codex_exec_places_global_approval_option_before_exec(self):
        result = SimpleNamespace(
            returncode=0,
            stdout="NOVA Codex 연결 정상",
            stderr="",
        )
        with (
            patch("nova.external_llm.codex_binary", return_value="/usr/bin/codex"),
            patch("nova.external_llm.codex_logged_in", return_value=True),
            patch("nova.external_llm.subprocess.run", return_value=result) as run,
        ):
            reply = external_llm.codex_complete(
                [{"role": "user", "content": "테스트"}],
                timeout=30,
            )

        self.assertEqual(reply, "NOVA Codex 연결 정상")
        command = run.call_args.args[0]
        self.assertLess(command.index("--ask-for-approval"), command.index("exec"))
        self.assertIn("--ephemeral", command)
        self.assertEqual(run.call_args.kwargs["timeout"], 30)

    def test_codex_exec_applies_model_and_reasoning(self):
        result = SimpleNamespace(
            returncode=0,
            stdout="설정 적용됨",
            stderr="",
        )
        with (
            patch("nova.external_llm.codex_binary", return_value="/usr/bin/codex"),
            patch("nova.external_llm.codex_logged_in", return_value=True),
            patch(
                "nova.external_llm.codex_model_options",
                return_value=[
                    {
                        "id": "gpt-6-luna",
                        "label": "GPT-6-Luna",
                        "reasoning_levels": ["low", "medium", "high", "xhigh", "max"],
                        "reasoning_selectable": True,
                    }
                ],
            ),
            patch("nova.external_llm.subprocess.run", return_value=result) as run,
        ):
            reply = external_llm.codex_complete(
                [{"role": "user", "content": "테스트"}],
                model="gpt-6-luna",
                reasoning_effort="high",
            )

        self.assertEqual(reply, "설정 적용됨")
        command = run.call_args.args[0]
        self.assertIn("--model", command)
        self.assertEqual(command[command.index("--model") + 1], "gpt-6-luna")
        self.assertIn("--config", command)
        self.assertIn(
            'model_reasoning_effort="high"',
            command,
        )

    def test_gemini_budget_maps_to_model_supported_levels(self):
        self.assertEqual(
            external_llm._gemini_level_for_budget("gemini-3.8-flash", 0),
            "low",
        )
        self.assertEqual(
            external_llm._gemini_level_for_budget("gemini-3.6-flash", 0),
            "minimal",
        )
        self.assertEqual(
            external_llm._gemini_level_for_budget("gemini-3.8-flash", -1),
            "high",
        )

    def test_provider_status_includes_codex_version_and_login_method(self):
        with (
            patch("nova.external_llm.codex_binary", return_value="/usr/bin/codex"),
            patch("nova.external_llm.codex_logged_in", return_value=True),
            patch("nova.external_llm.codex_version", return_value="codex-cli 0.160.1"),
            patch("nova.external_llm.gemini_available", return_value=False),
            patch("nova.external_llm.codex_model_options", return_value=[]),
        ):
            status = external_llm.provider_status()

        self.assertTrue(status["codex"]["installed"])
        self.assertTrue(status["codex"]["authenticated"])
        self.assertEqual(status["codex"]["version"], "codex-cli 0.160.1")
        self.assertEqual(status["codex"]["login_method"], "ChatGPT")
        self.assertIn("model", status["gemini"])
        self.assertIn("reasoning", status["gemini"])
        self.assertIn("model_options", status["codex"])


if __name__ == "__main__":
    unittest.main()
