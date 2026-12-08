"""Semantic Skill Planner for NOVA.

Architecture:
1. A small local, non-thinking Skill Index pass decides only whether the user
   is asking NOVA to act and retrieves likely Skill IDs.
2. The configured reasoning model receives only those detailed Skill manuals
   and performs the actual max-reasoning intent/order/schedule planning.
3. Every returned call is validated against the canonical Skill Registry.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from ..llm import complete
from ..skills.registry import (
    SKILLS,
    planner_manual,
    retrieval_terms,
    skill_ids,
    validate_skill_call,
)

TZ = ZoneInfo("Asia/Seoul")

MAX_PLANNER_OUTPUT_TOKENS = 384
MAX_CANDIDATE_SKILLS = 7

_ARG_PROPERTIES = {
    "query": {"type": "string"},
    "limit": {"type": "integer"},
    "index": {"type": "integer"},
    "currency": {"type": "string"},
    "amount": {"type": "number"},
    "region": {"type": "string"},
    "station": {"type": "string"},
    "path": {"type": "string"},
    "title": {"type": "string"},
    "content": {"type": "string"},
    "url": {"type": "string"},
    "target_id": {"type": "string"},
    "max_chars": {"type": "integer"},
    "overwrite": {"type": "boolean"},
    "delay_seconds": {"type": "integer"},
    "timeout_seconds": {"type": "integer"},
    "message": {"type": "string"},
}

_ALL_SKILL_IDS = skill_ids()


def _plan_schema(candidate_ids: list[str]) -> dict:
    candidates = candidate_ids or _ALL_SKILL_IDS
    return {
        "type": "json_schema",
        "schema": {
            "type": "object",
            "properties": {
                "decision": {
                    "type": "string",
                    "enum": ["no_tool", "tool", "workflow"],
                },
                "summary": {"type": "string", "maxLength": 160},
                "schedule": {
                    "type": "object",
                    "properties": {
                        "kind": {
                            "type": "string",
                            "enum": ["none", "delay", "at", "daily", "weekdays"],
                        },
                        "delay_seconds": {"type": "integer", "minimum": 0},
                        "run_at": {"type": "string"},
                        "time_of_day": {"type": "string"},
                    },
                    "required": [
                        "kind",
                        "delay_seconds",
                        "run_at",
                        "time_of_day",
                    ],
                    "additionalProperties": False,
                },
                "steps": {
                    "type": "array",
                    "maxItems": 8,
                    "items": {
                        "type": "object",
                        "properties": {
                            "skill": {"type": "string", "enum": candidates},
                            "args": {
                                "type": "object",
                                "properties": _ARG_PROPERTIES,
                                "additionalProperties": False,
                            },
                        },
                        "required": ["skill", "args"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["decision", "summary", "schedule", "steps"],
            "additionalProperties": False,
        },
    }


def _safe_history(
    messages: list[dict],
    max_messages: int = 6,
    max_chars: int = 5000,
) -> list[dict]:
    selected = []
    used = 0
    for item in reversed(messages[-max_messages:]):
        role = item.get("role")
        text = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not text:
            continue
        remaining = max_chars - used
        if remaining <= 0:
            break
        text = text[-min(len(text), remaining, 2200):]
        selected.append({"role": role, "content": text})
        used += len(text)
    selected.reverse()
    return selected


def _normalize_schedule(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raw = {}
    kind = str(raw.get("kind") or "none")
    if kind not in {"none", "delay", "at", "daily", "weekdays"}:
        kind = "none"
    try:
        delay = max(0, int(raw.get("delay_seconds") or 0))
    except (TypeError, ValueError):
        delay = 0
    return {
        "kind": kind,
        "delay_seconds": delay,
        "run_at": str(raw.get("run_at") or "").strip(),
        "time_of_day": str(raw.get("time_of_day") or "").strip(),
    }


def _normalize_plan(data: dict) -> dict:
    decision = str(data.get("decision") or "no_tool")
    if decision not in {"no_tool", "tool", "workflow"}:
        decision = "no_tool"

    steps = []
    for raw_step in data.get("steps") or []:
        if not isinstance(raw_step, dict):
            continue
        skill = str(raw_step.get("skill") or "").strip()
        args = raw_step.get("args")
        if not isinstance(args, dict):
            args = {}
        try:
            clean_args = validate_skill_call(skill, args)
        except (TypeError, ValueError):
            continue
        steps.append({"skill": skill, "args": clean_args})

    if decision == "tool" and len(steps) != 1:
        decision = "workflow" if len(steps) > 1 else "no_tool"
    if decision == "workflow" and len(steps) < 2:
        decision = "tool" if len(steps) == 1 else "no_tool"
    if decision == "no_tool":
        steps = []

    return {
        "decision": decision,
        "summary": str(data.get("summary") or "").strip()[:160],
        "schedule": _normalize_schedule(data.get("schedule") or {}),
        "steps": steps,
    }


def _no_tool_plan() -> dict:
    return {
        "decision": "no_tool",
        "summary": "",
        "schedule": {
            "kind": "none",
            "delay_seconds": 0,
            "run_at": "",
            "time_of_day": "",
        },
        "steps": [],
    }


def _candidate_scores(text: str) -> dict[str, tuple[int, int]]:
    """Return retrieval metadata only: earliest mention and lexical score."""
    lowered = str(text or "").lower()
    scores: dict[str, tuple[int, int]] = {}
    for skill_id in _ALL_SKILL_IDS:
        score = 0
        positions = []
        for term in retrieval_terms(skill_id):
            needle = term.lower()
            index = lowered.find(needle)
            if index >= 0:
                positions.append(index)
                score += max(1, len(term))
        if positions:
            scores[skill_id] = (min(positions), score)
    return scores


def _expand_candidates(candidate_ids: list[str]) -> list[str]:
    """Keep source order and place state-verification manuals beside actions."""
    result: list[str] = []
    for skill_id in candidate_ids:
        if skill_id not in SKILLS or skill_id in result:
            continue
        result.append(skill_id)

        dependency = None
        if skill_id == "pc_wake":
            dependency = "wait_pc_online"
        elif skill_id == "pc_shutdown":
            dependency = "wait_pc_offline"
        elif skill_id == "pc_restart":
            dependency = "wait_pc_online"

        if dependency and dependency in SKILLS and dependency not in result:
            result.append(dependency)

    return result[:MAX_CANDIDATE_SKILLS]


def retrieve_skill_candidates(messages: list[dict]) -> dict:
    """Retrieve manuals only; never decide final intent or execution.

    The reasoning planner still decides whether the user is issuing a command,
    which Skills to call, order, timing and state dependencies.
    """
    if not messages:
        return {"actionable": False, "candidates": []}

    latest = str(messages[-1].get("content") or "").strip()
    if not latest:
        return {"actionable": False, "candidates": []}

    latest_scores = _candidate_scores(latest)
    scores = dict(latest_scores)

    # Generic execution follow-ups may rely entirely on the previous turn.
    followup_action = any(
        cue in latest.lower()
        for cue in (
            "해줘", "해 줘", "실행해", "진행해", "그거 해", "그렇게 해",
            "취소해", "다시 해", "해봐", "해 봐",
        )
    )
    if not latest_scores and followup_action:
        for item in messages[-5:-1]:
            text = str(item.get("content") or "")
            for skill_id, metadata in _candidate_scores(text).items():
                current = scores.get(skill_id)
                if current is None or metadata[0] < current[0] or (
                    metadata[0] == current[0] and metadata[1] > current[1]
                ):
                    scores[skill_id] = metadata

    if not scores:
        return {"actionable": False, "candidates": []}

    ranked = [
        skill_id
        for skill_id, _ in sorted(
            scores.items(),
            key=lambda item: (item[1][0], -item[1][1], item[0]),
        )
    ][:MAX_CANDIDATE_SKILLS]
    candidates = _expand_candidates(ranked)
    return {
        "actionable": bool(candidates),
        "candidates": candidates,
    }


def _planner_rules(candidate_ids: list[str]) -> str:
    # Empty shortlist means explicit semantic planning over the entire catalog.
    # Retrieval is an optimization, never an authorization gate.
    manual = planner_manual(only_ids=candidate_ids or None)
    return f"""당신은 NOVA의 실행 Agent Planner입니다.
아래 Skill은 실제로 호출할 수 있습니다. 사용자의 문장을 자연어 의미로 이해해
실제 실행 요청인지, 단순 기능 질문인지 먼저 구분한 뒤 필요한 Skill과 순서를 고르십시오.

Skill Manual:
{manual}

판단 규칙:
- 사용자가 "해줘", "꺼", "켜", "보내", "실행해"처럼 실제 행동을 요구하면
  가능한 Skill을 사용해야 하며 no_tool로 돌리지 마십시오.
- "그 기능 있어?", "어떻게 동작해?"처럼 설명만 묻는 경우에는 no_tool입니다.
- 상대/절대 미래시간은 schedule에 구조화합니다.
- 실제 종료 완료 뒤 다음 행동을 요구하면
  pc_shutdown -> wait_pc_offline -> 다음 Skill 순서입니다.
- 실제 부팅 완료 뒤 다음 행동을 요구하면
  pc_wake -> wait_pc_online -> 다음 Skill 순서입니다.
- Skill 명령 전달 성공과 물리 상태 완료를 혼동하지 마십시오.
- approval=always Skill은 요청 의미에 맞으면 계획에 포함하십시오. 다만 사용자가 이미 승인했다고 가정하지 마십시오. 실제 승인은 실행 계층이 별도로 받습니다.
- 사용자가 지정한 메시지는 가능한 한 그대로 보존하십시오.
- 요청하지 않은 행동은 추가하지 마십시오.

예시:
사용자: 1시간 5분 뒤에 컴터 끄고, 껐다고 디코 보내
정답 성격: workflow, delay=3900,
pc_shutdown -> wait_pc_offline -> discord_notify

사용자: 너 컴퓨터 끄는 기능 있어?
정답 성격: no_tool
"""


def _compact_plan(data: dict) -> dict:
    """Convert the tiny planner JSON into the canonical validated shape."""
    raw_steps = []
    source_steps = data.get("s") if isinstance(data.get("s"), list) else data.get("steps")
    for item in source_steps or []:
        if isinstance(item, list) and item:
            skill = str(item[0] or "")
            args = item[1] if len(item) > 1 and isinstance(item[1], dict) else {}
            raw_steps.append({"skill": skill, "args": args})
        elif isinstance(item, dict):
            raw_steps.append(item)

    schedule = data.get("schedule")
    if not isinstance(schedule, dict):
        try:
            delay = max(
                0,
                int(data.get("delay") or data.get("delay_seconds") or 0),
            )
        except (TypeError, ValueError):
            delay = 0
        kind = str(data.get("k") or data.get("kind") or ("delay" if delay else "none"))
        schedule = {
            "kind": kind,
            "delay_seconds": delay,
            "run_at": str(data.get("run") or data.get("run_at") or ""),
            "time_of_day": str(data.get("time") or data.get("time_of_day") or ""),
        }

    return _normalize_plan(
        {
            "decision": data.get("d") or data.get("decision"),
            "summary": data.get("summary", ""),
            "schedule": schedule,
            "steps": raw_steps,
        }
    )


def _run_planner(
    messages: list[dict],
    *,
    candidate_ids: list[str],
    reasoning_budget_tokens: int,
    max_tokens: int,
    timeout_seconds: int,
) -> dict:
    """Let the configured reasoning model decide intent, order and timing."""
    now = datetime.now(TZ)
    system = (
        _planner_rules(candidate_ids)
        + "\n현재 한국 시간: "
        + now.isoformat(timespec="seconds")
        + """
반드시 JSON 계획만 반환하십시오.
decision은 no_tool/tool/workflow 중 하나입니다.
schedule에는 kind, delay_seconds, run_at, time_of_day를 모두 넣고,
steps에는 실제 호출할 Skill과 args만 순서대로 넣으십시오.
"""
    )

    raw = complete(
        [{"role": "system", "content": system}, *_safe_history(messages)],
        max_tokens=max(192, min(int(max_tokens), MAX_PLANNER_OUTPUT_TOKENS)),
        temperature=0.0,
        reasoning_budget_tokens=reasoning_budget_tokens,
        response_format=_plan_schema(candidate_ids),
        timeout_seconds=max(10, int(timeout_seconds)),
    ).strip()

    fence = chr(96) * 3
    if raw.startswith(fence):
        raw = raw.strip(chr(96)).strip()
        if raw.lower().startswith("json"):
            raw = raw[4:].strip()
    left = raw.find("{")
    right = raw.rfind("}")
    if left < 0 or right < left:
        raise RuntimeError("Skill Planner가 JSON 계획을 반환하지 않았습니다.")

    try:
        data = json.loads(raw[left:right + 1])
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "Skill Planner가 유효한 JSON을 반환하지 않았습니다."
        ) from exc
    return _compact_plan(data)


def plan_skill_request(
    messages: list[dict],
    *,
    reasoning_budget_tokens: int = -1,
    max_tokens: int = 900,
    timeout_seconds: int = 540,
    force_reasoning: bool = False,
) -> dict:
    """Let the reasoning model choose Skills from the catalog.

    Normal/internal callers may use lexical retrieval to narrow manuals.
    Explicit /skill mode skips retrieval entirely and gives Max Reasoning the
    full Skill Catalog so the model itself decides intent and Skill composition.
    """
    if force_reasoning:
        # Explicit /skill: do not pre-classify intent or shortlist Skills.
        # The Max reasoning model receives the entire catalog and decides.
        candidates = []
    else:
        retrieval = retrieve_skill_candidates(messages)
        candidates = list(retrieval["candidates"])
        if not candidates:
            return _no_tool_plan()

    return _run_planner(
        messages,
        candidate_ids=candidates,
        reasoning_budget_tokens=reasoning_budget_tokens,
        max_tokens=max_tokens,
        timeout_seconds=timeout_seconds,
    )
