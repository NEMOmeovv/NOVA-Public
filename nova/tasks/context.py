"""Bounded context pack assembly for durable tasks."""
from __future__ import annotations

import json

from . import store
from .artifacts import read_artifact_text

OBJECTIVE_LIMIT = 2000
CHECKPOINT_LIMIT = 4000
STEP_LIMIT = 1500
ARTIFACT_LIMIT = 6000
RECEIPT_LIMIT = 2000
TOTAL_LIMIT = 12000


def _clip(text: str, limit: int) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[: max(0, limit - 18)] + "\n[…truncated…]"


def _artifact_section(task_id: str) -> str:
    parts = []
    used = 0
    for artifact in store.list_artifacts(task_id, limit=8):
        if used >= ARTIFACT_LIMIT:
            break
        summary = str(artifact.get("summary") or "").strip()
        excerpt = ""
        if not summary:
            try:
                excerpt = read_artifact_text(artifact, max_chars=1200)
            except (OSError, ValueError):
                excerpt = ""
        text = (
            f"- [{artifact.get('id')}] {artifact.get('title')} "
            f"({artifact.get('type')}): {summary or excerpt}"
        ).strip()
        remaining = ARTIFACT_LIMIT - used
        clipped = _clip(text, remaining)
        parts.append(clipped)
        used += len(clipped)
    return "\n".join(parts)


def _receipt_section(task_id: str) -> str:
    parts = []
    used = 0
    for receipt in store.list_receipts(task_id, limit=8):
        if used >= RECEIPT_LIMIT:
            break
        text = (
            f"- {receipt.get('tool_name')} [{receipt.get('status')}]: "
            f"{receipt.get('result_summary') or receipt.get('error') or ''}"
        ).strip()
        remaining = RECEIPT_LIMIT - used
        clipped = _clip(text, remaining)
        parts.append(clipped)
        used += len(clipped)
    return "\n".join(parts)


def build_context_pack(task_id: str, step: dict | None = None) -> dict:
    task = store.get_task(task_id, include_steps=False)
    if task is None:
        raise ValueError("task not found")

    checkpoint = store.latest_checkpoint(task_id)
    checkpoint_summary = (
        str(checkpoint.get("summary") or "")
        if checkpoint
        else str(task.get("checkpoint_summary") or "")
    )
    unresolved = []
    decisions = {}
    if checkpoint:
        try:
            unresolved = json.loads(checkpoint.get("unresolved_json") or "[]")
        except json.JSONDecodeError:
            unresolved = []
        try:
            decisions = json.loads(checkpoint.get("decisions_json") or "{}")
        except json.JSONDecodeError:
            decisions = {}

    current_step = ""
    if step:
        current_step = (
            f"{step.get('seq')}. {step.get('title')}\n"
            f"{step.get('instruction')}"
        )

    sections = {
        "objective": _clip(task.get("objective") or "", OBJECTIVE_LIMIT),
        "checkpoint": _clip(checkpoint_summary, CHECKPOINT_LIMIT),
        "current_step": _clip(current_step, STEP_LIMIT),
        "artifacts": _artifact_section(task_id),
        "receipts": _receipt_section(task_id),
        "decisions": decisions,
        "unresolved": unresolved,
    }

    rendered = render_context_pack(sections)
    if len(rendered) > TOTAL_LIMIT:
        overflow = len(rendered) - TOTAL_LIMIT
        sections["artifacts"] = _clip(
            sections["artifacts"],
            max(800, len(sections["artifacts"]) - overflow),
        )
        rendered = render_context_pack(sections)
    if len(rendered) > TOTAL_LIMIT:
        sections["checkpoint"] = _clip(sections["checkpoint"], 2500)
        rendered = render_context_pack(sections)

    sections["rendered"] = rendered[:TOTAL_LIMIT]
    sections["chars"] = len(sections["rendered"])
    return sections


def render_context_pack(pack: dict) -> str:
    unresolved = pack.get("unresolved") or []
    decisions = pack.get("decisions") or {}
    return (
        "[Task Objective]\n"
        f"{pack.get('objective','')}\n\n"
        "[Latest Checkpoint]\n"
        f"{pack.get('checkpoint','')}\n\n"
        "[Current Step]\n"
        f"{pack.get('current_step','')}\n\n"
        "[Relevant Artifacts]\n"
        f"{pack.get('artifacts','')}\n\n"
        "[Recent Receipts]\n"
        f"{pack.get('receipts','')}\n\n"
        "[Decisions]\n"
        f"{json.dumps(decisions, ensure_ascii=False)}\n\n"
        "[Unresolved]\n"
        f"{json.dumps(unresolved, ensure_ascii=False)}"
    )
