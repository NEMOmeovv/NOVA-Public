from __future__ import annotations

import unittest
from unittest.mock import patch

from nova import agent


class PcSemanticRouterTests(unittest.TestCase):
    def test_pc_status_question_is_decided_by_reasoning_router(self):
        messages = [{"role": "user", "content": "컴퓨터 꺼졌어?"}]
        with patch(
            "nova.agent.complete",
            return_value='TOOL_CALL {"name":"pc_status","args":{}}',
        ) as complete:
            result = agent.decide_tool(
                messages,
                reasoning_budget_tokens=-1,
                max_tokens=768,
                timeout_seconds=30,
            )

        self.assertEqual(result["name"], "pc_status")
        complete.assert_called_once()

    def test_pc_feature_discussion_can_be_no_tool(self):
        messages = [{"role": "user", "content": "컴퓨터 끄는 기능 있어?"}]
        with patch("nova.agent.complete", return_value="NO_TOOL") as complete:
            result = agent.decide_tool(
                messages,
                reasoning_budget_tokens=-1,
                max_tokens=768,
                timeout_seconds=30,
            )

        self.assertIsNone(result)
        complete.assert_called_once()

    def test_colloquial_pc_word_still_triggers_reasoning_gate(self):
        self.assertTrue(
            agent.should_consider_tool(
                [{"role": "user", "content": "컴터 꺼줘"}]
            )
        )


if __name__ == "__main__":
    unittest.main()
