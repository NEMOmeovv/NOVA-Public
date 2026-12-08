"""웹 채팅 Controller."""

import hashlib
import logging
import re
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from ..memory_store import compact_staging
from ..models.schemas import (
    ChatRequest,
    ConversationEndRequest,
    ReasoningSettingsRequest,
)
from ..reasoning_config import reasoning_profile, set_reasoning_mode
from ..command_registry import public_command_catalog
from ..services.agent_trace import read_trace_events
from ..services.chat_service import ChatServiceError, process_chat
from ..services.lucid_conversation_archive import archive_turn
from ..services.lucid_conversation_autosync import finalize_conversation
from .dependencies import require_user


LOGGER = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])


def _latest_user_text(messages: list[dict]) -> str:
    for item in reversed(messages):
        if item.get("role") != "user":
            continue
        text = str(item.get("content", "")).strip()
        if text:
            return text
    return ""


def _session_id(body: ChatRequest, messages: list[dict]) -> str:
    explicit = str(body.session_id or "").strip()
    if explicit:
        return explicit[:200]

    first_user = next(
        (
            str(item.get("content", "")).strip()
            for item in messages
            if item.get("role") == "user"
            and str(item.get("content", "")).strip()
        ),
        "nova-chat",
    )
    digest = hashlib.sha256(first_user.encode("utf-8")).hexdigest()[:16]
    return f"legacy-{digest}"


def _session_title(body: ChatRequest, messages: list[dict]) -> str:
    explicit = re.sub(r"\s+", " ", str(body.session_title or "")).strip()
    if explicit:
        return explicit[:100]

    first_user = next(
        (
            re.sub(r"\s+", " ", str(item.get("content", ""))).strip()
            for item in messages
            if item.get("role") == "user"
            and str(item.get("content", "")).strip()
        ),
        "NOVA 대화",
    )
    return first_user[:100]




@router.get("/reasoning")
def reasoning_status(request: Request):
    require_user(request)
    mode, profile = reasoning_profile()
    return {"mode": mode, "profile": profile}


@router.post("/reasoning")
def reasoning_update(body: ReasoningSettingsRequest, request: Request):
    require_user(request)
    try:
        mode = set_reasoning_mode(body.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _, profile = reasoning_profile(mode)
    return {"mode": mode, "profile": profile}


@router.post("/chat/session/end")
def chat_session_end(body: ConversationEndRequest, request: Request):
    require_user(request)
    try:
        return finalize_conversation(body.session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/chat/commands")
def chat_commands(request: Request):
    require_user(request)
    return {"commands": public_command_catalog()}


@router.get("/chat/trace/{trace_id}")
def chat_trace(trace_id: str, request: Request):
    require_user(request)
    safe_trace_id = str(trace_id or "").strip()[:160]
    if not safe_trace_id:
        raise HTTPException(status_code=400, detail="trace id required")
    return {
        "trace_id": safe_trace_id,
        "events": read_trace_events(safe_trace_id, limit=160),
    }


@router.post("/chat")
def chat_api(
    body: ChatRequest,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """HTTP 검증 후 실제 채팅 처리는 chat_service에 위임합니다."""
    require_user(request)
    messages = [item.model_dump() for item in body.messages]
    session_id = _session_id(body, messages)
    request_id = str(body.request_id or "").strip()[:128] or uuid4().hex

    try:
        response, needs_compaction = process_chat(
            messages,
            session_id=session_id,
            reasoning_mode=body.reasoning_mode,
            request_id=request_id,
        )
    except ChatServiceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.detail,
        ) from exc

    session_title = _session_title(body, messages)
    archive_result = {"ok": False, "reason": "not_attempted"}
    try:
        archive_result = archive_turn(
            session_id=session_id,
            title=session_title,
            user_text=_latest_user_text(messages),
            assistant_text=str(response.get("reply", "")),
            request_id=request_id,
        )
    except Exception as exc:
        LOGGER.exception("LUCID conversation archive failed")
        archive_result = {
            "ok": False,
            "reason": "archive_error",
            "error": str(exc),
        }

    response["session_id"] = session_id
    response["request_id"] = request_id
    response["lucid_archive"] = archive_result
    response["lucid_autosync"] = archive_result.get("autosync") or {
        "ok": False,
        "reason": "not_scheduled",
    }

    if needs_compaction:
        background_tasks.add_task(compact_staging)

    return response
