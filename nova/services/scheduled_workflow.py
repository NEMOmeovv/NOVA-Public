"""Validated multi-step workflows for NOVA scheduled tasks.

Semantic interpretation is performed by the local LLM. This module validates
the plan against an allowlist and executes the persisted Steps deterministically.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from ..skills.registry import SKILLS, skill_ids, validate_skill_call
from .agent_trace import trace_event
from .approval_service import attach_continuation

MAX_WORKFLOW_STEPS = 8
ALLOWED_ACTIONS = set(skill_ids(workflow_only=True))
ACTION_LABELS = {
    skill_id: SKILLS[skill_id]["name"]
    for skill_id in ALLOWED_ACTIONS
}

# These Skills have explicit machine-readable success contracts.
RESULT_EXPECTATIONS = {
    "pc_wake": ("ok", True),
    "pc_shutdown": ("ok", True),
    "pc_restart": ("ok", True),
    "pc_lock": ("ok", True),
    "discord_notify": ("ok", True),
    "wait_pc_online": ("online", True),
    "wait_pc_offline": ("offline", True),
    "pc_shutdown_cancel": ("cancelled", True),
}


def _clean_message(value: str) -> str:
    return " ".join(str(value or "").split()).strip()[:1900]


def normalize_workflow_steps(steps: list[dict] | None) -> list[dict]:
    if not steps:
        return []
    if not isinstance(steps, list):
        raise ValueError("workflow_steps must be a list")
    if len(steps) > MAX_WORKFLOW_STEPS:
        raise ValueError(f"Workflow Step은 최대 {MAX_WORKFLOW_STEPS}개까지 지원합니다.")

    normalized = []
    for index, raw in enumerate(steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"Workflow Step #{index} 형식이 올바르지 않습니다.")
        action = str(raw.get("action") or raw.get("skill") or "").strip()
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"Workflow에서 지원하지 않는 Skill입니다: {action}")
        args = raw.get("args") if isinstance(raw.get("args"), dict) else {}
        if action in {"wait_pc_online", "wait_pc_offline"} and "timeout_seconds" not in args:
            args = {**args, "timeout_seconds": 180}
        clean_args = validate_skill_call(action, args)
        normalized.append({"action": action, "args": clean_args})
    return normalized



def _required_state_dependencies(action: str, source_text: str) -> tuple[str, ...]:
    text = str(source_text or "").lower()
    if not text:
        return ()

    if action == "pc_shutdown" and any(
        cue in text
        for cue in (
            "껐다고", "꺼졌", "꺼지면", "꺼진 뒤",
            "종료되면", "종료된 뒤", "종료 확인",
        )
    ):
        return ("wait_pc_offline",)

    if action == "pc_wake" and any(
        cue in text
        for cue in (
            "켜지면", "켜진 뒤", "켜졌", "부팅되면",
            "부팅된 뒤", "온라인 되면", "온라인되면",
        )
    ):
        return ("wait_pc_online",)

    if action == "pc_restart" and any(
        cue in text
        for cue in (
            "재시작되면", "재시작된 뒤", "재부팅되면",
            "재부팅된 뒤", "다시 켜지면",
        )
    ):
        return ("wait_pc_offline", "wait_pc_online")

    return ()


def validate_workflow_steps(
    steps: list[dict] | None,
    *,
    source_text: str = "",
) -> list[dict]:
    """Validate a plan and enforce only state dependencies the request implies."""
    normalized = normalize_workflow_steps(steps)
    if not normalized:
        return []

    validated: list[dict] = []
    skip_original_indices: set[int] = set()

    for index, step in enumerate(normalized):
        if index in skip_original_indices:
            continue

        validated.append(step)
        dependencies = _required_state_dependencies(step["action"], source_text)
        if not dependencies or index >= len(normalized) - 1:
            continue

        cursor = index + 1
        for dependency in dependencies:
            if (
                cursor < len(normalized)
                and normalized[cursor]["action"] == dependency
            ):
                validated.append(normalized[cursor])
                skip_original_indices.add(cursor)
                cursor += 1
                continue

            validated.append(
                {
                    "action": dependency,
                    "args": {"timeout_seconds": 180},
                }
            )

        if len(validated) > MAX_WORKFLOW_STEPS:
            raise ValueError(
                "상태 확인 Step을 포함하면 Workflow 최대 Step 수를 초과합니다."
            )

    return normalize_workflow_steps(validated)


def _tool_result_success(action: str, tool_result: dict) -> tuple[bool, str]:
    """Evaluate the actual Tool result rather than assuming no exception=success."""
    if not isinstance(tool_result, dict):
        return False, "Skill 결과 형식이 올바르지 않습니다."

    data = tool_result.get("data")
    if not isinstance(data, dict):
        data = {}

    error = str(data.get("error") or "").strip()
    if error:
        return False, error

    if "ok" in data and data.get("ok") is not True:
        return False, f"ok={data.get('ok')!r}"

    expectation = RESULT_EXPECTATIONS.get(action)
    if expectation is not None:
        key, expected = expectation
        if data.get(key) is not expected:
            return False, f"{key}={data.get(key)!r}, expected={expected!r}"

    return True, ""


def workflow_labels(steps: list[dict] | None) -> list[str]:
    return [
        ACTION_LABELS.get(
            str(step.get("action") or ""),
            str(step.get("action") or ""),
        )
        for step in normalize_workflow_steps(steps)
    ]


def workflow_summary(steps: list[dict] | None) -> str:
    return " → ".join(workflow_labels(steps))


def step_display(step: dict, seq: int | None = None) -> str:
    normalized = normalize_workflow_steps([step])[0]
    label = ACTION_LABELS[normalized["action"]]
    prefix = f"{seq}. " if seq is not None else ""
    if normalized["action"] == "discord_notify":
        return f'{prefix}{label} — "{normalized["args"]["message"]}"'
    if normalized["action"] in {"wait_pc_online", "wait_pc_offline"}:
        return (
            f"{prefix}{label} "
            f"(최대 {normalized['args']['timeout_seconds']}초)"
        )
    return prefix + label


def _pc_wake_match(text: str) -> re.Match[str] | None:
    return re.search(
        r"(?:컴퓨터|컴터|본체|윈도우|pc)(?:를|을)?\s*(?:켜|키|부팅)",
        text,
        flags=re.IGNORECASE,
    )


def _pc_shutdown_match(text: str) -> re.Match[str] | None:
    return re.search(
        r"(?:컴퓨터|컴터|본체|윈도우|pc)(?:를|을)?\s*(?:꺼|끄|종료)",
        text,
        flags=re.IGNORECASE,
    )


def _discord_match(text: str) -> re.Match[str] | None:
    return re.search(
        r"(?:디코|디스코드)(?:로|에)?(?P<body>.{0,180}?)(?:보내|전송)",
        text,
        flags=re.IGNORECASE,
    )


def _quoted_message(text: str) -> str:
    for pattern in (
        r'"([^"]+)"',
        r"'([^']+)'",
        r"“([^”]+)”",
        r"‘([^’]+)’",
    ):
        match = re.search(pattern, text)
        if match:
            return _clean_message(match.group(1))
    return ""


def _discord_message(text: str, match: re.Match[str]) -> str:
    quoted = _quoted_message(text)
    if quoted:
        return quoted

    body = _clean_message(match.group("body"))
    body = re.sub(r"^(?:로|에)\s*", "", body)
    body = re.sub(r"^(?:문자|메시지|알림)\s*", "", body)
    body = re.sub(r"(?:라는|이라고|라고)\s*$", "", body).strip()
    return body or "NOVA 예약 Workflow를 실행했습니다."


def parse_scheduled_workflow(action_text: str) -> list[dict]:
    """Minimal deterministic fallback if the semantic planner fails."""
    text = str(action_text or "").strip()
    wake = _pc_wake_match(text)
    shutdown = _pc_shutdown_match(text)
    discord = _discord_match(text)

    candidates: list[tuple[int, dict[str, Any]]] = []
    if wake:
        candidates.append((wake.start(), {"action": "pc_wake", "args": {}}))
    if shutdown:
        candidates.append(
            (shutdown.start(), {"action": "pc_shutdown", "args": {}})
        )
    if discord:
        candidates.append(
            (
                discord.start(),
                {
                    "action": "discord_notify",
                    "args": {"message": _discord_message(text, discord)},
                },
            )
        )

    if len(candidates) < 2:
        return []

    candidates.sort(key=lambda item: item[0])
    steps = [item[1] for item in candidates]

    # If the fallback sees shutdown followed by a notification, verify the PC
    # is actually offline before claiming that shutdown completed.
    shutdown_index = next(
        (i for i, step in enumerate(steps) if step["action"] == "pc_shutdown"),
        None,
    )
    discord_index = next(
        (i for i, step in enumerate(steps) if step["action"] == "discord_notify"),
        None,
    )
    if (
        shutdown_index is not None
        and discord_index is not None
        and shutdown_index < discord_index
    ):
        steps.insert(
            shutdown_index + 1,
            {
                "action": "wait_pc_offline",
                "args": {"timeout_seconds": 180},
            },
        )

    return normalize_workflow_steps(steps)


def should_plan_scheduled_workflow(action_text: str) -> bool:
    # Time parsing only decides *when*. Semantic Skill selection is delegated
    # to the shared reasoning planner for every scheduled action.
    return bool(str(action_text or "").strip())


def plan_scheduled_workflow(action_text: str) -> list[dict]:
    """Use NOVA's shared Skill Registry planner for scheduled actions."""
    text = str(action_text or "").strip()
    if not text:
        return []
    try:
        from .skill_planner import plan_skill_request

        plan = plan_skill_request(
            [{"role": "user", "content": text}],
            reasoning_budget_tokens=-1,
            max_tokens=900,
            timeout_seconds=540,
        )
        steps = [
            {"action": item["skill"], "args": item.get("args", {})}
            for item in plan.get("steps", [])
        ]
        return validate_workflow_steps(steps, source_text=text) if steps else []
    except Exception:
        # Last-resort compatibility fallback; it never outranks semantic planning.
        return parse_scheduled_workflow(text)



def execute_scheduled_workflow(
    steps: list[dict],
    *,
    trace_id: str | None = None,
) -> dict:
    """Execute a validated Workflow and stop on the first unsuccessful result."""
    validated = validate_workflow_steps(steps)
    if not validated:
        raise ValueError("실행할 Workflow Step이 없습니다.")

    from ..skills.router import execute_agent_tool

    trace_event(
        "workflow.start",
        trace_id,
        skills=[step["action"] for step in validated],
        step_count=len(validated),
    )

    results = []
    workflow_started = time.monotonic()
    for seq, step in enumerate(validated, start=1):
        action = step["action"]
        step_started = time.monotonic()
        trace_event(
            "workflow.step_start",
            trace_id,
            seq=seq,
            action=action,
            arg_keys=sorted(step["args"].keys()),
        )
        try:
            tool_result = execute_agent_tool(
                action,
                dict(step["args"]),
                trace_id=trace_id,
            )
        except Exception as exc:
            duration_ms = int((time.monotonic() - step_started) * 1000)
            trace_event(
                "workflow.step_failed",
                trace_id,
                seq=seq,
                action=action,
                duration_ms=duration_ms,
                error=f"{type(exc).__name__}: {exc}",
            )
            raise RuntimeError(
                f"Workflow Step #{seq} {ACTION_LABELS.get(action, action)} 실패: {exc}"
            ) from exc

        tool_data = (
            tool_result.get("data", {})
            if isinstance(tool_result, dict)
            else {}
        )
        if isinstance(tool_data, dict) and tool_data.get("approval_required"):
            approval = tool_data.get("approval")
            if not isinstance(approval, dict) or not approval.get("approval_id"):
                raise RuntimeError("승인 Skill이 유효한 approval_id를 반환하지 않았습니다.")
            remaining = validated[seq:]
            if remaining:
                attach_continuation(
                    str(approval["approval_id"]),
                    remaining,
                )
            duration_ms = int((time.monotonic() - step_started) * 1000)
            result_entry = {
                "seq": seq,
                "action": action,
                "label": ACTION_LABELS.get(action, action),
                "ok": False,
                "approval_required": True,
                "result": tool_data,
                "reply": tool_result.get("reply", ""),
            }
            results.append(result_entry)
            trace_event(
                "workflow.approval_required",
                trace_id,
                seq=seq,
                action=action,
                approval_id=str(approval["approval_id"]),
                duration_ms=duration_ms,
            )
            return {
                "ok": False,
                "approval_required": True,
                "approval": approval,
                "steps": results,
                "remaining_steps": remaining,
                "summary": workflow_summary(validated),
            }

        ok, detail = _tool_result_success(action, tool_result)
        duration_ms = int((time.monotonic() - step_started) * 1000)
        result_entry = {
            "seq": seq,
            "action": action,
            "label": ACTION_LABELS.get(action, action),
            "ok": ok,
            "result": tool_result.get("data", {}) if isinstance(tool_result, dict) else {},
            "reply": tool_result.get("reply", "") if isinstance(tool_result, dict) else "",
        }
        if detail:
            result_entry["error"] = detail
        results.append(result_entry)

        trace_event(
            "workflow.step_result",
            trace_id,
            seq=seq,
            action=action,
            ok=ok,
            duration_ms=duration_ms,
            error=detail or "",
        )

        if not ok:
            raise RuntimeError(
                f"Workflow Step #{seq} {ACTION_LABELS.get(action, action)} 실패: {detail}"
            )

    trace_event(
        "workflow.finish",
        trace_id,
        ok=True,
        step_count=len(results),
        duration_ms=int((time.monotonic() - workflow_started) * 1000),
    )
    return {
        "ok": True,
        "steps": results,
        "summary": workflow_summary(validated),
    }
