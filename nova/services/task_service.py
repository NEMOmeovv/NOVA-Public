"""Business layer for durable task management."""
from __future__ import annotations

from ..tasks.manager import TaskManager
from ..tasks.worker import task_worker_status

_manager = TaskManager()


def create_task(payload: dict) -> dict:
    return _manager.create(**payload)


def list_tasks(limit: int = 50, status: str | None = None) -> list[dict]:
    return _manager.list(limit=limit, status=status)


def get_task(task_id: str) -> dict:
    return _manager.get(task_id)


def create_planned_task(payload: dict) -> dict:
    return _manager.create_planned(**payload)


def classify_request(text: str) -> dict:
    return _manager.classify(text)


def task_context(task_id: str) -> dict:
    return _manager.context(task_id)


def pause_task(task_id: str) -> dict:
    return _manager.pause(task_id)


def resume_task(task_id: str) -> dict:
    return _manager.resume(task_id)


def cancel_task(task_id: str) -> dict:
    return _manager.cancel(task_id)


def recover_tasks() -> dict:
    return _manager.recover()


def worker_status() -> dict:
    return task_worker_status()
