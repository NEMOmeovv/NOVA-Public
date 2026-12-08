from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from nova import agent, scheduler
from nova.services.pc_power_service import handle_pc_power_chat
from nova.skills import pc_control
from nova.skills import router

TZ = ZoneInfo("Asia/Seoul")


class PcShutdownControlTests(unittest.TestCase):
    def test_relative_shutdown_delay(self):
        self.assertEqual(
            pc_control.shutdown_delay_from_text("컴퓨터 1시간 뒤에 꺼줘"),
            3600,
        )
        self.assertEqual(
            pc_control.shutdown_delay_from_text("PC 15분 후 종료해줘"),
            900,
        )

    def test_composite_colloquial_shutdown_delay(self):
        self.assertEqual(
            pc_control.shutdown_delay_from_text(
                "컴터 1시간 5분 정도 뒤에 꺼줘"
            ),
            3900,
        )

    def test_absolute_shutdown_delay(self):
        now = datetime(2026, 10, 15, 3, 0, tzinfo=TZ)
        self.assertEqual(
            pc_control.shutdown_delay_from_text(
                "오늘 오전 4시 컴퓨터 종료해줘",
                now=now,
            ),
            3600,
        )
        self.assertEqual(
            pc_control.shutdown_delay_from_text(
                "내일 03:00에 PC 꺼줘",
                now=now,
            ),
            24 * 3600,
        )

    def test_cancel_is_never_routed_to_immediate_shutdown(self):
        text = "컴퓨터 종료 예약 취소해줘"
        self.assertEqual(
            agent._direct_pc_tool(text)["name"],
            "pc_shutdown_cancel",
        )
        self.assertEqual(
            router._direct_pc_tool(text)["name"],
            "pc_shutdown_cancel",
        )

    def test_delayed_shutdown_is_not_routed_to_immediate_shutdown(self):
        call = agent._direct_pc_tool("컴퓨터 30분 뒤에 꺼줘")
        self.assertEqual(call["name"], "pc_shutdown_schedule")
        self.assertEqual(call["args"]["delay_seconds"], 1800)

    def test_schedule_chat_uses_verified_windows_timer(self):
        with patch(
            "nova.services.pc_power_service.schedule_shutdown_pc",
            return_value={
                "ok": True,
                "scheduled": True,
                "delay_seconds": 3600,
                "bridge_status": "completed",
            },
        ) as schedule:
            result = handle_pc_power_chat(
                [{"role": "user", "content": "컴퓨터 1시간 뒤에 꺼줘"}]
            )

        self.assertEqual(result["skill"], "pc_shutdown_schedule")
        self.assertTrue(result["data"]["ok"])
        self.assertIn("성공 응답까지 확인", result["reply"])
        schedule.assert_called_once_with(3600)

    def test_followup_cancel_uses_recent_shutdown_context(self):
        messages = [
            {
                "role": "assistant",
                "content": "Windows PC 종료 예약을 등록했습니다.",
            },
            {"role": "user", "content": "그냥 취소해줘"},
        ]
        with (
            patch(
                "nova.services.pc_power_service.cancel_pc_shutdown_tasks",
                return_value=[{"id": 7, "title": "컴퓨터 종료"}],
            ),
            patch(
                "nova.services.pc_power_service.cancel_windows_shutdown",
                return_value={"ok": True, "cancelled": True},
            ),
        ):
            result = handle_pc_power_chat(messages)

        self.assertEqual(result["skill"], "pc_shutdown_cancel")
        self.assertTrue(result["data"]["ok"])
        self.assertIn("실제로 취소", result["reply"])
        self.assertEqual(
            len(result["data"]["legacy_scheduler_cancelled"]),
            1,
        )

    def test_cancel_does_not_claim_success_when_bridge_fails(self):
        messages = [
            {"role": "user", "content": "컴퓨터 종료 예약 취소해줘"},
        ]
        with (
            patch(
                "nova.services.pc_power_service.cancel_pc_shutdown_tasks",
                return_value=[],
            ),
            patch(
                "nova.services.pc_power_service.cancel_windows_shutdown",
                side_effect=RuntimeError("Windows Bridge is offline"),
            ),
        ):
            result = handle_pc_power_chat(messages)

        self.assertFalse(result["data"]["ok"])
        self.assertIn("확인하지 못했습니다", result["reply"])
        self.assertNotIn("취소했습니다", result["reply"])

    def test_cancel_legacy_scheduler_shutdown_only(self):
        import tempfile
        from pathlib import Path as _Path

        original = scheduler.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            scheduler.DB_PATH = _Path(tmp) / "scheduler.db"
            try:
                scheduler.init_scheduler_db()
                run_at = scheduler._iso(scheduler._now() + timedelta(hours=1))
                scheduler.create_task(
                    "컴퓨터 종료",
                    "컴퓨터 꺼줘",
                    "once",
                    run_at=run_at,
                )
                scheduler.create_task(
                    "물 마시기",
                    "물 마시라고 알려줘",
                    "once",
                    run_at=run_at,
                )
                cancelled = scheduler.cancel_pc_shutdown_tasks()
                self.assertEqual(len(cancelled), 1)
                remaining = scheduler.list_tasks()
                self.assertEqual(len(remaining), 1)
                self.assertEqual(remaining[0]["title"], "물 마시기")
            finally:
                scheduler.DB_PATH = original

    def test_legacy_scheduler_shutdown_never_executes_tool_prompt(self):
        task = {
            "id": 999,
            "title": "컴퓨터 종료",
            "prompt": "컴퓨터 꺼줘",
            "notify_discord": 0,
            "prepared_result": None,
        }
        with (
            patch("nova.scheduler._run_prompt") as run_prompt,
            patch("nova.scheduler._save_run_result"),
        ):
            scheduler._execute_task(task)
        run_prompt.assert_not_called()


if __name__ == "__main__":
    unittest.main()
