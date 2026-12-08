"""Safe execution gateway for durable task steps."""
from __future__ import annotations

import json
import time

from . import artifacts, store
from .context import build_context_pack
from ..agent import decide_tool
from ..reasoning_config import current_reasoning_profile
from ..skills.router import execute_agent_tool

READ_ONLY_TOOLS = {
    "web_research",
    "news_search",
    "news_brief",
    "news_read",
    "exchange_rate",
    "air_quality",
    "lucid_status",
    "lucid_search",
    "lucid_read",
    "system_status",
    "runtime_status",
    "pc_status",
    "network_status",
    "datetime",
    "atlas_status",
}
SIDE_EFFECT_TOOLS = {
    "lucid_create_note",
    "lucid_commit",
    "pc_wake",
    "pc_shutdown",
    "pc_shutdown_schedule",
    "pc_shutdown_cancel",
    "pc_restart",
    "pc_lock",
    "atlas_diagnose",
}


def tool_action_class(name: str) -> str:
    if name in READ_ONLY_TOOLS:
        return "read_only"
    if name in SIDE_EFFECT_TOOLS:
        return "side_effect"
    return "unknown"


def execute_tool_step(task_id: str, step: dict) -> dict:
    context = build_context_pack(task_id, step)
    messages = [
        {
            "role": "system",
            "content": (
                "Choose at most one NOVA tool needed to advance the current durable-task "
                "step. Prefer read-only tools. If no tool is necessary, return NONE."
            ),
        },
        {
            "role": "user",
            "content": context["rendered"],
        },
    ]
    reasoning = current_reasoning_profile()
    tool_call = decide_tool(
        messages,
        reasoning_budget_tokens=int(reasoning["budget"]),
        max_tokens=int(reasoning["router_tokens"]),
        timeout_seconds=int(reasoning["timeout_seconds"]),
    )
    if not tool_call:
        return {
            "output": "No external tool was required for this step.",
            "artifact_refs": [],
        }

    name = str(tool_call.get("name") or "")
    args = dict(tool_call.get("args") or {})
    action_class = tool_action_class(name)
    if action_class != "read_only":
        raise RuntimeError(
            f"durable task tool blocked by Phase 2 policy: {name} ({action_class})"
        )

    if name in {"web_research", "news_brief", "news_read"}:
        args["_reasoning_budget"] = int(reasoning["budget"])

    receipt = store.create_receipt(
        task_id,
        step_id=step.get("id"),
        tool_name=name,
        action_class=action_class,
        args=args,
        status="started",
    )
    started = time.monotonic()
    try:
        result = execute_agent_tool(name, args)
        reply = str(result.get("reply") or "")
        data = result.get("data")
        artifact_refs = []
        artifact_id = None

        serialized = json.dumps(data, ensure_ascii=False, default=str) if data is not None else ""
        if len(serialized) > 4500:
            artifact = artifacts.save_json_artifact(
                task_id,
                title=f"{step.get('seq','step')}-{name}-result",
                data=data,
                step_id=step.get("id"),
                artifact_type="tool_result",
                summary=reply[:1000],
            )
            artifact_id = artifact["id"]
            artifact_refs.append(artifact_id)

        duration_ms = int((time.monotonic() - started) * 1000)
        store.update_receipt(
            receipt["id"],
            status="completed",
            result_summary=reply[:3500],
            artifact_id=artifact_id,
            duration_ms=duration_ms,
        )
        return {
            "output": reply or f"{name} completed.",
            "artifact_refs": artifact_refs,
        }
    except Exception as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        store.update_receipt(
            receipt["id"],
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
            duration_ms=duration_ms,
        )
        raise
