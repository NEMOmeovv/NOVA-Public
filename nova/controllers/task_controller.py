"""Durable Task Runtime API."""
from fastapi import APIRouter, HTTPException, Request

from ..models.schemas import TaskClassifyRequest, TaskCreateRequest, TaskPlanRequest
from ..services import task_service
from .dependencies import require_user

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _call(fn):
    try:
        return fn()
    except ValueError as exc:
        detail = str(exc)
        status = 404 if detail == "task not found" else 400
        raise HTTPException(status_code=status, detail=detail) from exc


@router.get("")
def tasks(request: Request, limit: int = 50, status: str | None = None):
    require_user(request)
    return {"items": _call(lambda: task_service.list_tasks(limit, status))}


@router.post("")
def task_create(body: TaskCreateRequest, request: Request):
    require_user(request)
    return _call(lambda: task_service.create_task(body.model_dump()))


@router.post("/plan")
def task_plan(body: TaskPlanRequest, request: Request):
    require_user(request)
    return _call(lambda: task_service.create_planned_task(body.model_dump()))


@router.post("/classify")
def task_classify(body: TaskClassifyRequest, request: Request):
    require_user(request)
    return task_service.classify_request(body.text)


@router.get("/worker/status")
def worker_status(request: Request):
    require_user(request)
    return task_service.worker_status()


@router.post("/recover")
def recover(request: Request):
    require_user(request)
    return task_service.recover_tasks()


@router.get("/{task_id}")
def task_get(task_id: str, request: Request):
    require_user(request)
    return _call(lambda: task_service.get_task(task_id))


@router.get("/{task_id}/context")
def task_context(task_id: str, request: Request):
    require_user(request)
    return _call(lambda: task_service.task_context(task_id))


@router.post("/{task_id}/pause")
def task_pause(task_id: str, request: Request):
    require_user(request)
    return _call(lambda: task_service.pause_task(task_id))


@router.post("/{task_id}/resume")
def task_resume(task_id: str, request: Request):
    require_user(request)
    return _call(lambda: task_service.resume_task(task_id))


@router.post("/{task_id}/cancel")
def task_cancel(task_id: str, request: Request):
    require_user(request)
    return _call(lambda: task_service.cancel_task(task_id))
