"""Small structured planner for durable tasks."""
from __future__ import annotations

import json

from ..llm import complete
from ..reasoning_config import current_reasoning_profile


PLAN_SCHEMA = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "minLength": 2, "maxLength": 120},
            "steps": {
                "type": "array",
                "minItems": 2,
                "maxItems": 8,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "minLength": 2, "maxLength": 160},
                        "instruction": {"type": "string", "minLength": 2, "maxLength": 1200},
                        "kind": {
                            "type": "string",
                            "enum": ["reason", "tool", "checkpoint"],
                        },
                    },
                    "required": ["title", "instruction", "kind"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["title", "steps"],
        "additionalProperties": False,
    },
}


def _fallback_plan(objective: str, title: str | None = None) -> dict:
    compact = str(objective or "").strip()
    return {
        "title": (title or compact[:80] or "NOVA Task"),
        "steps": [
            {
                "title": "요청 분석",
                "instruction": compact,
                "kind": "reason",
            },
            {
                "title": "필요 정보 확인",
                "instruction": (
                    "현재 목표를 달성하는 데 필요한 외부 정보가 있으면 "
                    "읽기 전용 도구를 선택해 확인하십시오."
                ),
                "kind": "tool",
            },
            {
                "title": "결과 정리",
                "instruction": "확인된 정보와 작업 결과를 최종 형태로 정리하십시오.",
                "kind": "reason",
            },
        ],
    }


def plan_task(objective: str, title: str | None = None) -> dict:
    objective = str(objective or "").strip()
    if not objective:
        raise ValueError("objective is required")

    prompt = (
        "Create a short execution plan for a personal AI assistant. "
        "Use 2-8 steps. Use 'tool' only when external read-only information or "
        "system state is needed. Use 'reason' for analysis or synthesis. "
        "Use 'checkpoint' only when an explicit checkpoint is useful. "
        "Do not include shell commands or hidden reasoning.\n\n"
        f"Objective: {objective}"
    )
    reasoning = current_reasoning_profile()
    try:
        raw = complete(
            [
                {
                    "role": "system",
                    "content": (
                        "You are NOVA's durable-task planner. Produce only the requested "
                        "structured plan."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=max(1100, int(reasoning["answer_tokens"])),
            temperature=0.1,
            reasoning_budget_tokens=int(reasoning["budget"]),
            response_format=PLAN_SCHEMA,
            timeout_seconds=int(reasoning["timeout_seconds"]),
        )
        data = json.loads(raw)
        steps = data.get("steps") or []
        if len(steps) < 2:
            raise ValueError("planner returned too few steps")
        if title:
            data["title"] = str(title)[:120]
        return data
    except Exception:
        return _fallback_plan(objective, title=title)
