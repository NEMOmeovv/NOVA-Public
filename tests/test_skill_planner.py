from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from nova.services import automation_service
from nova.services.skill_planner import (
    plan_skill_request,
    retrieve_skill_candidates,
)


REQUEST = "1시간 5분정도 뒤에 컴터 끄고, 껐다고 나한테 디코 메시지 보내"


class SkillPlannerTests(unittest.TestCase):
    def test_retrieval_only_shortlists_relevant_skill_manuals(self):
        result = retrieve_skill_candidates(
            [{"role": "user", "content": REQUEST}]
        )

        self.assertTrue(result["actionable"])
        self.assertIn("pc_shutdown", result["candidates"])
        self.assertIn("wait_pc_offline", result["candidates"])
        self.assertIn("discord_notify", result["candidates"])
        self.assertNotIn("exchange_rate", result["candidates"])

    def test_followup_can_reuse_previous_turn_for_manual_retrieval(self):
        result = retrieve_skill_candidates(
            [
                {
                    "role": "assistant",
                    "content": "컴퓨터를 종료하고 실제 종료를 확인한 뒤 디스코드로 알릴 수 있습니다.",
                },
                {"role": "user", "content": "그렇게 해줘"},
            ]
        )

        self.assertTrue(result["actionable"])
        self.assertIn("pc_shutdown", result["candidates"])
        self.assertIn("discord_notify", result["candidates"])

    def test_reasoning_budget_is_forwarded_to_configured_planner(self):
        planned = {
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
                    "skill": "wait_pc_offline",
                    "args": {"timeout_seconds": 180},
                },
                {
                    "skill": "discord_notify",
                    "args": {"message": "컴퓨터 종료를 확인했습니다."},
                },
            ],
        }

        with patch(
            "nova.services.skill_planner.complete",
            return_value=json.dumps(planned, ensure_ascii=False),
        ) as complete:
            result = plan_skill_request(
                [{"role": "user", "content": REQUEST}],
                reasoning_budget_tokens=-1,
                max_tokens=900,
                timeout_seconds=540,
            )

        self.assertEqual(result["decision"], "workflow")
        self.assertEqual(
            [step["skill"] for step in result["steps"]],
            ["pc_shutdown", "wait_pc_offline", "discord_notify"],
        )
        self.assertEqual(complete.call_args.kwargs["reasoning_budget_tokens"], -1)
        self.assertEqual(complete.call_args.kwargs["timeout_seconds"], 540)
        self.assertLessEqual(complete.call_args.kwargs["max_tokens"], 384)

        system = complete.call_args.args[0][0]["content"]
        self.assertIn("pc_shutdown", system)
        self.assertIn("wait_pc_offline", system)
        self.assertIn("discord_notify", system)
        self.assertNotIn("exchange_rate", system)

    def test_reasoning_model_still_decides_question_vs_command(self):
        question = "너 컴터 끄는 기능 있어?"
        no_tool = {
            "decision": "no_tool",
            "summary": "기능 설명 질문",
            "schedule": {
                "kind": "none",
                "delay_seconds": 0,
                "run_at": "",
                "time_of_day": "",
            },
            "steps": [],
        }

        with patch(
            "nova.services.skill_planner.complete",
            return_value=json.dumps(no_tool, ensure_ascii=False),
        ) as complete:
            result = plan_skill_request(
                [{"role": "user", "content": question}],
                reasoning_budget_tokens=-1,
            )

        self.assertEqual(result["decision"], "no_tool")
        complete.assert_called_once()

    def test_force_reasoning_uses_full_catalog_when_retrieval_misses(self):
        request = "한 2시쯤 컴퓨터좀 키고 켰다고 알려줘"
        retrieval = retrieve_skill_candidates(
            [{"role": "user", "content": request}]
        )
        self.assertFalse(retrieval["actionable"])
        self.assertEqual(retrieval["candidates"], [])

        planned = {
            "decision": "workflow",
            "summary": "14시경 PC 부팅 후 Discord 알림",
            "schedule": {
                "kind": "at",
                "delay_seconds": 0,
                "run_at": "2026-10-22T14:00:00+09:00",
                "time_of_day": "14:00",
            },
            "steps": [
                {"skill": "pc_wake", "args": {}},
                {
                    "skill": "wait_pc_online",
                    "args": {"timeout_seconds": 180},
                },
                {
                    "skill": "discord_notify",
                    "args": {"message": "컴퓨터가 켜졌습니다."},
                },
            ],
        }

        with (
            patch(
                "nova.services.skill_planner.complete",
                return_value=json.dumps(planned, ensure_ascii=False),
            ) as complete,
            patch(
                "nova.services.skill_planner.retrieve_skill_candidates",
            ) as retrieval_call,
        ):
            result = plan_skill_request(
                [{"role": "user", "content": request}],
                reasoning_budget_tokens=-1,
                force_reasoning=True,
            )

        retrieval_call.assert_not_called()
        self.assertEqual(result["decision"], "workflow")
        self.assertEqual(
            [step["skill"] for step in result["steps"]],
            ["pc_wake", "wait_pc_online", "discord_notify"],
        )
        self.assertEqual(
            complete.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )
        system = complete.call_args.args[0][0]["content"]
        self.assertIn("pc_wake", system)
        self.assertIn("discord_notify", system)
        self.assertIn("exchange_rate", system)

    def test_max_semantic_mode_never_executes_keyword_fallback_on_planner_failure(self):
        with (
            patch(
                "nova.services.automation_service.plan_skill_request",
                side_effect=RuntimeError("planner timeout"),
            ),
            patch(
                "nova.services.automation_service.parse_scheduled_workflow"
            ) as fallback,
        ):
            with self.assertRaises(RuntimeError):
                automation_service.plan_automation_request(
                    REQUEST,
                    messages=[{"role": "user", "content": REQUEST}],
                    force_semantic=True,
                    reasoning_budget_tokens=-1,
                )

        fallback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
