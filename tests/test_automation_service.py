from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova import scheduler
from nova.services import automation_service
from nova.services.scheduled_workflow import execute_scheduled_workflow

SCREENSHOT_REQUEST = (
    "1시간 5분정도 뒤에 컴터 끄고, 껐다고 나한테 디코 메시지 보내"
)


class AutomationServiceTests(unittest.TestCase):
    def setUp(self):
        self._old_db = scheduler.DB_PATH
        self._tmp = tempfile.TemporaryDirectory()
        scheduler.DB_PATH = Path(self._tmp.name) / "scheduler.db"
        scheduler.init_scheduler_db()

    def tearDown(self):
        scheduler.DB_PATH = self._old_db
        self._tmp.cleanup()

    def test_compound_colloquial_request_is_candidate(self):
        self.assertTrue(
            automation_service.should_consider_automation(SCREENSHOT_REQUEST)
        )

    def test_single_delayed_shutdown_stays_on_native_power_path_below_max(self):
        self.assertFalse(
            automation_service.should_consider_automation(
                "1시간 5분 뒤에 컴터 꺼줘"
            )
        )

    def test_registry_plan_is_normalized_and_shutdown_truth_is_enforced(self):
        semantic_plan = {
            "decision": "workflow",
            "summary": "PC 종료 후 Discord 알림",
            "schedule": {
                "kind": "delay",
                "delay_seconds": 3900,
                "run_at": "",
                "time_of_day": "",
            },
            "steps": [
                {"skill": "pc_shutdown", "args": {}},
                {
                    "skill": "discord_notify",
                    "args": {"message": "컴퓨터 종료를 확인했습니다."},
                },
            ],
        }
        with patch(
            "nova.services.automation_service.plan_skill_request",
            return_value=semantic_plan,
        ) as planner:
            plan = automation_service.plan_automation_request(
                SCREENSHOT_REQUEST,
                messages=[{"role": "user", "content": SCREENSHOT_REQUEST}],
                force_semantic=True,
                reasoning_budget_tokens=-1,
            )

        self.assertIsNotNone(plan)
        self.assertEqual(plan["delay_seconds"], 3900)
        self.assertEqual(
            [step["action"] for step in plan["steps"]],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )
        self.assertEqual(
            plan["steps"][-1]["args"]["message"],
            "컴퓨터 종료를 확인했습니다.",
        )
        self.assertEqual(
            planner.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )

    def test_relative_plan_is_persisted_as_workflow(self):
        plan = {
            "title": "PC 종료 후 알림",
            "timing_kind": "relative",
            "delay_seconds": 3900,
            "run_at_local": "",
            "time_of_day": "",
            "source_text": SCREENSHOT_REQUEST,
            "steps": [
                {"action": "pc_shutdown", "args": {}},
                {
                    "action": "wait_pc_offline",
                    "args": {"timeout_seconds": 180},
                },
                {
                    "action": "discord_notify",
                    "args": {"message": "컴퓨터 종료를 확인했습니다."},
                },
            ],
        }
        with patch(
            "nova.services.automation_service.plan_automation_request",
            return_value=plan,
        ):
            result = automation_service.handle_automation_chat(
                [{"role": "user", "content": SCREENSHOT_REQUEST}],
                force_semantic=True,
            )

        self.assertEqual(result["skill"], "scheduler_workflow")
        tasks = scheduler.list_tasks()
        self.assertEqual(len(tasks), 1)
        task = tasks[0]
        self.assertFalse(bool(task["notify_discord"]))
        self.assertEqual(
            [step["action"] for step in task["workflow_steps"]],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )

    def test_workflow_executes_registry_skills_in_order(self):
        order = []

        def fake_execute(name, args, **_kwargs):
            order.append((name, dict(args)))
            data = {"ok": True}
            if name == "wait_pc_offline":
                data["offline"] = True
            if name == "wait_pc_online":
                data["online"] = True
            return {
                "skill": name,
                "reply": name,
                "data": data,
            }

        with patch(
            "nova.skills.router.execute_agent_tool",
            side_effect=fake_execute,
        ):
            result = execute_scheduled_workflow(
                [
                    {"action": "pc_shutdown", "args": {}},
                    {
                        "action": "wait_pc_offline",
                        "args": {"timeout_seconds": 180},
                    },
                    {
                        "action": "discord_notify",
                        "args": {"message": "종료 확인"},
                    },
                ]
            )

        self.assertTrue(result["ok"])
        self.assertEqual(
            [item[0] for item in order],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )


if __name__ == "__main__":
    unittest.main()
