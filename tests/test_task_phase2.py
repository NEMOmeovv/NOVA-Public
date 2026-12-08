"""Phase 2 durable-task context, artifact, planner, and executor tests."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nova.tasks import artifacts, store
from nova.tasks.classifier import classify_task_request
from nova.tasks.context import TOTAL_LIMIT, build_context_pack
from nova.tasks.executor import execute_tool_step
from nova.tasks.planner import plan_task


class DurableTaskPhase2Tests(unittest.TestCase):
    def setUp(self):
        self._original_db = store.DB_PATH
        self._original_task_root = artifacts.TASK_DATA_ROOT
        self._original_artifact_root = artifacts.ROOT
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        store.DB_PATH = root / "nova_tasks.db"
        artifacts.ROOT = root
        artifacts.TASK_DATA_ROOT = root / "tasks"
        store.init_task_db()

    def tearDown(self):
        store.DB_PATH = self._original_db
        artifacts.ROOT = self._original_artifact_root
        artifacts.TASK_DATA_ROOT = self._original_task_root
        self._tmp.cleanup()

    def create_task(self, kind="reason"):
        return store.create_task(
            title="phase2",
            objective="여러 정보를 확인하고 결과를 정리한다.",
            steps=[
                {
                    "title": "첫 단계",
                    "instruction": "필요한 내용을 확인한다.",
                    "kind": kind,
                }
            ],
        )

    def test_artifact_record_and_file_are_persisted(self):
        task = self.create_task()
        artifact = artifacts.save_text_artifact(
            task["id"],
            title="large-result",
            text="hello artifact",
            artifact_type="test",
        )
        self.assertTrue(artifact["sha256"])
        path = artifacts.ROOT / artifact["path"]
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_text(encoding="utf-8"), "hello artifact")
        self.assertEqual(store.list_artifacts(task["id"])[0]["id"], artifact["id"])

    def test_context_pack_is_bounded(self):
        task = self.create_task()
        store.create_checkpoint(
            task["id"],
            0,
            "C" * 9000,
        )
        for i in range(4):
            artifacts.save_text_artifact(
                task["id"],
                title=f"artifact-{i}",
                text="A" * 5000,
                summary="S" * 3000,
            )
        for i in range(8):
            store.create_receipt(
                task["id"],
                tool_name=f"tool-{i}",
                action_class="read_only",
                status="completed",
                result_summary="R" * 1000,
            )

        step = store.next_pending_step(task["id"])
        pack = build_context_pack(task["id"], step)
        self.assertLessEqual(pack["chars"], TOTAL_LIMIT)
        self.assertIn("[Task Objective]", pack["rendered"])
        self.assertIn("[Latest Checkpoint]", pack["rendered"])

    def test_classifier_routes_multistep_work(self):
        result = classify_task_request(
            "웹에서 자료를 조사해서 비교하고 LUCID에 정리해서 저장해줘"
        )
        self.assertEqual(result["mode"], "task")
        self.assertTrue(result["durable"])

        simple = classify_task_request("오늘 날짜 알려줘")
        self.assertEqual(simple["mode"], "chat")

    def test_planner_uses_structured_result(self):
        fake = (
            '{"title":"조사 작업","steps":['
            '{"title":"자료 확인","instruction":"웹 자료를 확인","kind":"tool"},'
            '{"title":"결과 정리","instruction":"결과를 정리","kind":"reason"}]}'
        )
        with patch("nova.tasks.planner.complete", return_value=fake):
            plan = plan_task("자료 조사해서 정리해줘")
        self.assertEqual(plan["title"], "조사 작업")
        self.assertEqual([x["kind"] for x in plan["steps"]], ["tool", "reason"])

    def test_planner_falls_back_if_llm_fails(self):
        with patch("nova.tasks.planner.complete", side_effect=RuntimeError("offline")):
            plan = plan_task("자료 조사해서 정리해줘")
        self.assertGreaterEqual(len(plan["steps"]), 2)
        self.assertEqual(plan["steps"][0]["kind"], "reason")

    def test_readonly_tool_generates_receipt(self):
        task = self.create_task(kind="tool")
        step = store.next_pending_step(task["id"])
        with (
            patch(
                "nova.tasks.executor.decide_tool",
                return_value={
                    "name": "datetime",
                    "args": {},
                },
            ),
            patch(
                "nova.tasks.executor.execute_agent_tool",
                return_value={
                    "skill": "datetime",
                    "reply": "현재 시간입니다.",
                    "data": {"time": "12:00"},
                },
            ),
        ):
            result = execute_tool_step(task["id"], step)

        self.assertEqual(result["output"], "현재 시간입니다.")
        receipts = store.list_receipts(task["id"])
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["status"], "completed")
        self.assertEqual(receipts[0]["action_class"], "read_only")

    def test_side_effect_tool_is_blocked_before_execution(self):
        task = self.create_task(kind="tool")
        step = store.next_pending_step(task["id"])
        with (
            patch(
                "nova.tasks.executor.decide_tool",
                return_value={
                    "name": "pc_shutdown",
                    "args": {},
                },
            ),
            patch("nova.tasks.executor.execute_agent_tool") as execute,
        ):
            with self.assertRaisesRegex(RuntimeError, "blocked"):
                execute_tool_step(task["id"], step)
        execute.assert_not_called()
        self.assertEqual(store.list_receipts(task["id"]), [])


if __name__ == "__main__":
    unittest.main()
