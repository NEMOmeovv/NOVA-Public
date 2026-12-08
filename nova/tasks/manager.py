"""High-level task lifecycle operations."""
from __future__ import annotations

from . import store
from .classifier import classify_task_request
from .context import build_context_pack
from .planner import plan_task


class TaskManager:
    def create(
        self,
        title: str,
        objective: str,
        steps: list[dict],
        session_id: str | None = None,
        priority: int = 0,
    ) -> dict:
        return store.create_task(
            title=title,
            objective=objective,
            steps=steps,
            session_id=session_id,
            priority=priority,
        )

    def get(self, task_id: str) -> dict:
        task = store.get_task(task_id)
        if task is None:
            raise ValueError("task not found")
        task["artifacts"] = store.list_artifacts(task_id, limit=20)
        task["receipts"] = store.list_receipts(task_id, limit=20)
        task["checkpoints"] = store.list_checkpoints(task_id, limit=10)
        return task

    def create_planned(
        self,
        objective: str,
        title: str | None = None,
        session_id: str | None = None,
        priority: int = 0,
    ) -> dict:
        plan = plan_task(objective, title=title)
        return store.create_task(
            title=plan["title"],
            objective=objective,
            steps=plan["steps"],
            session_id=session_id,
            priority=priority,
        )

    def classify(self, text: str) -> dict:
        return classify_task_request(text)

    def context(self, task_id: str) -> dict:
        task = store.get_task(task_id)
        if task is None:
            raise ValueError("task not found")
        step = store.next_pending_step(task_id)
        return build_context_pack(task_id, step)

    def list(self, limit: int = 50, status: str | None = None) -> list[dict]:
        if status and status not in store.TASK_STATUSES:
            raise ValueError("invalid task status")
        return store.list_tasks(limit=limit, status=status)

    def pause(self, task_id: str) -> dict:
        return store.pause_task(task_id)

    def resume(self, task_id: str) -> dict:
        return store.resume_task(task_id)

    def cancel(self, task_id: str) -> dict:
        return store.request_cancel(task_id)

    def recover(self) -> dict:
        return store.recover_expired_tasks()
