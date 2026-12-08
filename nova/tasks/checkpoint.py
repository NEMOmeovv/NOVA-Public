"""Checkpoint generation and compaction for durable tasks."""
from __future__ import annotations

from . import store
from ..llm import complete
from ..reasoning_config import current_reasoning_profile

CHECKPOINT_SOFT_LIMIT = 3500
CHECKPOINT_HARD_LIMIT = 4000


def _fallback_compact(text: str) -> str:
    raw = str(text or "")
    if len(raw) <= CHECKPOINT_HARD_LIMIT:
        return raw
    head = raw[:1800]
    tail = raw[-1800:]
    return head + "\n[…checkpoint compacted…]\n" + tail


def compact_checkpoint_text(text: str) -> str:
    raw = str(text or "").strip()
    if len(raw) <= CHECKPOINT_SOFT_LIMIT:
        return raw
    reasoning = current_reasoning_profile()
    try:
        result = complete(
            [
                {
                    "role": "system",
                    "content": (
                        "Compress the following task checkpoint. Preserve confirmed facts, "
                        "decisions, failures, constraints, artifact references, and the next "
                        "required action. Remove repetition. Return plain text only."
                    ),
                },
                {"role": "user", "content": raw},
            ],
            max_tokens=max(700, int(reasoning["answer_tokens"])),
            temperature=0.1,
            reasoning_budget_tokens=int(reasoning["budget"]),
            timeout_seconds=int(reasoning["timeout_seconds"]),
        ).strip()
        if result:
            return _fallback_compact(result)
    except Exception:
        pass
    return _fallback_compact(raw)


def create_checkpoint_after_step(
    task_id: str,
    step: dict,
    output_summary: str,
    artifact_refs: list[str] | None = None,
) -> dict:
    previous = store.latest_checkpoint(task_id)
    previous_summary = str(previous.get("summary") or "") if previous else ""
    text = (
        (previous_summary + "\n") if previous_summary else ""
    ) + (
        f"Completed step {step.get('seq')}: {step.get('title')}.\n"
        f"Result: {str(output_summary)[:2200]}\n"
        f"Next: continue with the next pending step."
    )
    summary = compact_checkpoint_text(text)
    return store.create_checkpoint(
        task_id=task_id,
        step_seq=int(step.get("seq") or 0),
        summary=summary,
        artifact_refs=artifact_refs or [],
    )
