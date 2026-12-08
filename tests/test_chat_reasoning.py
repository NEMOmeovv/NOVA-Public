"""Reasoning controls for normal web chat and explicit-year research."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from nova.agent import decide_tool
from nova.services import chat_service
from nova.skills.router import _format_web_research


class ChatReasoningTests(unittest.TestCase):
    def test_reasoning_profiles(self):
        self.assertEqual(chat_service.REASONING_PROFILES["fast"]["budget"], 0)
        self.assertEqual(chat_service.REASONING_PROFILES["balanced"]["budget"], 128)
        self.assertEqual(chat_service.REASONING_PROFILES["deep"]["budget"], 384)
        self.assertEqual(chat_service.REASONING_PROFILES["max"]["budget"], -1)
        self.assertEqual(
            chat_service.REASONING_PROFILES["max"]["timeout_seconds"],
            540,
        )

    def test_max_plain_chat_without_skill_candidates_stays_plain(self):
        messages = [{"role": "user", "content": "복잡한 내용을 비교해서 설명해줘"}]
        plain_result = (
            {
                "reply": "답변",
                "memories_used": 0,
                "reasoning_mode": "max",
            },
            False,
        )
        with (
            patch(
                "nova.services.chat_service.process_plain_chat",
                return_value=plain_result,
            ) as plain,
            patch(
                "nova.services.skill_planner.retrieve_skill_candidates",
                return_value={"actionable": False, "candidates": []},
            ) as retrieval,
            patch(
                "nova.services.chat_service.handle_automation_chat"
            ) as automation,
        ):
            response, needs_compaction = chat_service.process_chat(
                messages,
                session_id="test",
                reasoning_mode="max",
            )

        self.assertFalse(needs_compaction)
        self.assertEqual(response["reply"], "답변")
        self.assertEqual(response["reasoning_mode"], "max")
        retrieval.assert_called_once()
        plain.assert_called_once()
        automation.assert_not_called()

    def test_max_natural_language_command_uses_semantic_agent(self):
        messages = [{"role": "user", "content": "컴터 끄고 껐다고 디코 보내"}]
        planned = {
            "skill": "workflow",
            "reply": "실행 계획",
            "data": {"ok": True},
        }
        with (
            patch(
                "nova.services.skill_planner.retrieve_skill_candidates",
                return_value={
                    "actionable": True,
                    "candidates": [
                        "pc_shutdown",
                        "wait_pc_offline",
                        "discord_notify",
                    ],
                },
            ),
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=planned,
            ) as automation,
            patch(
                "nova.services.chat_service.process_plain_chat"
            ) as plain,
            patch("nova.services.chat_service.stage_turn"),
            patch(
                "nova.services.chat_service.should_compact",
                return_value=False,
            ),
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="max",
            )

        self.assertEqual(response["skill"], "workflow")
        self.assertTrue(response["agent_mode"])
        self.assertEqual(response["reasoning_mode"], "max")
        self.assertTrue(automation.call_args.kwargs["force_semantic"])
        self.assertFalse(automation.call_args.kwargs["force_full_catalog"])
        plain.assert_not_called()

    def test_max_skill_question_falls_back_to_plain_chat_after_no_tool(self):
        messages = [{"role": "user", "content": "너 컴퓨터 끄는 기능 있어?"}]
        plain_result = (
            {
                "reply": "네, 해당 기능이 있습니다.",
                "memories_used": 0,
                "reasoning_mode": "max",
            },
            False,
        )
        with (
            patch(
                "nova.services.skill_planner.retrieve_skill_candidates",
                return_value={
                    "actionable": True,
                    "candidates": ["pc_shutdown", "wait_pc_offline"],
                },
            ),
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=None,
            ) as automation,
            patch(
                "nova.services.chat_service.process_plain_chat",
                return_value=plain_result,
            ) as plain,
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="max",
            )

        self.assertEqual(response["reply"], "네, 해당 기능이 있습니다.")
        automation.assert_called_once()
        plain.assert_called_once()

    def test_max_semantic_skill_plan_runs_before_legacy_router(self):
        messages = [{"role": "user", "content": "/skill 컴터 끄고 껐다고 디코 보내"}]
        planned = {
            "skill": "workflow",
            "reply": "예약 Workflow",
            "data": {"ok": True},
        }
        with (
            patch("nova.services.chat_service.handle_pc_power_chat", return_value=None),
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=planned,
            ) as automation,
            patch("nova.services.chat_service.decide_tool") as decide,
            patch("nova.services.chat_service.stage_turn"),
            patch("nova.services.chat_service.should_compact", return_value=False),
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="max",
            )

        self.assertEqual(response["skill"], "workflow")
        self.assertEqual(response["reply"], "예약 Workflow")
        self.assertTrue(automation.call_args.kwargs["force_semantic"])
        self.assertTrue(automation.call_args.kwargs["force_full_catalog"])
        self.assertEqual(
            automation.call_args.args[0][-1]["content"],
            "컴터 끄고 껐다고 디코 보내",
        )
        decide.assert_not_called()

    def test_skill_no_tool_does_not_fall_back_to_normal_chat(self):
        messages = [{"role": "user", "content": "/skill 너 컴퓨터 끄는 기능 있어?"}]
        with (
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=None,
            ) as automation,
            patch(
                "nova.services.chat_service.handle_pc_power_chat"
            ) as power,
            patch(
                "nova.services.chat_service.handle_schedule_chat"
            ) as schedule,
            patch(
                "nova.services.chat_service.process_plain_chat"
            ) as plain,
            patch("nova.services.chat_service.stage_turn"),
            patch(
                "nova.services.chat_service.should_compact",
                return_value=False,
            ),
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="balanced",
            )

        self.assertIn("실행할 수 있는 Skill", response["reply"])
        self.assertEqual(response["reasoning_mode"], "max")
        self.assertTrue(response["skill_mode"])
        self.assertTrue(automation.call_args.kwargs["force_semantic"])
        self.assertEqual(
            automation.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )
        power.assert_not_called()
        schedule.assert_not_called()
        plain.assert_not_called()

    def test_max_actual_command_uses_agent_before_legacy_cancel_path(self):
        messages = [{"role": "user", "content": "/skill 컴퓨터 종료 예약 취소해줘"}]
        planned = {
            "skill": "pc_shutdown_cancel",
            "reply": "종료 예약을 취소했습니다.",
            "data": {"cancelled": True},
        }
        with (
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=planned,
            ) as automation,
            patch(
                "nova.services.chat_service.handle_pc_power_chat"
            ) as power,
            patch("nova.services.chat_service.stage_turn"),
            patch(
                "nova.services.chat_service.should_compact",
                return_value=False,
            ),
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="max",
            )

        self.assertEqual(response["skill"], "pc_shutdown_cancel")
        self.assertTrue(automation.call_args.kwargs["force_semantic"])
        power.assert_not_called()

    def test_balanced_normal_chat_still_skips_skill_fast_paths(self):
        messages = [{"role": "user", "content": "컴퓨터 종료 예약 취소해줘"}]
        plain_result = (
            {
                "reply": "일반 대화 답변",
                "memories_used": 0,
                "reasoning_mode": "balanced",
            },
            False,
        )
        with (
            patch(
                "nova.services.chat_service.process_plain_chat",
                return_value=plain_result,
            ) as plain,
            patch(
                "nova.services.chat_service.handle_pc_power_chat"
            ) as power,
            patch(
                "nova.services.chat_service.handle_automation_chat"
            ) as automation,
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="balanced",
            )

        self.assertEqual(response["reply"], "일반 대화 답변")
        plain.assert_called_once()
        power.assert_not_called()
        automation.assert_not_called()

    def test_skill_prefix_forces_max_even_when_ui_mode_is_deep(self):
        messages = [{"role": "user", "content": "/skill 인디게임 공모전 조사해줘"}]
        planned = {
            "skill": "web_research",
            "reply": "조사 결과",
            "data": {"ok": True},
        }
        with (
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=planned,
            ) as automation,
            patch("nova.services.chat_service.stage_turn"),
            patch(
                "nova.services.chat_service.should_compact",
                return_value=False,
            ),
        ):
            response, _ = chat_service.process_chat(
                messages,
                session_id="test",
                reasoning_mode="deep",
            )

        self.assertEqual(response["reasoning_mode"], "max")
        self.assertTrue(response["skill_mode"])
        self.assertEqual(response["skill"], "web_research")
        self.assertEqual(
            automation.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )

    def test_skill_mode_keeps_max_agent_authoritative_with_full_catalog(self):
        messages = [
            {
                "role": "user",
                "content": "/skill 한 2시쯤 컴퓨터좀 키고 켰다고 알려줘",
            }
        ]
        with (
            patch(
                "nova.services.chat_service.handle_automation_chat",
                return_value=None,
            ) as automation,
            patch(
                "nova.services.chat_service.handle_schedule_chat",
            ) as legacy_schedule,
            patch("nova.services.chat_service.stage_turn"),
            patch(
                "nova.services.chat_service.should_compact",
                return_value=False,
            ),
        ):
            response, _ = chat_service.process_chat(
                messages,
                reasoning_mode="balanced",
            )

        self.assertEqual(response["reasoning_mode"], "max")
        self.assertTrue(response["skill_mode"])
        self.assertIn("Skill", response["reply"])
        self.assertTrue(automation.call_args.kwargs["force_semantic"])
        self.assertEqual(
            automation.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )
        legacy_schedule.assert_not_called()

    def test_invalid_mode_is_rejected(self):
        with self.assertRaises(chat_service.ChatServiceError) as captured:
            chat_service.process_chat(
                [{"role": "user", "content": "테스트"}],
                reasoning_mode="ultra",
            )
        self.assertEqual(captured.exception.status_code, 400)

    def test_two_digit_future_year_overrides_model_query(self):
        prompt = "27년도 인디게임공모전 5가지 알려줘"
        with patch(
            "nova.agent.complete",
            return_value=(
                'TOOL_CALL {"name":"web_research","args":'
                '{"query":"2026 2027년 인디게임 공모전","limit":5}}'
            ),
        ):
            call = decide_tool(
                [{"role": "user", "content": prompt}],
                reasoning_budget_tokens=128,
                max_tokens=256,
            )

        self.assertEqual(call["name"], "web_research")
        self.assertTrue(call["args"]["query"].startswith("2027 "))
        self.assertNotIn("2026", call["args"]["query"])
        self.assertNotIn("2027년", call["args"]["query"])

    def test_future_year_research_does_not_fall_back_to_old_year(self):
        data = {
            "query": "2027 인디게임 공모전",
            "items": [
                {
                    "title": "2026 인디게임 공모전",
                    "summary": "2026년 모집 공고",
                    "link": "https://example.invalid/2026",
                },
                {
                    "title": "2026 인디게임 지원사업",
                    "summary": "사업 수행 기간 일부가 2027년까지 이어집니다.",
                    "link": "https://example.invalid/2026-spans-2027",
                },
            ],
        }

        reply = _format_web_research(
            data,
            request_text="27년도 인디게임 공모전 5개 알려줘",
            requested_limit=5,
            reasoning_budget=128,
        )

        self.assertIn("2027년도", reply)
        self.assertIn("임의 대체하지 않겠습니다", reply)
        self.assertNotIn("example.invalid", reply)

    def test_four_digit_future_year_is_preserved(self):
        prompt = "2027년 인디게임 공모전 5개 찾아줘"
        with patch(
            "nova.agent.complete",
            return_value=(
                'TOOL_CALL {"name":"web_research","args":'
                '{"query":"인디게임 공모전 모집","limit":5}}'
            ),
        ):
            call = decide_tool(
                [{"role": "user", "content": prompt}],
                reasoning_budget_tokens=128,
                max_tokens=256,
            )

        self.assertTrue(call["args"]["query"].startswith("2027 "))
        self.assertNotIn("2026", call["args"]["query"])


if __name__ == "__main__":
    unittest.main()
