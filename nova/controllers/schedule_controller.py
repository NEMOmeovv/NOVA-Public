"""예약 작업 CRUD Controller."""

from fastapi import APIRouter, HTTPException, Request

from ..models.schemas import ScheduleEnabledRequest, ScheduleRequest
from ..scheduler import (
    create_task,
    delete_task,
    list_tasks,
    set_task_enabled,
    update_task,
)
from .dependencies import require_user

router = APIRouter(prefix="/api/schedules", tags=["schedule"])


@router.get("")
def schedules(request: Request):
    require_user(request)
    return {"items": list_tasks()}


@router.post("")
def schedule_create(body: ScheduleRequest, request: Request):
    require_user(request)
    try:
        return create_task(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/{task_id}")
def schedule_update(
    task_id: int,
    body: ScheduleRequest,
    request: Request,
):
    require_user(request)
    try:
        return update_task(task_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{task_id}/enabled")
def schedule_enabled(
    task_id: int,
    body: ScheduleEnabledRequest,
    request: Request,
):
    require_user(request)
    try:
        return set_task_enabled(task_id, body.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{task_id}")
def schedule_delete(task_id: int, request: Request):
    require_user(request)
    if not delete_task(task_id):
        raise HTTPException(
            status_code=404,
            detail="예약 작업을 찾지 못했습니다.",
        )
    return {"ok": True}
