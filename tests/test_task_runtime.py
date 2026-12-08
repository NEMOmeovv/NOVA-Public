"""Phase 1 durable task runtime regression tests."""
from __future__ import annotations

import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nova.tasks import store, worker


class DurableTaskRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._original_db = store.DB_PATH
        self._tmp = tempfile.TemporaryDirectory()
        store.DB_PATH = Path(self._tmp.name) / "nova_tasks.db"
        worker._stop_event.clear()
        store.init_task_db()

    def tearDown(self):
        store.DB_PATH = self._original_db
        self._tmp.cleanup()

    def create(self, steps=None, priority=0):
        return store.create_task(
            title="test task",
            objective="verify durable task runtime",
            priority=priority,
            steps=steps or [
                {"title": "one", "instruction": "first result", "kind": "noop"},
                {"title": "two", "instruction": "second result", "kind": "checkpoint"},
            ],
        )

    def test_create_task_with_steps(self):
        task = self.create()
        self.assertEqual(task["status"], "queued")
        self.assertEqual(len(task["steps"]), 2)
        self.assertEqual(task["steps"][0]["status"], "pending")

    def test_worker_completes_safe_steps_and_checkpoints(self):
        task = self.create()
        claimed = store.claim_next_task(worker._worker_id, 30)
        self.assertEqual(claimed["id"], task["id"])
        worker._run_claimed_task(claimed)

        done = store.get_task(task["id"])
        self.assertEqual(done["status"], "completed")
        self.assertTrue(all(step["status"] == "completed" for step in done["steps"]))
        with store._connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM task_checkpoints WHERE task_id=?",
                (task["id"],),
            ).fetchone()["n"]
        self.assertEqual(count, 2)

    def test_pause_and_resume(self):
        task = self.create()
        claimed = store.claim_next_task(worker._worker_id, 30)
        self.assertEqual(claimed["status"], "running")
        paused = store.pause_task(task["id"])
        self.assertEqual(paused["status"], "paused")
        self.assertIsNone(paused["lease_owner"])
        self.assertIsNone(paused["lease_expires_at"])
        resumed = store.resume_task(task["id"])
        self.assertEqual(resumed["status"], "queued")

    def test_cancel_skips_pending_steps(self):
        task = self.create()
        cancelled = store.request_cancel(task["id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue(all(step["status"] == "skipped" for step in cancelled["steps"]))

    def test_expired_safe_lease_recovers(self):
        task = self.create()
        claimed = store.claim_next_task(worker._worker_id, 30)
        step = store.next_pending_step(task["id"])
        store.mark_step_running(task["id"], step["id"])
        past = (datetime.now(timezone.utc) - timedelta(seconds=10)).replace(
            microsecond=0
        ).isoformat()
        with store._connect() as conn:
            conn.execute(
                "UPDATE tasks SET lease_expires_at=? WHERE id=?",
                (past, task["id"]),
            )
            conn.commit()

        result = store.recover_expired_tasks()
        recovered = store.get_task(task["id"])
        self.assertEqual(result["recovered"], 1)
        self.assertEqual(recovered["status"], "queued")
        self.assertEqual(recovered["steps"][0]["status"], "pending")

    def test_expired_uncertain_write_requires_approval(self):
        task = self.create()
        store.claim_next_task(worker._worker_id, 30)
        step = store.next_pending_step(task["id"])
        running = store.mark_step_running(task["id"], step["id"])
        past = (datetime.now(timezone.utc) - timedelta(seconds=10)).replace(
            microsecond=0
        ).isoformat()
        with store._connect() as conn:
            conn.execute(
                "UPDATE tasks SET lease_expires_at=? WHERE id=?",
                (past, task["id"]),
            )
            conn.execute(
                """
                INSERT INTO task_receipts(
                    id, task_id, step_id, tool_name, action_class,
                    args_json, status, created_at
                ) VALUES (?, ?, ?, 'write_test', 'uncertain_write', '{}', 'started', ?)
                """,
                (uuid.uuid4().hex, task["id"], running["id"], store._iso()),
            )
            conn.commit()

        result = store.recover_expired_tasks()
        blocked = store.get_task(task["id"])
        self.assertEqual(result["blocked"], 1)
        self.assertEqual(blocked["status"], "waiting_approval")
        with self.assertRaisesRegex(ValueError, "explicit recovery approval"):
            store.resume_task(task["id"])

    def test_unsupported_step_fails_without_retrying(self):
        task = self.create(
            steps=[
                {
                    "title": "unsafe placeholder",
                    "instruction": "not implemented",
                    "kind": "browser",
                }
            ]
        )
        claimed = store.claim_next_task(worker._worker_id, 30)
        worker._run_claimed_task(claimed)
        failed = store.get_task(task["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["steps"][0]["attempts"], 1)

    def test_priority_claim(self):
        low = self.create(priority=0)
        high = self.create(priority=10)
        claimed = store.claim_next_task(worker._worker_id, 30)
        self.assertEqual(claimed["id"], high["id"])
        self.assertNotEqual(claimed["id"], low["id"])


if __name__ == "__main__":
    unittest.main()
