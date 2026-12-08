"""SQLite persistence for NOVA durable tasks."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "nova_tasks.db"

TASK_STATUSES = {
    "queued", "planning", "running", "waiting_input", "waiting_approval",
    "paused", "completed", "failed", "cancelled",
}
STEP_STATUSES = {"pending", "running", "completed", "failed", "skipped"}
TERMINAL_TASK_STATUSES = {"completed", "failed", "cancelled"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_task_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                title TEXT NOT NULL,
                objective TEXT NOT NULL,
                status TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 0,
                current_step INTEGER NOT NULL DEFAULT 0,
                checkpoint_summary TEXT,
                lease_owner TEXT,
                lease_expires_at TEXT,
                cancel_requested INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT
            );

            CREATE TABLE IF NOT EXISTS task_steps (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                seq INTEGER NOT NULL,
                title TEXT NOT NULL,
                instruction TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'noop',
                status TEXT NOT NULL DEFAULT 'pending',
                input_refs_json TEXT NOT NULL DEFAULT '[]',
                output_summary TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                started_at TEXT,
                completed_at TEXT,
                UNIQUE(task_id, seq)
            );

            CREATE TABLE IF NOT EXISTS task_checkpoints (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                step_seq INTEGER NOT NULL,
                summary TEXT NOT NULL,
                decisions_json TEXT NOT NULL DEFAULT '{}',
                unresolved_json TEXT NOT NULL DEFAULT '[]',
                artifact_refs_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS task_artifacts (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                step_id TEXT REFERENCES task_steps(id) ON DELETE SET NULL,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                path TEXT NOT NULL,
                mime_type TEXT,
                size_bytes INTEGER,
                sha256 TEXT,
                summary TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS task_receipts (
                id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                step_id TEXT REFERENCES task_steps(id) ON DELETE SET NULL,
                tool_name TEXT NOT NULL,
                action_class TEXT NOT NULL,
                args_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                result_summary TEXT,
                artifact_id TEXT REFERENCES task_artifacts(id) ON DELETE SET NULL,
                error TEXT,
                duration_ms INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_status_priority
                ON tasks(status, priority DESC, created_at ASC);
            CREATE INDEX IF NOT EXISTS idx_steps_task_seq
                ON task_steps(task_id, seq);
            CREATE INDEX IF NOT EXISTS idx_receipts_task_step
                ON task_receipts(task_id, step_id);
            """
        )
        conn.commit()


def _task_dict(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row is not None else None


def create_task(
    title: str,
    objective: str,
    steps: list[dict],
    session_id: str | None = None,
    priority: int = 0,
) -> dict:
    title = str(title).strip()[:120]
    objective = str(objective).strip()[:12000]
    if not title or not objective:
        raise ValueError("title and objective are required")
    if not steps:
        raise ValueError("at least one step is required")

    task_id = uuid.uuid4().hex
    now = _iso()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO tasks(
                id, session_id, title, objective, status, priority,
                current_step, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'queued', ?, 0, ?, ?)
            """,
            (task_id, session_id, title, objective, int(priority), now, now),
        )
        for seq, item in enumerate(steps, start=1):
            step_title = str(item.get("title") or f"Step {seq}").strip()[:160]
            instruction = str(item.get("instruction") or "").strip()[:12000]
            kind = str(item.get("kind") or "noop").strip()[:40]
            refs = item.get("input_refs") or []
            if not instruction:
                raise ValueError(f"step {seq} instruction is required")
            conn.execute(
                """
                INSERT INTO task_steps(
                    id, task_id, seq, title, instruction, kind,
                    status, input_refs_json
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    uuid.uuid4().hex,
                    task_id,
                    seq,
                    step_title,
                    instruction,
                    kind,
                    json.dumps(refs, ensure_ascii=False),
                ),
            )
        conn.commit()
    return get_task(task_id)


def get_task(task_id: str, include_steps: bool = True) -> dict | None:
    with _connect() as conn:
        task = _task_dict(conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())
        if task is None:
            return None
        if include_steps:
            task["steps"] = [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM task_steps WHERE task_id=? ORDER BY seq",
                    (task_id,),
                ).fetchall()
            ]
        return task


def list_tasks(limit: int = 50, status: str | None = None) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    with _connect() as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE status=? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
    return [dict(row) for row in rows]


def set_task_status(task_id: str, status: str, error: str | None = None) -> dict:
    if status not in TASK_STATUSES:
        raise ValueError("invalid task status")
    now = _iso()
    terminal = status in TERMINAL_TASK_STATUSES
    release_lease = status != "running"
    with _connect() as conn:
        row = conn.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("task not found")
        conn.execute(
            """
            UPDATE tasks
            SET status=?, error=?, updated_at=?,
                completed_at=CASE WHEN ? THEN ? ELSE completed_at END,
                lease_owner=CASE WHEN ? THEN NULL ELSE lease_owner END,
                lease_expires_at=CASE WHEN ? THEN NULL ELSE lease_expires_at END
            WHERE id=?
            """,
            (status, error, now, terminal, now, release_lease, release_lease, task_id),
        )
        conn.commit()
    return get_task(task_id)


def request_cancel(task_id: str) -> dict:
    with _connect() as conn:
        row = conn.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("task not found")
        if row["status"] in TERMINAL_TASK_STATUSES:
            return get_task(task_id)
        now = _iso()
        conn.execute(
            """
            UPDATE tasks
            SET cancel_requested=1, status='cancelled', updated_at=?,
                completed_at=?, lease_owner=NULL, lease_expires_at=NULL
            WHERE id=?
            """,
            (now, now, task_id),
        )
        conn.execute(
            """
            UPDATE task_steps
            SET status='skipped', completed_at=?
            WHERE task_id=? AND status='pending'
            """,
            (now, task_id),
        )
        conn.commit()
    return get_task(task_id)


def pause_task(task_id: str) -> dict:
    task = get_task(task_id, include_steps=False)
    if task is None:
        raise ValueError("task not found")
    if task["status"] in TERMINAL_TASK_STATUSES:
        raise ValueError("terminal task cannot be paused")
    return set_task_status(task_id, "paused")


def resume_task(task_id: str) -> dict:
    task = get_task(task_id, include_steps=False)
    if task is None:
        raise ValueError("task not found")
    if task["status"] == "waiting_approval":
        raise ValueError("task requires explicit recovery approval")
    if task["status"] not in {"paused", "failed"}:
        raise ValueError("task is not resumable")
    with _connect() as conn:
        conn.execute(
            """
            UPDATE task_steps SET status='pending', started_at=NULL
            WHERE task_id=? AND status='failed'
            """,
            (task_id,),
        )
        conn.execute(
            """
            UPDATE tasks
            SET status='queued', cancel_requested=0, error=NULL,
                lease_owner=NULL, lease_expires_at=NULL, updated_at=?
            WHERE id=?
            """,
            (_iso(), task_id),
        )
        conn.commit()
    return get_task(task_id)


def claim_next_task(worker_id: str, lease_seconds: int = 30) -> dict | None:
    expiry = _iso(_now() + timedelta(seconds=max(5, int(lease_seconds))))
    now = _iso()
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT id FROM tasks
            WHERE status='queued' AND cancel_requested=0
            ORDER BY priority DESC, created_at ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.commit()
            return None
        task_id = row["id"]
        cur = conn.execute(
            """
            UPDATE tasks
            SET status='running', lease_owner=?, lease_expires_at=?,
                started_at=COALESCE(started_at, ?), updated_at=?
            WHERE id=? AND status='queued'
            """,
            (worker_id, expiry, now, now, task_id),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
    return get_task(task_id)


def renew_lease(task_id: str, worker_id: str, lease_seconds: int = 30) -> bool:
    expiry = _iso(_now() + timedelta(seconds=max(5, int(lease_seconds))))
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE tasks SET lease_expires_at=?, updated_at=?
            WHERE id=? AND status='running' AND lease_owner=?
            """,
            (expiry, _iso(), task_id, worker_id),
        )
        conn.commit()
        return cur.rowcount == 1


def next_pending_step(task_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM task_steps
            WHERE task_id=? AND status='pending'
            ORDER BY seq LIMIT 1
            """,
            (task_id,),
        ).fetchone()
    return _task_dict(row)


def mark_step_running(task_id: str, step_id: str) -> dict:
    now = _iso()
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE task_steps
            SET status='running', attempts=attempts+1, started_at=?
            WHERE id=? AND task_id=? AND status='pending'
            """,
            (now, step_id, task_id),
        )
        if cur.rowcount != 1:
            raise ValueError("step is not pending")
        seq = conn.execute("SELECT seq FROM task_steps WHERE id=?", (step_id,)).fetchone()["seq"]
        conn.execute(
            "UPDATE tasks SET current_step=?, updated_at=? WHERE id=?",
            (seq, now, task_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM task_steps WHERE id=?", (step_id,)).fetchone()
    return dict(row)


def complete_step(task_id: str, step_id: str, output_summary: str = "") -> dict:
    now = _iso()
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE task_steps
            SET status='completed', output_summary=?, completed_at=?
            WHERE id=? AND task_id=? AND status='running'
            """,
            (str(output_summary)[:12000], now, step_id, task_id),
        )
        if cur.rowcount != 1:
            raise ValueError("step is not running")
        conn.execute("UPDATE tasks SET updated_at=? WHERE id=?", (now, task_id))
        conn.commit()
        row = conn.execute("SELECT * FROM task_steps WHERE id=?", (step_id,)).fetchone()
    return dict(row)


def fail_step(task_id: str, step_id: str, error: str) -> None:
    now = _iso()
    with _connect() as conn:
        conn.execute(
            """
            UPDATE task_steps SET status='failed', output_summary=?, completed_at=?
            WHERE id=? AND task_id=?
            """,
            (str(error)[:4000], now, step_id, task_id),
        )
        conn.execute(
            """
            UPDATE tasks
            SET status='failed', error=?, retry_count=retry_count+1,
                lease_owner=NULL, lease_expires_at=NULL, updated_at=?
            WHERE id=?
            """,
            (str(error)[:4000], now, task_id),
        )
        conn.commit()


def finish_task_if_done(task_id: str) -> bool:
    with _connect() as conn:
        remaining = conn.execute(
            """
            SELECT COUNT(*) AS n FROM task_steps
            WHERE task_id=? AND status IN ('pending','running','failed')
            """,
            (task_id,),
        ).fetchone()["n"]
        if remaining:
            return False
        now = _iso()
        conn.execute(
            """
            UPDATE tasks
            SET status='completed', completed_at=?, updated_at=?,
                lease_owner=NULL, lease_expires_at=NULL
            WHERE id=? AND status='running'
            """,
            (now, now, task_id),
        )
        conn.commit()
    return True


def release_to_queue(task_id: str, worker_id: str) -> None:
    with _connect() as conn:
        conn.execute(
            """
            UPDATE tasks
            SET status='queued', lease_owner=NULL, lease_expires_at=NULL, updated_at=?
            WHERE id=? AND status='running' AND lease_owner=? AND cancel_requested=0
            """,
            (_iso(), task_id, worker_id),
        )
        conn.commit()


def recover_expired_tasks() -> dict:
    now = _iso()
    recovered = 0
    blocked = 0
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute(
            """
            SELECT id FROM tasks
            WHERE status='running' AND lease_expires_at IS NOT NULL
              AND lease_expires_at < ?
            """,
            (now,),
        ).fetchall()
        for row in rows:
            task_id = row["id"]
            risky = conn.execute(
                """
                SELECT 1 FROM task_receipts
                WHERE task_id=? AND action_class IN ('side_effect','uncertain_write')
                  AND status IN ('started','unknown')
                LIMIT 1
                """,
                (task_id,),
            ).fetchone()
            if risky:
                conn.execute(
                    """
                    UPDATE tasks
                    SET status='waiting_approval',
                        error='recovery blocked by uncertain side effect',
                        lease_owner=NULL, lease_expires_at=NULL, updated_at=?
                    WHERE id=?
                    """,
                    (now, task_id),
                )
                blocked += 1
                continue
            conn.execute(
                """
                UPDATE task_steps
                SET status='pending', started_at=NULL
                WHERE task_id=? AND status='running'
                """,
                (task_id,),
            )
            conn.execute(
                """
                UPDATE tasks
                SET status='queued', lease_owner=NULL, lease_expires_at=NULL,
                    error=NULL, updated_at=?
                WHERE id=?
                """,
                (now, task_id),
            )
            recovered += 1
        conn.commit()
    return {"recovered": recovered, "blocked": blocked}


def create_checkpoint(
    task_id: str,
    step_seq: int,
    summary: str,
    decisions: dict | None = None,
    unresolved: list | None = None,
    artifact_refs: list | None = None,
) -> dict:
    checkpoint_id = uuid.uuid4().hex
    now = _iso()
    with _connect() as conn:
        if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
            raise ValueError("task not found")
        conn.execute(
            """
            INSERT INTO task_checkpoints(
                id, task_id, step_seq, summary, decisions_json,
                unresolved_json, artifact_refs_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                checkpoint_id,
                task_id,
                int(step_seq),
                str(summary)[:12000],
                json.dumps(decisions or {}, ensure_ascii=False),
                json.dumps(unresolved or [], ensure_ascii=False),
                json.dumps(artifact_refs or [], ensure_ascii=False),
                now,
            ),
        )
        conn.execute(
            "UPDATE tasks SET checkpoint_summary=?, updated_at=? WHERE id=?",
            (str(summary)[:12000], now, task_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM task_checkpoints WHERE id=?", (checkpoint_id,)
        ).fetchone()
    return dict(row)


def latest_checkpoint(task_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT * FROM task_checkpoints
            WHERE task_id=?
            ORDER BY step_seq DESC, created_at DESC
            LIMIT 1
            """,
            (task_id,),
        ).fetchone()
    return _task_dict(row)


def list_checkpoints(task_id: str, limit: int = 20) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM task_checkpoints
            WHERE task_id=?
            ORDER BY step_seq DESC, created_at DESC
            LIMIT ?
            """,
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def create_artifact_record(
    task_id: str,
    *,
    artifact_type: str,
    title: str,
    path: str,
    step_id: str | None = None,
    mime_type: str | None = None,
    size_bytes: int | None = None,
    sha256: str | None = None,
    summary: str | None = None,
) -> dict:
    artifact_id = uuid.uuid4().hex
    now = _iso()
    with _connect() as conn:
        if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
            raise ValueError("task not found")
        conn.execute(
            """
            INSERT INTO task_artifacts(
                id, task_id, step_id, type, title, path, mime_type,
                size_bytes, sha256, summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                artifact_id,
                task_id,
                step_id,
                str(artifact_type)[:80],
                str(title)[:240],
                str(path)[:1000],
                mime_type,
                size_bytes,
                sha256,
                str(summary)[:4000] if summary else None,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM task_artifacts WHERE id=?",
            (artifact_id,),
        ).fetchone()
    return dict(row)


def list_artifacts(task_id: str, limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM task_artifacts
            WHERE task_id=?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def create_receipt(
    task_id: str,
    *,
    tool_name: str,
    action_class: str,
    status: str,
    step_id: str | None = None,
    args: dict | None = None,
    result_summary: str | None = None,
    artifact_id: str | None = None,
    error: str | None = None,
    duration_ms: int | None = None,
) -> dict:
    receipt_id = uuid.uuid4().hex
    now = _iso()
    with _connect() as conn:
        if conn.execute("SELECT 1 FROM tasks WHERE id=?", (task_id,)).fetchone() is None:
            raise ValueError("task not found")
        conn.execute(
            """
            INSERT INTO task_receipts(
                id, task_id, step_id, tool_name, action_class, args_json,
                status, result_summary, artifact_id, error, duration_ms, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt_id,
                task_id,
                step_id,
                str(tool_name)[:160],
                str(action_class)[:80],
                json.dumps(args or {}, ensure_ascii=False),
                str(status)[:40],
                str(result_summary)[:4000] if result_summary else None,
                artifact_id,
                str(error)[:4000] if error else None,
                duration_ms,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM task_receipts WHERE id=?",
            (receipt_id,),
        ).fetchone()
    return dict(row)


def update_receipt(
    receipt_id: str,
    *,
    status: str,
    result_summary: str | None = None,
    artifact_id: str | None = None,
    error: str | None = None,
    duration_ms: int | None = None,
) -> dict:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM task_receipts WHERE id=?",
            (receipt_id,),
        ).fetchone()
        if row is None:
            raise ValueError("receipt not found")
        conn.execute(
            """
            UPDATE task_receipts
            SET status=?, result_summary=?, artifact_id=?, error=?, duration_ms=?
            WHERE id=?
            """,
            (
                str(status)[:40],
                str(result_summary)[:4000] if result_summary else None,
                artifact_id,
                str(error)[:4000] if error else None,
                duration_ms,
                receipt_id,
            ),
        )
        conn.commit()
        updated = conn.execute(
            "SELECT * FROM task_receipts WHERE id=?",
            (receipt_id,),
        ).fetchone()
    return dict(updated)


def list_receipts(task_id: str, limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM task_receipts
            WHERE task_id=?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def completed_steps(task_id: str, limit: int = 20) -> list[dict]:
    limit = max(1, min(int(limit), 100))
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM task_steps
            WHERE task_id=? AND status='completed'
            ORDER BY seq DESC
            LIMIT ?
            """,
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]
