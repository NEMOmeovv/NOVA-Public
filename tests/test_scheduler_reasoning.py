"""Scheduled work must use unrestricted reasoning and not degrade queries into reminders."""
from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch

from nova import scheduler
from nova.agent import decide_tool


class SchedulerReasoningTests(unittest.TestCase):
    def test_schedule_reasoning_is_unrestricted(self):
        self.assertEqual(scheduler.SCHEDULE_REASONING_BUDGET, -1)
        self.assertEqual(scheduler.NEWS_REASONING_BUDGET, -1)

    def test_research_style_schedule_always_routes_then_reasons(self):
        prompt = "내가 출품 가능한 인디게임공모전 5가지 알려줘."
        with (
            patch("nova.agent._direct_data_tool", return_value=None),
            patch("nova.agent.decide_tool", return_value=None) as decide,
            patch("nova.memory_store.retrieve_context", return_value=[]),
            patch("nova.llm.chat", return_value="조사 결과") as chat,
        ):
            result = scheduler._run_prompt(
                prompt,
                quality=True,
                prepare_only=True,
            )

        self.assertEqual(result, "조사 결과")
        decide.assert_called_once()
        self.assertEqual(
            decide.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )
        self.assertEqual(
            decide.call_args.kwargs["max_tokens"],
            scheduler.SCHEDULE_ROUTER_MAX_TOKENS,
        )
        self.assertEqual(
            decide.call_args.kwargs["timeout_seconds"],
            scheduler.SCHEDULE_LLM_TIMEOUT_SECONDS,
        )
        chat.assert_called_once()
        self.assertEqual(
            chat.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )
        self.assertEqual(
            chat.call_args.kwargs["max_tokens"],
            scheduler.SCHEDULE_MAX_TOKENS,
        )
        self.assertEqual(
            chat.call_args.kwargs["timeout_seconds"],
            scheduler.SCHEDULE_LLM_TIMEOUT_SECONDS,
        )

    def test_tell_me_is_not_treated_as_plain_reminder(self):
        with (
            patch("nova.agent._direct_data_tool", return_value=None),
            patch("nova.agent.decide_tool", return_value=None),
            patch("nova.memory_store.retrieve_context", return_value=[]),
            patch("nova.llm.chat", return_value="실제 답변") as chat,
        ):
            result = scheduler._run_prompt(
                "새 게임 공모전 알려줘",
                quality=True,
                prepare_only=True,
            )

        self.assertEqual(result, "실제 답변")
        chat.assert_called_once()

    def test_explicit_reminder_stays_a_reminder(self):
        with (
            patch("nova.agent._direct_data_tool", return_value=None),
            patch("nova.agent.decide_tool", return_value=None) as decide,
        ):
            result = scheduler._run_prompt(
                "오후에 과제 잊지 말라고 리마인드해줘",
                quality=True,
                prepare_only=True,
            )

        self.assertIn("예약 알림입니다.", result)
        self.assertEqual(
            decide.call_args.kwargs["reasoning_budget_tokens"],
            -1,
        )

    def test_web_research_route_gets_current_year_and_original_request(self):
        prompt = "내가 출품 가능한 인디게임공모전 5가지 알려줘."
        with patch(
            "nova.agent.complete",
            return_value=(
                'TOOL_CALL {"name":"web_research","args":'
                '{"query":"인디게임 공모전 모집","limit":5}}'
            ),
        ):
            call = decide_tool(
                [{"role": "user", "content": prompt}],
                reasoning_budget_tokens=-1,
                max_tokens=768,
                timeout_seconds=540,
            )

        self.assertEqual(call["name"], "web_research")
        self.assertIn(str(datetime.now().astimezone().year), call["args"]["query"])
        self.assertEqual(call["args"]["request"], prompt)
        self.assertEqual(call["args"]["limit"], 5)

    def test_scheduled_news_synthesis_gets_unrestricted_reasoning(self):
        with (
            patch("nova.agent._direct_data_tool", return_value=None),
            patch(
                "nova.agent.decide_tool",
                return_value={
                    "name": "news_brief",
                    "args": {"query": "인디게임 공모전", "limit": 5},
                },
            ),
            patch(
                "nova.skills.router.execute_agent_tool",
                return_value={
                    "skill": "news_brief",
                    "reply": "요약",
                    "data": {},
                },
            ) as execute,
        ):
            result = scheduler._run_prompt(
                "인디게임 공모전 5개 조사해줘",
                quality=True,
                prepare_only=True,
            )

        self.assertEqual(result, "요약")
        sent_args = execute.call_args.args[1]
        self.assertEqual(sent_args["_reasoning_budget"], -1)

    def test_scheduled_web_research_gets_unrestricted_reasoning(self):
        with (
            patch("nova.agent._direct_data_tool", return_value=None),
            patch(
                "nova.agent.decide_tool",
                return_value={
                    "name": "web_research",
                    "args": {
                        "query": "2026 인디게임 공모전 모집",
                        "request": "인디게임 공모전 조사",
                        "limit": 5,
                    },
                },
            ),
            patch(
                "nova.skills.router.execute_agent_tool",
                return_value={
                    "skill": "web_research",
                    "reply": "웹 조사 결과",
                    "data": {},
                },
            ) as execute,
        ):
            result = scheduler._run_prompt(
                "인디게임 공모전 조사",
                quality=True,
                prepare_only=True,
            )

        self.assertEqual(result, "웹 조사 결과")
        sent_args = execute.call_args.args[1]
        self.assertEqual(sent_args["_reasoning_budget"], -1)


if __name__ == "__main__":
    unittest.main()
