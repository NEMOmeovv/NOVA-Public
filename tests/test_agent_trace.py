from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.services import agent_trace, automation_service, plain_chat_service


class AgentTraceTests(unittest.TestCase):
    def test_trace_event_is_structured_and_bounded(self):
        with (
            patch("nova.services.agent_trace._ensure_handler"),
            patch("nova.services.agent_trace._LOGGER.info") as info,
        ):
            agent_trace.trace_event(
                "agent.plan",
                "req-123",
                decision="workflow",
                skills=["pc_shutdown", "wait_pc_offline", "discord_notify"],
                detail="x" * 1000,
            )

        raw = info.call_args.args[0]
        payload = json.loads(raw)
        self.assertEqual(payload["event"], "agent.plan")
        self.assertEqual(payload["trace_id"], "req-123")
        self.assertEqual(payload["decision"], "workflow")
        self.assertEqual(
            payload["skills"],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )
        self.assertEqual(len(payload["detail"]), 500)

    def test_request_id_flows_from_plan_into_workflow_trace(self):
        semantic_plan = {
            "decision": "workflow",
            "summary": "종료 확인 후 알림",
            "schedule": {
                "kind": "none",
                "delay_seconds": 0,
                "run_at": "",
                "time_of_day": "",
            },
            "steps": [
                {"skill": "pc_shutdown", "args": {}},
                {
                    "skill": "wait_pc_offline",
                    "args": {"timeout_seconds": 180},
                },
                {
                    "skill": "discord_notify",
                    "args": {"message": "종료 완료"},
                },
            ],
        }

        def fake_execute(name, args, **_kwargs):
            data = {"ok": True}
            if name == "wait_pc_offline":
                data["offline"] = True
            return {"skill": name, "reply": name, "data": data}

        with (
            patch(
                "nova.services.automation_service.plan_skill_request",
                return_value=semantic_plan,
            ),
            patch(
                "nova.skills.router.execute_agent_tool",
                side_effect=fake_execute,
            ),
            patch(
                "nova.services.automation_service.trace_event"
            ) as plan_trace,
            patch(
                "nova.services.scheduled_workflow.trace_event"
            ) as workflow_trace,
        ):
            result = automation_service.handle_automation_chat(
                [{"role": "user", "content": "컴퓨터 끄고 껐다고 디코 보내"}],
                force_semantic=True,
                reasoning_budget_tokens=-1,
                request_id="req-e2e-1",
            )

        self.assertEqual(result["skill"], "workflow")
        self.assertEqual(
            [call.args[0] for call in plan_trace.call_args_list],
            ["agent.plan_start", "agent.plan"],
        )
        self.assertTrue(
            all(call.args[1] == "req-e2e-1" for call in plan_trace.call_args_list)
        )
        self.assertTrue(workflow_trace.call_args_list)
        self.assertTrue(
            all(
                call.args[1] == "req-e2e-1"
                for call in workflow_trace.call_args_list
            )
        )
        events = [call.args[0] for call in workflow_trace.call_args_list]
        self.assertEqual(events[0], "workflow.start")
        self.assertEqual(events[-1], "workflow.finish")
        self.assertEqual(events.count("workflow.step_result"), 3)

    def test_read_trace_events_filters_exact_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "agent_trace.log"
            rows = [
                {"event": "agent.plan", "trace_id": "req-a", "decision": "tool"},
                {"event": "agent.plan", "trace_id": "req-b", "decision": "no_tool"},
                {"event": "workflow.finish", "trace_id": "req-a", "ok": True},
            ]
            path.write_text(
                "\n".join(json.dumps(row) for row in rows) + "\n",
                encoding="utf-8",
            )
            with patch.object(agent_trace, "TRACE_FILE", path):
                events = agent_trace.read_trace_events("req-a")

        self.assertEqual(
            [item["event"] for item in events],
            ["agent.plan", "workflow.finish"],
        )

    def test_plain_chat_emits_reasoning_activity_trace(self):
        messages = [{"role": "user", "content": "배열 포인터 차이 설명해줘"}]
        reasoning = {
            "budget": 128,
            "answer_tokens": 512,
            "timeout_seconds": 60,
        }

        with (
            patch(
                "nova.services.plain_chat_service.fast_contextual_reply",
                return_value=None,
            ),
            patch(
                "nova.services.plain_chat_service.is_contextual_followup",
                return_value=False,
            ),
            patch(
                "nova.services.plain_chat_service.retrieve_context",
                return_value=[],
            ),
            patch(
                "nova.services.plain_chat_service.search_conversation_logs",
                return_value=[],
            ),
            patch(
                "nova.services.plain_chat_service.chat",
                return_value="설명",
            ),
            patch(
                "nova.services.plain_chat_service.stage_turn",
            ),
            patch(
                "nova.services.plain_chat_service.should_compact",
                return_value=False,
            ),
            patch(
                "nova.services.plain_chat_service.trace_event",
            ) as trace,
        ):
            response, compact = plain_chat_service.process_plain_chat(
                messages,
                latest_user="배열 포인터 차이 설명해줘",
                session_id=None,
                mode="balanced",
                reasoning=reasoning,
                request_id="req-chat-1",
            )

        self.assertFalse(compact)
        self.assertEqual(response["reply"], "설명")
        events = [call.args[0] for call in trace.call_args_list]
        self.assertEqual(
            events,
            [
                "chat.commentary",
                "chat.context_start",
                "chat.context_ready",
                "chat.generate_start",
                "chat.finish",
            ],
        )
        self.assertTrue(
            all(call.args[1] == "req-chat-1" for call in trace.call_args_list)
        )

    def test_dashboard_contains_live_agent_process_panel(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "nova/web/templates/index.html").read_text()
        js = (root / "nova/web/static/js/dashboard.js").read_text()
        css = (root / "nova/web/static/css/dashboard.css").read_text()

        self.assertIn('id="agentProcessLog"', html)
        self.assertIn('id="agentProcessStatus"', html)
        self.assertIn("/api/chat/trace/", js)
        self.assertIn(
            "const traceGeneration = startAgentProcessPolling(requestId);",
            js,
        )
        self.assertNotIn("const skillMode =", js)
        self.assertIn("Reasoning Activity", html)
        self.assertIn("chat.generate_start", js)
        self.assertIn('id="slashCommandMenu"', html)
        self.assertIn('command: "/skill"', js)
        self.assertIn("handleSlashCommandKeydown", js)
        self.assertIn('event.key === "ArrowDown"', js)
        self.assertIn(".slash-command-menu", css)
        self.assertIn(".agent-process-panel", css)


if __name__ == "__main__":
    unittest.main()
