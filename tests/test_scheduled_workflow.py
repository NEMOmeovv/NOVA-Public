from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova import scheduler
from nova.services import scheduled_workflow


class ScheduledWorkflowTests(unittest.TestCase):
    def setUp(self):
        self._old_db = scheduler.DB_PATH
        self._tmp = tempfile.TemporaryDirectory()
        scheduler.DB_PATH = Path(self._tmp.name) / "scheduler.db"
        scheduler.init_scheduler_db()

    def tearDown(self):
        scheduler.DB_PATH = self._old_db
        self._tmp.cleanup()

    def test_registry_planner_creates_ordered_workflow(self):
        semantic_plan = {
            "decision": "workflow",
            "summary": "PC 켜기 후 알림",
            "schedule": {
                "kind": "none",
                "delay_seconds": 0,
                "run_at": "",
                "time_of_day": "",
            },
            "steps": [
                {"skill": "pc_wake", "args": {}},
                {
                    "skill": "discord_notify",
                    "args": {"message": "준비됐습니다"},
                },
            ],
        }
        with patch(
            "nova.services.skill_planner.plan_skill_request",
            return_value=semantic_plan,
        ) as planner:
            steps = scheduled_workflow.plan_scheduled_workflow(
                "컴퓨터 켜고 디코로 준비됐습니다 라고 보내줘"
            )

        self.assertEqual(
            [step["action"] for step in steps],
            ["pc_wake", "discord_notify"],
        )
        self.assertEqual(
            steps[1]["args"]["message"],
            "준비됐습니다",
        )
        planner.assert_called_once()

    def test_scheduler_persists_validator_inserted_state_check(self):
        task = scheduler.create_task(
            title="종료 후 알림",
            prompt="컴퓨터 끄고 껐다고 디코 보내",
            schedule_type="once",
            run_at="2099-01-01T07:00:00+09:00",
            notify_discord=False,
            workflow_steps=[
                {"action": "pc_shutdown", "args": {}},
                {
                    "action": "discord_notify",
                    "args": {"message": "종료 완료"},
                },
            ],
        )

        self.assertEqual(
            [step["action"] for step in task["workflow_steps"]],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )

    def test_manual_workflow_persists_in_scheduler(self):
        steps = [
            {"action": "pc_wake", "args": {}},
            {
                "action": "discord_notify",
                "args": {"message": "기상 시간입니다"},
            },
        ]
        task = scheduler.create_task(
            title="아침 시작",
            prompt="",
            schedule_type="once",
            run_at="2099-01-01T07:00:00+09:00",
            notify_discord=False,
            workflow_steps=steps,
        )
        self.assertEqual(task["workflow_steps"], steps)
        self.assertEqual(
            task["prompt"],
            scheduled_workflow.workflow_summary(steps),
        )

    def test_workflow_executes_steps_in_order(self):
        order = []

        def fake_execute(name, args, **_kwargs):
            order.append(name)
            return {
                "skill": name,
                "reply": name,
                "data": {"ok": True},
            }

        with patch(
            "nova.skills.router.execute_agent_tool",
            side_effect=fake_execute,
        ):
            result = scheduled_workflow.execute_scheduled_workflow(
                [
                    {"action": "pc_wake", "args": {}},
                    {
                        "action": "discord_notify",
                        "args": {"message": "완료"},
                    },
                ]
            )

        self.assertTrue(result["ok"])
        self.assertEqual(order, ["pc_wake", "discord_notify"])

    def test_workflow_stops_after_failed_step(self):
        calls = []

        def fake_execute(name, args, **_kwargs):
            calls.append(name)
            if name == "pc_wake":
                raise RuntimeError("WOL failed")
            return {"skill": name, "reply": name, "data": {"ok": True}}

        with patch(
            "nova.skills.router.execute_agent_tool",
            side_effect=fake_execute,
        ):
            with self.assertRaisesRegex(RuntimeError, "Step #1"):
                scheduled_workflow.execute_scheduled_workflow(
                    [
                        {"action": "pc_wake", "args": {}},
                        {
                            "action": "discord_notify",
                            "args": {"message": "should not send"},
                        },
                    ]
                )
        self.assertEqual(calls, ["pc_wake"])

    def test_validator_inserts_offline_check_only_when_completion_is_required(self):
        steps = [
            {"action": "pc_shutdown", "args": {}},
            {
                "action": "discord_notify",
                "args": {"message": "종료 완료"},
            },
        ]

        validated = scheduled_workflow.validate_workflow_steps(
            steps,
            source_text="컴퓨터 끄고, 껐다고 디코 보내",
        )

        self.assertEqual(
            [step["action"] for step in validated],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )

    def test_validator_does_not_overconstrain_independent_followup(self):
        steps = [
            {"action": "pc_wake", "args": {}},
            {
                "action": "discord_notify",
                "args": {"message": "일어날 시간"},
            },
        ]

        validated = scheduled_workflow.validate_workflow_steps(
            steps,
            source_text="7시에 컴퓨터 켜고 디코로 일어날 시간 보내",
        )

        self.assertEqual(
            [step["action"] for step in validated],
            ["pc_wake", "discord_notify"],
        )

    def test_validator_requires_online_before_dependent_followup(self):
        steps = [
            {"action": "pc_wake", "args": {}},
            {
                "action": "discord_notify",
                "args": {"message": "컴퓨터 켜짐"},
            },
        ]

        validated = scheduled_workflow.validate_workflow_steps(
            steps,
            source_text="컴퓨터 켜지면 디코로 켜졌다고 보내",
        )

        self.assertEqual(
            [step["action"] for step in validated],
            ["pc_wake", "wait_pc_online", "discord_notify"],
        )

    def test_workflow_stops_on_unsuccessful_result_without_exception(self):
        calls = []

        def fake_execute(name, args, **_kwargs):
            calls.append(name)
            if name == "pc_wake":
                return {
                    "skill": name,
                    "reply": "실패",
                    "data": {"error": "WOL unavailable"},
                }
            return {
                "skill": name,
                "reply": name,
                "data": {"ok": True},
            }

        with patch(
            "nova.skills.router.execute_agent_tool",
            side_effect=fake_execute,
        ):
            with self.assertRaisesRegex(RuntimeError, "WOL unavailable"):
                scheduled_workflow.execute_scheduled_workflow(
                    [
                        {"action": "pc_wake", "args": {}},
                        {
                            "action": "discord_notify",
                            "args": {"message": "should not send"},
                        },
                    ]
                )

        self.assertEqual(calls, ["pc_wake"])

    def test_wait_skill_requires_observed_state(self):
        with patch(
            "nova.skills.router.execute_agent_tool",
            return_value={
                "skill": "wait_pc_offline",
                "reply": "확인",
                "data": {"ok": True, "offline": False},
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "offline=False"):
                scheduled_workflow.execute_scheduled_workflow(
                    [
                        {
                            "action": "wait_pc_offline",
                            "args": {"timeout_seconds": 180},
                        }
                    ]
                )

    def test_chat_schedule_stores_registry_workflow(self):
        steps = [
            {"action": "pc_wake", "args": {}},
            {
                "action": "discord_notify",
                "args": {"message": "일어날 시간입니다"},
            },
        ]
        with patch(
            "nova.services.scheduled_workflow.plan_scheduled_workflow",
            return_value=steps,
        ):
            result = scheduler.handle_schedule_chat(
                '내일 오전 7시에 컴퓨터 켜고 디코로 "일어날 시간입니다" 보내줘'
            )

        task = result["data"]
        self.assertEqual(task["workflow_steps"], steps)
        self.assertFalse(bool(task["notify_discord"]))
        self.assertIn("Workflow:", result["reply"])

    def test_ui_contains_manual_workflow_editor(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "nova/web/templates/index.html").read_text()
        js = (root / "nova/web/static/js/dashboard.js").read_text()
        self.assertIn('id="scheduleWorkflowSteps"', html)
        self.assertIn('id="scheduleAddStepBtn"', html)
        self.assertIn("workflow_steps:", js)
        self.assertIn("실행 Workflow", js)


if __name__ == "__main__":
    unittest.main()
