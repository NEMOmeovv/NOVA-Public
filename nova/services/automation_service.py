"""NOVA semantic automation adapter.

Meaning is decided by the shared Skill Planner after it reads the canonical
Skill Registry.  This module only converts that plan into a validated immediate
Workflow or a persisted Scheduler task.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..scheduler import create_task, format_task
from ..skills.pc_control import relative_delay_seconds_from_text
from .agent_trace import trace_event
from .scheduled_workflow import (
    execute_scheduled_workflow,
    normalize_workflow_steps,
    parse_scheduled_workflow,
    step_display,
    validate_workflow_steps,
)
from .skill_planner import plan_skill_request

TZ = ZoneInfo("Asia/Seoul")
MAX_DELAY_SECONDS = 315_360_000


def should_consider_automation(text: str) -> bool:
    """Cheap complexity gate for non-max modes only.

    Maximum reasoning bypasses this entirely. A single delayed shutdown stays
    on the dedicated Windows native timer path in lower reasoning modes.
    """
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False

    action_groups = (
        ("켜", "키", "부팅", "wake"),
        ("꺼", "끄", "종료", "shutdown"),
        ("재시작", "재부팅", "리부트"),
        ("잠가", "잠금", "락"),
        ("디코", "디스코드", "메시지", "보내", "전송"),
        ("루시드", "lucid", "노트", "커밋"),
        ("검색", "찾아", "조사", "뉴스"),
    )
    hits = sum(1 for group in action_groups if any(cue in lowered for cue in group))
    if hits >= 2:
        return True

    sequence_cues = (
        "그리고", "한 다음", "그다음", "다음에", "되면", "꺼지면",
        "켜지면", "종료되면", "완료되면", "하면서", "하고 나서",
    )
    return hits >= 1 and any(cue in lowered for cue in sequence_cues)



def _plan_steps(plan: dict) -> list[dict]:
    return normalize_workflow_steps(
        [
            {
                "action": step["skill"],
                "args": dict(step.get("args") or {}),
            }
            for step in plan.get("steps", [])
        ]
    )


def _enforce_state_truth(steps: list[dict], source_text: str) -> list[dict]:
    normalized = normalize_workflow_steps(steps)
    text = str(source_text or "").lower()
    actions = [step["action"] for step in normalized]

    completion_cues = (
        "껐다고", "꺼졌", "꺼지면", "종료되면", "종료된", "종료 확인",
    )
    if any(cue in text for cue in completion_cues):
        try:
            shutdown_index = actions.index("pc_shutdown")
            discord_index = next(
                i for i in range(shutdown_index + 1, len(actions))
                if actions[i] == "discord_notify"
            )
        except (ValueError, StopIteration):
            pass
        else:
            between = actions[shutdown_index + 1:discord_index]
            if "wait_pc_offline" not in between:
                normalized.insert(
                    shutdown_index + 1,
                    {
                        "action": "wait_pc_offline",
                        "args": {"timeout_seconds": 180},
                    },
                )

    return normalize_workflow_steps(normalized)


def _legacy_plan(plan: dict, source_text: str) -> dict | None:
    if plan.get("decision") == "no_tool":
        return None

    steps = _enforce_state_truth(_plan_steps(plan), source_text)
    if not steps:
        return None

    schedule = plan.get("schedule") or {}
    kind = str(schedule.get("kind") or "none")
    kind_map = {
        "none": "now",
        "delay": "relative",
        "at": "once",
        "daily": "daily",
        "weekdays": "weekdays",
    }
    timing_kind = kind_map.get(kind, "now")

    explicit_delay = relative_delay_seconds_from_text(source_text)
    if explicit_delay is not None:
        timing_kind = "relative"
        schedule = {
            **schedule,
            "kind": "delay",
            "delay_seconds": explicit_delay,
        }

    # Never allow a doubly-scheduled Windows native timer inside a NOVA
    # Scheduler plan. At future execution time the actual action is shutdown.
    if timing_kind != "now":
        for step in steps:
            if step["action"] == "pc_shutdown_schedule":
                step["action"] = "pc_shutdown"
                step["args"] = {}

    return {
        "title": str(plan.get("summary") or source_text).strip()[:80] or "자동화 작업",
        "timing_kind": timing_kind,
        "delay_seconds": int(schedule.get("delay_seconds") or 0),
        "run_at_local": str(schedule.get("run_at") or "").strip(),
        "time_of_day": str(schedule.get("time_of_day") or "").strip(),
        "steps": validate_workflow_steps(steps, source_text=source_text),
        "source_text": source_text,
    }


def plan_automation_request(
    text: str,
    *,
    messages: list[dict] | None = None,
    force_semantic: bool = False,
    force_full_catalog: bool = False,
    reasoning_budget_tokens: int = -1,
    max_tokens: int = 900,
    timeout_seconds: int = 540,
    request_id: str | None = None,
) -> dict | None:
    raw_text = str(text or "").strip()
    if not raw_text:
        return None
    if not force_semantic and not should_consider_automation(raw_text):
        return None

    history = messages or [{"role": "user", "content": raw_text}]
    started = time.monotonic()
    trace_event(
        "agent.plan_start",
        request_id,
        reasoning=(
            "unrestricted"
            if int(reasoning_budget_tokens) < 0
            else str(int(reasoning_budget_tokens))
        ),
    )
    try:
        semantic_plan = plan_skill_request(
            history,
            reasoning_budget_tokens=reasoning_budget_tokens,
            max_tokens=max_tokens,
            timeout_seconds=timeout_seconds,
            force_reasoning=force_full_catalog,
        )
        trace_event(
            "agent.plan",
            request_id,
            decision=str(semantic_plan.get("decision") or "no_tool"),
            summary=str(semantic_plan.get("summary") or "")[:240],
            schedule_kind=str(
                (semantic_plan.get("schedule") or {}).get("kind") or "none"
            ),
            skills=[
                str(step.get("skill") or "")
                for step in semantic_plan.get("steps", [])
                if isinstance(step, dict)
            ],
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    except RuntimeError as exc:
        trace_event(
            "agent.plan_failed",
            request_id,
            error=f"{type(exc).__name__}: {exc}",
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        # In maximum semantic mode, never replace failed reasoning with a
        # keyword parser that could execute a different intent.
        if force_semantic:
            raise
        semantic_plan = {"decision": "no_tool", "steps": [], "schedule": {}}

    normalized = _legacy_plan(semantic_plan, raw_text)
    if normalized is not None:
        return normalized
    if force_semantic:
        return None

    # Compatibility fallback is limited to lower reasoning modes. It preserves
    # old deterministic behavior without becoming the max-mode intent engine.
    fallback_steps = parse_scheduled_workflow(raw_text)
    if not fallback_steps:
        return None

    delay = relative_delay_seconds_from_text(raw_text)
    return {
        "title": raw_text[:80] or "자동화 작업",
        "timing_kind": "relative" if delay else "now",
        "delay_seconds": int(delay or 0),
        "run_at_local": "",
        "time_of_day": "",
        "steps": normalize_workflow_steps(fallback_steps),
        "source_text": raw_text,
    }


def _coerce_once_time(value: str, now: datetime) -> datetime:
    try:
        target = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("자동화 실행 시각을 해석하지 못했습니다.") from exc

    if target.tzinfo is None:
        target = target.replace(tzinfo=TZ)
    else:
        target = target.astimezone(TZ)
    if target <= now:
        raise ValueError("자동화 실행 시각이 이미 지났습니다.")
    return target


def _scheduled_task_from_plan(plan: dict, now: datetime) -> dict:
    kind = plan["timing_kind"]
    steps = plan["steps"]
    notify_discord = not any(
        step.get("action") == "discord_notify"
        for step in steps
    )

    if kind == "relative":
        delay = int(plan["delay_seconds"])
        if delay < 1 or delay > MAX_DELAY_SECONDS:
            raise ValueError("상대 예약 시간이 올바르지 않습니다.")
        target = now + timedelta(seconds=delay)
        return create_task(
            title=plan["title"],
            prompt=plan["source_text"],
            schedule_type="once",
            run_at=target.isoformat(timespec="seconds"),
            notify_discord=notify_discord,
            workflow_steps=steps,
        )

    if kind == "once":
        target = _coerce_once_time(plan["run_at_local"], now)
        return create_task(
            title=plan["title"],
            prompt=plan["source_text"],
            schedule_type="once",
            run_at=target.isoformat(timespec="seconds"),
            notify_discord=notify_discord,
            workflow_steps=steps,
        )

    if kind in {"daily", "weekdays"}:
        time_of_day = str(plan["time_of_day"] or "").strip()
        if not time_of_day:
            raise ValueError("반복 실행 시각이 없습니다.")
        return create_task(
            title=plan["title"],
            prompt=plan["source_text"],
            schedule_type=kind,
            time_of_day=time_of_day,
            notify_discord=notify_discord,
            workflow_steps=steps,
        )

    raise ValueError(f"예약 timing_kind가 아닙니다: {kind}")


def _workflow_lines(steps: list[dict]) -> str:
    return "\n".join(
        step_display(step, index)
        for index, step in enumerate(steps, start=1)
    )


def handle_automation_chat(
    messages: list[dict],
    *,
    force_semantic: bool = False,
    force_full_catalog: bool = False,
    reasoning_budget_tokens: int = -1,
    max_tokens: int = 900,
    timeout_seconds: int = 540,
    require_schedule: bool = False,
    request_id: str | None = None,
) -> dict | None:
    if not messages:
        return None

    latest = str(messages[-1].get("content") or "").strip()
    if not latest:
        return None

    plan = plan_automation_request(
        latest,
        messages=messages,
        force_semantic=force_semantic,
        force_full_catalog=force_full_catalog,
        reasoning_budget_tokens=reasoning_budget_tokens,
        max_tokens=max_tokens,
        timeout_seconds=timeout_seconds,
        request_id=request_id,
    )
    if plan is None:
        return None

    now = datetime.now(TZ)
    if require_schedule and plan["timing_kind"] == "now":
        return None

    if plan["timing_kind"] == "now":
        result = execute_scheduled_workflow(
            plan["steps"],
            trace_id=request_id,
        )
        if result.get("approval_required"):
            approval = result.get("approval") or {}
            approval_id = str(approval.get("approval_id") or "")
            summary = str(approval.get("summary") or "").strip()
            reply = (
                "주인님, 이 작업은 Windows PC에 변경을 가하므로 "
                "실행 전에 승인이 필요합니다."
            )
            if summary:
                reply += "\n\n" + summary
            if approval_id:
                reply += f"\n\n승인 ID: {approval_id}"
            return {
                "skill": (
                    "workflow"
                    if len(plan["steps"]) > 1
                    else plan["steps"][0]["action"]
                ),
                "reply": reply,
                "data": {
                    "ok": False,
                    "approval_required": True,
                    "approval": approval,
                    "plan": plan,
                    "result": result,
                },
            }

        return {
            "skill": "workflow" if len(plan["steps"]) > 1 else plan["steps"][0]["action"],
            "reply": (
                "주인님, 요청을 Skill로 해석해 실행했습니다.\n"
                + _workflow_lines(plan["steps"])
            ),
            "data": {
                "ok": True,
                "plan": plan,
                "result": result,
            },
        }

    task = _scheduled_task_from_plan(plan, now)
    trace_event(
        "agent.scheduled",
        request_id,
        task_id=task.get("id"),
        schedule_type=task.get("schedule_type"),
        skills=[step["action"] for step in plan["steps"]],
    )
    return {
        "skill": "scheduler_workflow",
        "reply": (
            "주인님, 요청을 Skill Workflow로 해석해 예약했습니다.\n"
            f"{format_task(task)}\n"
            + _workflow_lines(plan["steps"])
        ),
        "data": task,
    }
