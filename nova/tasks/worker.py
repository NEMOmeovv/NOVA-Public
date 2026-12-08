"""Single-worker execution loop for NOVA durable tasks."""
from __future__ import annotations

import threading
import uuid

from . import artifacts, store
from .checkpoint import create_checkpoint_after_step
from .context import build_context_pack
from .executor import execute_tool_step
from ..llm import complete
from ..reasoning_config import current_reasoning_profile

_stop_event = threading.Event()
_thread: threading.Thread | None = None
_worker_id = f"nova-task-worker-{uuid.uuid4().hex[:8]}"
_POLL_SECONDS = 0.5
_LEASE_SECONDS = 30


def _execute_reason_step(task_id: str, step: dict) -> dict:
    context = build_context_pack(task_id, step)
    reasoning = current_reasoning_profile()
    reply = complete(
        [
            {
                "role": "system",
                "content": (
                    "You are executing one step of a durable NOVA task. "
                    "Use only the supplied task context. Do not invent tool results. "
                    "Return the concise result of this step, not hidden reasoning."
                ),
            },
            {"role": "user", "content": context["rendered"]},
        ],
        max_tokens=max(512, int(reasoning["answer_tokens"])),
        temperature=0.2,
        reasoning_budget_tokens=int(reasoning["budget"]),
        timeout_seconds=int(reasoning["timeout_seconds"]),
    ).strip()
    artifact_refs = []
    if len(reply) > 5000:
        artifact = artifacts.save_text_artifact(
            task_id,
            title=f"{step.get('seq','step')}-{step.get('title','reason')}",
            text=reply,
            step_id=step.get("id"),
            artifact_type="reasoning_result",
            summary=reply[:1000],
        )
        artifact_refs.append(artifact["id"])
    return {"output": reply, "artifact_refs": artifact_refs}


def _execute_step(task_id: str, step: dict) -> dict:
    kind = str(step.get("kind") or "noop")
    instruction = str(step.get("instruction") or "")

    if kind in {"noop", "checkpoint"}:
        return {"output": instruction, "artifact_refs": []}
    if kind == "reason":
        return _execute_reason_step(task_id, step)
    if kind == "tool":
        return execute_tool_step(task_id, step)

    raise RuntimeError(f"unsupported durable task step kind: {kind}")


def _run_claimed_task(task: dict) -> None:
    task_id = task["id"]
    while not _stop_event.is_set():
        current = store.get_task(task_id, include_steps=False)
        if current is None or current["status"] != "running":
            return
        if current["cancel_requested"]:
            store.request_cancel(task_id)
            return

        step = store.next_pending_step(task_id)
        if step is None:
            store.finish_task_if_done(task_id)
            return

        try:
            running = store.mark_step_running(task_id, step["id"])
            result = _execute_step(task_id, running)
            output = str(result.get("output") or "")
            artifact_refs = list(result.get("artifact_refs") or [])
            store.complete_step(task_id, running["id"], output)
            create_checkpoint_after_step(
                task_id,
                running,
                output,
                artifact_refs=artifact_refs,
            )
            if not store.renew_lease(task_id, _worker_id, _LEASE_SECONDS):
                return
        except Exception as exc:
            store.fail_step(task_id, step["id"], f"{type(exc).__name__}: {exc}")
            return

    store.release_to_queue(task_id, _worker_id)


def _worker_loop() -> None:
    while not _stop_event.wait(_POLL_SECONDS):
        task = store.claim_next_task(_worker_id, _LEASE_SECONDS)
        if task is None:
            continue
        _run_claimed_task(task)


def start_task_worker() -> dict:
    global _thread
    store.init_task_db()
    recovery = store.recover_expired_tasks()
    if _thread is not None and _thread.is_alive():
        return {"started": False, "worker_id": _worker_id, "recovery": recovery}

    _stop_event.clear()
    _thread = threading.Thread(
        target=_worker_loop,
        name="nova-durable-task-worker",
        daemon=True,
    )
    _thread.start()
    return {"started": True, "worker_id": _worker_id, "recovery": recovery}


def stop_task_worker() -> None:
    _stop_event.set()
    if _thread is not None:
        _thread.join(timeout=3)


def task_worker_status() -> dict:
    return {
        "worker_id": _worker_id,
        "running": bool(_thread is not None and _thread.is_alive()),
    }
