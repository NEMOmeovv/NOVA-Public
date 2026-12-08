"""Global reasoning setting regression tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from nova import reasoning_config
from nova.main import app
from nova.services import chat_service
from nova.services import lucid_note_generation
from nova.tasks import planner


class GlobalReasoningTests(unittest.TestCase):
    def setUp(self):
        self._original_path = reasoning_config.CONFIG_PATH
        self._tmp = tempfile.TemporaryDirectory()
        reasoning_config.CONFIG_PATH = Path(self._tmp.name) / "reasoning.json"

    def tearDown(self):
        reasoning_config.CONFIG_PATH = self._original_path
        self._tmp.cleanup()

    def test_reasoning_mode_persists_globally(self):
        self.assertEqual(reasoning_config.get_reasoning_mode(), "balanced")
        reasoning_config.set_reasoning_mode("deep")
        self.assertEqual(reasoning_config.get_reasoning_mode(), "deep")
        mode, profile = reasoning_config.reasoning_profile()
        self.assertEqual(mode, "deep")
        self.assertEqual(profile["budget"], 384)

    def test_chat_uses_global_mode_when_request_has_no_override(self):
        reasoning_config.set_reasoning_mode("max")
        messages = [{"role": "user", "content": "설명해줘"}]
        with (
            patch("nova.services.chat_service.handle_schedule_chat", return_value=None),
            patch("nova.services.chat_service.fast_contextual_reply", return_value=None),
            patch("nova.services.chat_service.retrieve_context", return_value=[]),
            patch("nova.services.chat_service.search_conversation_logs", return_value=[]),
            patch("nova.services.chat_service.should_consider_tool", return_value=False),
            patch("nova.services.chat_service.chat", return_value="답변") as chat,
            patch("nova.services.chat_service.stage_turn"),
            patch("nova.services.chat_service.should_compact", return_value=False),
        ):
            response, _ = chat_service.process_chat(messages, session_id="global-test")

        self.assertEqual(response["reasoning_mode"], "max")
        self.assertEqual(chat.call_args.kwargs["reasoning_budget_tokens"], -1)
        self.assertEqual(chat.call_args.kwargs["timeout_seconds"], 540)

    def test_lucid_generation_uses_global_reasoning(self):
        valid_json = (
            '{"title":"테스트","summary":"요약",'
            '"sections":[{"heading":"내용","content":"본문"}],"tags":[]}'
        )
        with (
            patch(
                "nova.services.lucid_note_generation.current_reasoning_profile",
                return_value={
                    "budget": 384,
                    "answer_tokens": 1024,
                    "timeout_seconds": 300,
                },
            ),
            patch(
                "nova.services.lucid_note_generation.complete",
                return_value=valid_json,
            ) as complete,
            patch(
                "nova.services.lucid_note_generation.get_provider",
                return_value="local",
            ),
        ):
            result = lucid_note_generation.generate_note_data("free", "정리해줘")

        self.assertEqual(result["provider"], "local")
        self.assertEqual(complete.call_args.kwargs["reasoning_budget_tokens"], 384)
        self.assertEqual(complete.call_args.kwargs["timeout_seconds"], 300)

    def test_reasoning_api_reads_and_updates_global_mode(self):
        client = TestClient(app)
        try:
            with patch(
                "nova.controllers.chat_controller.require_user",
                return_value={"id": 1},
            ):
                first = client.get("/api/reasoning")
                self.assertEqual(first.status_code, 200)
                self.assertEqual(first.json()["mode"], "balanced")

                updated = client.post(
                    "/api/reasoning",
                    json={"mode": "deep"},
                )
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(updated.json()["mode"], "deep")
                self.assertEqual(
                    reasoning_config.get_reasoning_mode(),
                    "deep",
                )
        finally:
            client.close()

    def test_task_planner_uses_global_reasoning(self):
        planned = (
            '{"title":"작업","steps":['
            '{"title":"확인","instruction":"확인","kind":"reason"},'
            '{"title":"정리","instruction":"정리","kind":"reason"}]}'
        )
        with (
            patch(
                "nova.tasks.planner.current_reasoning_profile",
                return_value={
                    "budget": -1,
                    "answer_tokens": 1536,
                    "timeout_seconds": 540,
                },
            ),
            patch("nova.tasks.planner.complete", return_value=planned) as complete,
        ):
            result = planner.plan_task("테스트 작업")

        self.assertEqual(result["title"], "작업")
        self.assertEqual(complete.call_args.kwargs["reasoning_budget_tokens"], -1)
        self.assertEqual(complete.call_args.kwargs["timeout_seconds"], 540)


if __name__ == "__main__":
    unittest.main()
