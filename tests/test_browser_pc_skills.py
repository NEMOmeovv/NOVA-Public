from __future__ import annotations

import unittest
from unittest.mock import patch

from nova.services.approval_service import (
    execute_approval,
    request_approval,
)
from nova.services.scheduled_workflow import execute_scheduled_workflow
from nova.services.skill_planner import retrieve_skill_candidates
from nova.skills.registry import public_registry, validate_skill_call
from nova.skills.router import execute_agent_tool


class BrowserAndPcSkillTests(unittest.TestCase):
    def test_registry_exposes_browser_and_approval_metadata(self):
        registry = {item["id"]: item for item in public_registry()}

        self.assertIn("echo_browser_open", registry)
        self.assertIn("echo_browser_read", registry)
        self.assertIn("pc_file_write", registry)
        self.assertEqual(registry["pc_file_write"]["approval"], "always")
        self.assertTrue(registry["pc_file_write"]["side_effect"])

    def test_pc_file_write_boolean_argument_is_validated(self):
        args = validate_skill_call(
            "pc_file_write",
            {
                "path": r"C:\Users\ExampleUser\Desktop\note.txt",
                "content": "hello",
                "overwrite": True,
            },
        )
        self.assertTrue(args["overwrite"])

        with self.assertRaisesRegex(ValueError, "boolean"):
            validate_skill_call(
                "pc_file_write",
                {
                    "path": "note.txt",
                    "overwrite": "yes",
                },
            )

    def test_skill_retrieval_finds_browser_open_and_read(self):
        result = retrieve_skill_candidates(
            [
                {
                    "role": "user",
                    "content": "https://example.com 사이트 열고 페이지 읽어줘",
                }
            ]
        )

        self.assertIn("echo_browser_open", result["candidates"])
        self.assertIn("echo_browser_read", result["candidates"])

    def test_browser_open_routes_through_echo(self):
        with patch(
            "nova.skills.router.browser_open",
            return_value={
                "target": {
                    "id": "abc",
                    "title": "Example",
                    "url": "https://example.com",
                }
            },
        ) as browser_open:
            result = execute_agent_tool(
                "echo_browser_open",
                {"url": "https://example.com"},
            )

        browser_open.assert_called_once_with("https://example.com")
        self.assertEqual(result["skill"], "echo_browser_open")
        self.assertIn("example.com", result["reply"])

    def test_browser_read_routes_through_echo(self):
        with patch(
            "nova.skills.router.browser_read",
            return_value={
                "target": {
                    "id": "abc",
                    "title": "Example",
                    "url": "https://example.com",
                },
                "text": "Visible page text",
                "truncated": False,
            },
        ) as browser_read:
            result = execute_agent_tool(
                "echo_browser_read",
                {"target_id": "abc", "max_chars": 5000},
            )

        browser_read.assert_called_once_with("abc", max_chars=5000)
        self.assertIn("Visible page text", result["reply"])

    def test_pc_write_never_reaches_atlas_before_approval(self):
        with (
            patch(
                "nova.skills.router.request_approval",
                return_value={
                    "approval_id": "approve_test",
                    "skill": "pc_file_write",
                    "summary": "create note",
                    "status": "pending",
                    "expires_in_seconds": 300,
                },
            ) as approval,
            patch(
                "nova.skills.router.atlas_write_text_file"
            ) as atlas_write,
        ):
            result = execute_agent_tool(
                "pc_file_write",
                {
                    "path": r"C:\Users\ExampleUser\Desktop\note.txt",
                    "content": "hello",
                    "overwrite": False,
                },
                trace_id="trace-1",
            )

        approval.assert_called_once()
        atlas_write.assert_not_called()
        self.assertTrue(result["data"]["approval_required"])

    def test_pc_write_calls_atlas_only_after_approval(self):
        with patch(
            "nova.skills.router.atlas_write_text_file",
            return_value={
                "ok": True,
                "path": r"C:\Users\ExampleUser\Desktop\note.txt",
            },
        ) as atlas_write:
            result = execute_agent_tool(
                "pc_file_write",
                {
                    "path": r"C:\Users\ExampleUser\Desktop\note.txt",
                    "content": "hello",
                    "overwrite": False,
                },
                approval_granted=True,
                trace_id="trace-2",
            )

        atlas_write.assert_called_once_with(
            r"C:\Users\ExampleUser\Desktop\note.txt",
            "hello",
            overwrite=False,
        )
        self.assertTrue(result["data"]["ok"])

    def test_approval_is_one_time_and_executes_frozen_args(self):
        approval = request_approval(
            "pc_file_write",
            {
                "path": r"C:\Users\ExampleUser\Desktop\frozen.txt",
                "content": "frozen",
                "overwrite": False,
            },
            summary="frozen action",
            trace_id="trace-frozen",
        )

        with patch(
            "nova.skills.router.execute_agent_tool",
            return_value={
                "skill": "pc_file_write",
                "reply": "done",
                "data": {"ok": True},
            },
        ) as execute:
            result = execute_approval(approval["approval_id"])

        execute.assert_called_once_with(
            "pc_file_write",
            {
                "path": r"C:\Users\ExampleUser\Desktop\frozen.txt",
                "content": "frozen",
                "overwrite": False,
            },
            approval_granted=True,
            trace_id="trace-frozen",
        )
        self.assertTrue(result["ok"])

        with self.assertRaisesRegex(ValueError, "이미 처리"):
            execute_approval(approval["approval_id"])

    def test_workflow_pauses_before_followup_when_approval_is_required(self):
        steps = [
            {
                "action": "pc_file_write",
                "args": {
                    "path": r"C:\Users\ExampleUser\Desktop\note.txt",
                    "content": "hello",
                    "overwrite": False,
                },
            },
            {
                "action": "discord_notify",
                "args": {"message": "file done"},
            },
        ]

        with patch(
            "nova.skills.router.send_discord_notification"
        ) as notify:
            result = execute_scheduled_workflow(
                steps,
                trace_id="trace-pause",
            )

        notify.assert_not_called()
        self.assertTrue(result["approval_required"])
        self.assertEqual(
            [step["action"] for step in result["remaining_steps"]],
            ["discord_notify"],
        )


if __name__ == "__main__":
    unittest.main()
