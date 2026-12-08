"""Execution layer shared by web slash commands and Discord commands."""
from __future__ import annotations

from ..reasoning_config import current_reasoning_budget
from ..scheduler import (
    delete_task,
    format_task,
    get_task_by_display_number,
    handle_schedule_chat,
    list_tasks,
    set_task_enabled,
)
from ..skills.router import execute_agent_tool
from .agent_trace import trace_event
from .approval_service import execute_approval, reject_approval
from .automation_service import handle_automation_chat


def _require_text(value: str, usage: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"사용법: {usage}")
    return text


def _parse_number(value: str, usage: str) -> int:
    text = _require_text(value, usage)
    token = text.split()[0]
    try:
        number = int(token)
    except ValueError as exc:
        raise ValueError(f"사용법: {usage}") from exc
    if number < 1:
        raise ValueError(f"사용법: {usage}")
    return number


def _parse_toggle(value: str) -> tuple[int, bool]:
    parts = str(value or "").strip().lower().split()
    if len(parts) != 2:
        raise ValueError("사용법: /schedule toggle <번호> <true|false>")
    try:
        number = int(parts[0])
    except ValueError as exc:
        raise ValueError(
            "사용법: /schedule toggle <번호> <true|false>"
        ) from exc
    if number < 1 or parts[1] not in {"true", "false", "on", "off", "켜기", "끄기"}:
        raise ValueError("사용법: /schedule toggle <번호> <true|false>")
    enabled = parts[1] in {"true", "on", "켜기"}
    return number, enabled


def execute_shared_slash_command(
    path: str,
    argument: str = "",
    *,
    request_id: str | None = None,
) -> dict:
    trace_event("command.start", request_id, command=path)

    if path == "/news":
        query = _require_text(argument, "/news <주제>")
        result = execute_agent_tool(
            "news_brief",
            {
                "query": query,
                "limit": 5,
                "_reasoning_budget": current_reasoning_budget(),
            },
        )
        reply = str(result.get("reply") or "")
        data = result.get("data") or {}

    elif path == "/schedule add":
        request = _require_text(argument, "/schedule add <예약 요청>")
        automation = handle_automation_chat(
            [{"role": "user", "content": request}],
            force_semantic=True,
            force_full_catalog=True,
            reasoning_budget_tokens=-1,
            max_tokens=900,
            timeout_seconds=540,
            require_schedule=True,
            request_id=request_id,
        )
        if automation is not None:
            reply = str(
                automation.get("reply")
                or "복합 예약 Workflow를 저장했습니다."
            )
            data = automation.get("data") or {}
        else:
            result = handle_schedule_chat(request)
            if result is None:
                raise ValueError(
                    "예약 시간과 작업을 함께 입력하십시오. "
                    "예: /schedule add 내일 오전 7시에 컴퓨터 켜줘"
                )
            reply = str(result.get("reply") or "예약 작업을 저장했습니다.")
            data = result.get("data") or {}

    elif path == "/schedule list":
        tasks = list_tasks()
        if not tasks:
            reply = "주인님, 등록된 예약 작업이 없습니다."
            data = {"tasks": []}
        else:
            body = "\n\n".join(format_task(task) for task in tasks)
            reply = "주인님, 현재 예약 작업입니다.\n\n" + body
            data = {"tasks": tasks}

    elif path == "/schedule delete":
        number = _parse_number(argument, "/schedule delete <번호>")
        task = get_task_by_display_number(number)
        if task is None:
            raise ValueError("해당 예약 번호를 찾지 못했습니다.")
        if not delete_task(int(task["id"])):
            raise ValueError("예약 작업 삭제에 실패했습니다.")
        reply = f"주인님, #{number} 예약 작업을 삭제했습니다."
        data = {"number": number, "deleted": True}

    elif path == "/schedule toggle":
        number, enabled = _parse_toggle(argument)
        task = get_task_by_display_number(number)
        if task is None:
            raise ValueError("해당 예약 번호를 찾지 못했습니다.")
        changed = set_task_enabled(int(task["id"]), enabled)
        changed["display_number"] = number
        state = "켰습니다" if enabled else "껐습니다"
        reply = f"주인님, #{number} 예약 작업을 {state}.\n{format_task(changed)}"
        data = {"task": changed, "enabled": enabled}

    elif path == "/approve":
        approval_id = _require_text(argument, "/approve <승인 ID>").split()[0]
        approved = execute_approval(approval_id)
        result = approved.get("result") or {}
        continuation = approved.get("continuation")
        reply = str(result.get("reply") or "주인님, 승인된 작업을 실행했습니다.")
        if isinstance(continuation, dict) and continuation.get("approval_required"):
            nested = continuation.get("approval") or {}
            nested_id = str(nested.get("approval_id") or "")
            if nested_id:
                reply += f" 다음 작업도 승인이 필요합니다: {nested_id}"
        data = approved

    elif path == "/reject":
        approval_id = _require_text(argument, "/reject <승인 ID>").split()[0]
        approval = reject_approval(approval_id)
        reply = "주인님, 해당 작업 실행을 거절했습니다."
        data = {"approval": approval}

    elif path == "/status":
        result = execute_agent_tool("runtime_status", {})
        reply = str(result.get("reply") or "")
        data = result.get("data") or {}

    elif path == "/pc_status":
        result = execute_agent_tool("pc_status", {})
        reply = str(result.get("reply") or "")
        data = result.get("data") or {}

    elif path == "/pc_wake":
        result = execute_agent_tool("pc_wake", {})
        reply = str(result.get("reply") or "")
        data = result.get("data") or {}

    elif path == "/pc_shutdown":
        confirm = str(argument or "").strip().lower()
        if confirm not in {"confirm", "true", "yes", "확인"}:
            reply = (
                "종료하지 않았습니다. 실제 종료하려면 "
                "/pc_shutdown confirm 을 입력하십시오."
            )
            data = {"confirmed": False}
        else:
            result = execute_agent_tool("pc_shutdown", {})
            reply = str(result.get("reply") or "")
            data = result.get("data") or {}

    else:
        raise ValueError(f"지원하지 않는 공통 명령입니다: {path}")

    trace_event("command.finish", request_id, command=path, ok=True)
    return {
        "reply": reply,
        "skill": path.lstrip("/").replace(" ", "_"),
        "data": data,
    }
