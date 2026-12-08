"""Automatic LUCID conversation commit queue tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.services import lucid_conversation_autosync as autosync


class LucidConversationAutosyncTests(unittest.TestCase):
    def setUp(self):
        self._original_db = autosync.DB_PATH
        self._original_initialized = autosync._initialized
        self._tmp = tempfile.TemporaryDirectory()
        autosync.DB_PATH = Path(self._tmp.name) / "autosync.db"
        autosync._initialized = False
        autosync.init_conversation_autosync_db()

    def tearDown(self):
        autosync.stop_conversation_autosync_worker()
        autosync.DB_PATH = self._original_db
        autosync._initialized = self._original_initialized
        self._tmp.cleanup()

    def test_mark_resets_idle_deadline(self):
        first = autosync.mark_conversation_dirty(
            session_id="chat-1",
            path="04 NOVA/Logs/2026-10/chat-1.md",
            title="첫 대화",
            now=100.0,
        )
        second = autosync.mark_conversation_dirty(
            session_id="chat-1",
            path="04 NOVA/Logs/2026-10/chat-1.md",
            title="첫 대화",
            now=250.0,
        )

        self.assertEqual(
            first["due_at"],
            100.0 + autosync.IDLE_SECONDS,
        )
        self.assertEqual(
            second["due_at"],
            250.0 + autosync.IDLE_SECONDS,
        )
        status = autosync.autosync_status()
        self.assertEqual(status["pending"], 1)

    def test_finalize_makes_session_due_immediately(self):
        autosync.mark_conversation_dirty(
            session_id="chat-2",
            path="04 NOVA/Logs/2026-10/chat-2.md",
            now=100.0,
        )
        result = autosync.finalize_conversation("chat-2", now=150.0)
        self.assertTrue(result["pending"])
        due = autosync._due_rows(150.0)
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["session_id"], "chat-2")

    def test_due_commit_uses_existing_lucid_path_commit(self):
        autosync.mark_conversation_dirty(
            session_id="chat-3",
            path="04 NOVA/Logs/2026-10/chat-3.md",
            title="테스트 대화",
            now=100.0,
        )
        with patch(
            "nova.services.lucid_sync_service.commit_lucid_paths",
            return_value={
                "ok": True,
                "changed": 1,
                "commit": "abc123",
            },
        ) as commit:
            results = autosync.process_due_conversation_commits(
                now=100.0 + autosync.IDLE_SECONDS,
            )

        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["ok"])
        self.assertEqual(results[0]["commit"], "abc123")
        commit.assert_called_once_with(
            ["04 NOVA/Logs/2026-10/chat-3.md"],
            message="NOVA 대화 자동 저장: 테스트 대화",
        )
        self.assertEqual(autosync.autosync_status()["pending"], 0)

    def test_new_turn_during_commit_keeps_pending_row(self):
        autosync.mark_conversation_dirty(
            session_id="chat-4",
            path="04 NOVA/Logs/2026-10/chat-4.md",
            now=100.0,
        )

        def commit_with_new_turn(_paths, *, message):
            autosync.mark_conversation_dirty(
                session_id="chat-4",
                path="04 NOVA/Logs/2026-10/chat-4.md",
                now=200.0,
            )
            return {"ok": True, "changed": 1, "commit": "new-head"}

        with patch(
            "nova.services.lucid_sync_service.commit_lucid_paths",
            side_effect=commit_with_new_turn,
        ):
            results = autosync.process_due_conversation_commits(
                now=100.0 + autosync.IDLE_SECONDS,
            )

        self.assertFalse(results[0]["removed"])
        self.assertEqual(autosync.autosync_status()["pending"], 1)

    def test_failed_commit_is_retained_for_retry(self):
        autosync.mark_conversation_dirty(
            session_id="chat-5",
            path="04 NOVA/Logs/2026-10/chat-5.md",
            now=100.0,
        )
        with patch(
            "nova.services.lucid_sync_service.commit_lucid_paths",
            side_effect=RuntimeError("network down"),
        ):
            results = autosync.process_due_conversation_commits(
                now=100.0 + autosync.IDLE_SECONDS,
            )

        self.assertFalse(results[0]["ok"])
        status = autosync.autosync_status()
        self.assertEqual(status["pending"], 1)
        self.assertEqual(status["errors"], 1)

    def test_periodic_pull_flushes_pending_conversations_first(self):
        autosync.mark_conversation_dirty(
            session_id="chat-6",
            path="04 NOVA/Logs/2026-10/chat-6.md",
            title="주기 Pull 테스트",
            now=100.0,
        )
        order = []

        def commit(paths, *, message):
            order.append(("commit", list(paths), message))
            return {"ok": True, "changed": 1, "commit": "conv-head"}

        def pull():
            order.append(("pull",))
            return {
                "ok": True,
                "mode": "pull",
                "pulled": 2,
                "deleted": 0,
                "unchanged": 10,
            }

        with (
            patch(
                "nova.services.lucid_sync_service.commit_lucid_paths",
                side_effect=commit,
            ),
            patch(
                "nova.services.lucid_sync_service.local_paths_different_from_remote",
                return_value=[],
            ),
            patch(
                "nova.services.lucid_sync_service.safe_pull_remote_changes",
                side_effect=pull,
            ),
        ):
            result = autosync.run_periodic_force_pull(now=500.0)

        self.assertTrue(result["ok"])
        self.assertEqual(order[0][0], "commit")
        self.assertEqual(order[1][0], "pull")
        self.assertEqual(autosync.autosync_status()["pending"], 0)
        self.assertEqual(
            autosync.autosync_status()["periodic_pull"]["last_pull_ok"],
            True,
        )

    def test_periodic_pull_is_blocked_if_conversation_commit_fails(self):
        autosync.mark_conversation_dirty(
            session_id="chat-7",
            path="04 NOVA/Logs/2026-10/chat-7.md",
            now=100.0,
        )
        with (
            patch(
                "nova.services.lucid_sync_service.commit_lucid_paths",
                side_effect=RuntimeError("push failed"),
            ),
            patch(
                "nova.services.lucid_sync_service.local_paths_different_from_remote",
                return_value=[],
            ),
            patch(
                "nova.services.lucid_sync_service.safe_pull_remote_changes",
            ) as pull,
        ):
            result = autosync.run_periodic_force_pull(now=500.0)

        self.assertFalse(result["ok"])
        pull.assert_not_called()
        self.assertEqual(autosync.autosync_status()["pending"], 1)
        self.assertFalse(
            autosync.autosync_status()["periodic_pull"]["last_pull_ok"]
        )

    def test_periodic_pull_pushes_orphan_conversation_logs_only(self):
        order = []

        def commit(paths, *, message):
            order.append(("commit", list(paths), message))
            return {"ok": True, "changed": len(paths), "commit": "log-head"}

        def pull():
            order.append(("pull",))
            return {
                "ok": True,
                "mode": "pull",
                "pulled": 4,
                "deleted": 1,
                "unchanged": 20,
            }

        with (
            patch(
                "nova.services.lucid_sync_service.local_paths_different_from_remote",
                return_value=[
                    "04 NOVA/Logs/2026-10/orphan.md",
                ],
            ),
            patch(
                "nova.services.lucid_sync_service.commit_lucid_paths",
                side_effect=commit,
            ),
            patch(
                "nova.services.lucid_sync_service.safe_pull_remote_changes",
                side_effect=pull,
            ),
        ):
            result = autosync.run_periodic_force_pull(now=700.0)

        self.assertTrue(result["ok"])
        self.assertEqual(order[0][0], "commit")
        self.assertEqual(
            order[0][1],
            ["04 NOVA/Logs/2026-10/orphan.md"],
        )
        self.assertIn("conversation logs", order[0][2])
        self.assertEqual(order[1][0], "pull")
        self.assertEqual(result["orphan_log_sync"]["changed"], 1)

    def test_status_reports_periodic_force_pull_configuration(self):
        status = autosync.autosync_status()
        pull = status["periodic_pull"]
        self.assertTrue(pull["enabled"])
        self.assertEqual(pull["mode"], "safe_pull")
        self.assertEqual(
            pull["interval_seconds"],
            autosync.PULL_INTERVAL_SECONDS,
        )


if __name__ == "__main__":
    unittest.main()
