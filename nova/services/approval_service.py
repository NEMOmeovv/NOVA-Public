"""One-time approval store for side-effecting NOVA Skills."""
from __future__ import annotations

import time
import uuid
from copy import deepcopy
from threading import Lock

from .agent_trace import trace_event

DEFAULT_TTL_SECONDS = 300
_lock = Lock()
_records: dict[str, dict] = {}


def _public(record: dict) -> dict:
    now = time.time()
    return {
        "approval_id": record["id"],
        "skill": record["skill"],
        "summary": record["summary"],
        "status": record["status"],
        "expires_in_seconds": max(0, int(record["expires_at"] - now)),
    }


def _expire_locked() -> None:
    now = time.time()
    for record in _records.values():
        if record["status"] == "pending" and record["expires_at"] <= now:
            record["status"] = "expired"


def request_approval(
    skill: str,
    args: dict,
    *,
    summary: str,
    trace_id: str | None = None,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
) -> dict:
    ttl = max(30, min(int(ttl_seconds), 600))
    approval_id = "approve_" + uuid.uuid4().hex
    record = {
        "id": approval_id,
        "skill": str(skill),
        "args": deepcopy(args),
        "summary": str(summary)[:800],
        "status": "pending",
        "created_at": time.time(),
        "expires_at": time.time() + ttl,
        "trace_id": str(trace_id or ""),
        "result": None,
        "error": None,
        "continuation_steps": [],
    }
    with _lock:
        _expire_locked()
        _records[approval_id] = record

    trace_event(
        "approval.requested",
        trace_id,
        approval_id=approval_id,
        skill=skill,
        summary=record["summary"],
    )
    return _public(record)


def get_approval(approval_id: str) -> dict | None:
    key = str(approval_id or "").strip()
    with _lock:
        _expire_locked()
        record = _records.get(key)
        return _public(record) if record else None


def attach_continuation(
    approval_id: str,
    steps: list[dict],
) -> dict:
    key = str(approval_id or "").strip()
    with _lock:
        _expire_locked()
        record = _records.get(key)
        if record is None:
            raise ValueError("승인 요청을 찾지 못했습니다.")
        if record["status"] != "pending":
            raise ValueError(f"승인 대기 상태가 아닙니다: {record['status']}")
        record["continuation_steps"] = deepcopy(steps)
        return _public(record)


def claim_approval(approval_id: str) -> dict:
    key = str(approval_id or "").strip()
    with _lock:
        _expire_locked()
        record = _records.get(key)
        if record is None:
            raise ValueError("승인 요청을 찾지 못했습니다.")
        if record["status"] == "expired":
            raise ValueError("승인 요청이 만료되었습니다.")
        if record["status"] != "pending":
            raise ValueError(f"이미 처리된 승인 요청입니다: {record['status']}")
        record["status"] = "executing"
        return deepcopy(record)


def complete_approval(
    approval_id: str,
    *,
    result: dict | None = None,
    error: str | None = None,
) -> dict:
    key = str(approval_id or "").strip()
    with _lock:
        record = _records.get(key)
        if record is None:
            raise ValueError("승인 요청을 찾지 못했습니다.")
        record["status"] = "failed" if error else "completed"
        record["result"] = deepcopy(result)
        record["error"] = str(error or "") or None
        trace_id = record.get("trace_id") or None
        public = _public(record)

    trace_event(
        "approval.completed" if not error else "approval.failed",
        trace_id,
        approval_id=key,
        skill=record["skill"],
        error=str(error or ""),
    )
    return public


def execute_approval(approval_id: str) -> dict:
    """Consume one approval, execute its frozen Skill args, then resume workflow."""
    record = claim_approval(approval_id)
    trace_id = record.get("trace_id") or approval_id

    try:
        from ..skills.router import execute_agent_tool

        result = execute_agent_tool(
            record["skill"],
            dict(record["args"]),
            approval_granted=True,
            trace_id=trace_id,
        )

        continuation = None
        steps = record.get("continuation_steps")
        if isinstance(steps, list) and steps:
            from .scheduled_workflow import execute_scheduled_workflow

            continuation = execute_scheduled_workflow(
                steps,
                trace_id=trace_id,
            )

        approval = complete_approval(
            approval_id,
            result={
                "skill_result": result,
                "continuation": continuation,
            },
        )
        return {
            "ok": True,
            "approval": approval,
            "result": result,
            "continuation": continuation,
        }
    except Exception as exc:
        try:
            complete_approval(
                approval_id,
                error=f"{type(exc).__name__}: {exc}",
            )
        except ValueError:
            pass
        raise


def reject_approval(approval_id: str) -> dict:
    key = str(approval_id or "").strip()
    with _lock:
        _expire_locked()
        record = _records.get(key)
        if record is None:
            raise ValueError("승인 요청을 찾지 못했습니다.")
        if record["status"] != "pending":
            raise ValueError(f"승인할 수 없는 상태입니다: {record['status']}")
        record["status"] = "rejected"
        trace_id = record.get("trace_id") or None
        public = _public(record)

    trace_event(
        "approval.rejected",
        trace_id,
        approval_id=key,
        skill=record["skill"],
    )
    return public
