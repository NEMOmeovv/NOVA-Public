"""Owner approval endpoints for side-effecting NOVA Skills."""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request

from ..services.approval_service import (
    execute_approval,
    get_approval,
    reject_approval,
)
from .dependencies import require_user

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


def _require_same_origin(request: Request) -> None:
    site = request.headers.get("sec-fetch-site", "")
    if site and site not in {"same-origin", "none"}:
        raise HTTPException(status_code=403, detail="cross-site approval blocked")

    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    if not origin and not referer:
        raise HTTPException(status_code=403, detail="approval origin required")

    source = urlsplit(origin or referer)
    expected_host = request.headers.get("host", "").split(":")[0].lower()
    if (
        source.hostname != expected_host
        or source.scheme not in {"http", "https"}
        or source.username
        or source.password
    ):
        raise HTTPException(status_code=403, detail="approval origin rejected")


@router.get("/{approval_id}")
def approval_status(approval_id: str, request: Request):
    require_user(request)
    approval = get_approval(approval_id)
    if approval is None:
        raise HTTPException(status_code=404, detail="approval not found")
    return {"approval": approval}


@router.post("/{approval_id}/reject")
def approval_reject(approval_id: str, request: Request):
    require_user(request)
    _require_same_origin(request)
    try:
        approval = reject_approval(approval_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True, "approval": approval}


@router.post("/{approval_id}/approve")
def approval_approve(approval_id: str, request: Request):
    require_user(request)
    _require_same_origin(request)
    try:
        return execute_approval(approval_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"승인된 Skill 실행 실패: {exc}",
        ) from exc
