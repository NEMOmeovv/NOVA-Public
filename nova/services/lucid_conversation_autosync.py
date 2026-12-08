"""Automatic commit trigger for NOVA conversation logs stored in LUCID.

Conversation turns are written immediately by lucid_conversation_archive.
This service only decides when the already-existing LUCID Git synchronization
path should commit that finished conversation file.

Pending work is stored in SQLite so web and Discord processes can share state
and a NOVA server restart does not lose an unfinished auto-commit.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

from .lucid_coordination import lucid_vault_lock

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "lucid_conversation_autosync.db"

IDLE_SECONDS = max(
    60,
    int(os.getenv("NOVA_LUCID_CONVERSATION_COMMIT_IDLE_SECONDS", "600")),
)
POLL_SECONDS = max(
    1,
    int(os.getenv("NOVA_LUCID_CONVERSATION_COMMIT_POLL_SECONDS", "15")),
)
MAX_RETRY_SECONDS = 3600
PULL_INTERVAL_SECONDS = max(
    60,
    int(os.getenv("NOVA_LUCID_PERIODIC_PULL_SECONDS", "600")),
)
PULL_RETRY_SECONDS = max(
    30,
    int(os.getenv("NOVA_LUCID_PERIODIC_PULL_RETRY_SECONDS", "60")),
)

LOGGER = logging.getLogger(__name__)

_stop_event = threading.Event()
_thread: threading.Thread | None = None
_init_lock = threading.Lock()
_initialized = False
_next_pull_at: float | None = None
_last_pull_at: float | None = None
_last_pull_ok: bool | None = None
_last_pull_error: str | None = None


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    return connection


def init_conversation_autosync_db() -> None:
    global _initialized
    if _initialized and DB_PATH.is_file():
        return

    with _init_lock:
        if _initialized and DB_PATH.is_file():
            return
        with _connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_conversation_commits (
                    session_id TEXT PRIMARY KEY,
                    path TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    last_activity REAL NOT NULL,
                    due_at REAL NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pending_conversation_due
                ON pending_conversation_commits(due_at)
                """
            )
            conn.commit()
        _initialized = True


def mark_conversation_dirty(
    *,
    session_id: str,
    path: str,
    title: str = "",
    now: float | None = None,
) -> dict:
    session = str(session_id or "").strip()
    relative = str(path or "").replace("\\", "/").lstrip("/").strip()
    if not session:
        raise ValueError("session_id required")
    if not relative:
        raise ValueError("LUCID conversation path required")

    init_conversation_autosync_db()
    activity = float(time.time() if now is None else now)
    due = activity + IDLE_SECONDS
    safe_title = " ".join(str(title or "").split())[:100]

    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO pending_conversation_commits(
                session_id, path, title, last_activity, due_at, attempts, last_error
            ) VALUES (?, ?, ?, ?, ?, 0, NULL)
            ON CONFLICT(session_id) DO UPDATE SET
                path=excluded.path,
                title=CASE
                    WHEN pending_conversation_commits.title='' THEN excluded.title
                    ELSE pending_conversation_commits.title
                END,
                last_activity=excluded.last_activity,
                due_at=excluded.due_at,
                attempts=0,
                last_error=NULL
            """,
            (session, relative, safe_title, activity, due),
        )
        conn.commit()

    return {
        "ok": True,
        "session_id": session,
        "path": relative,
        "due_at": due,
        "idle_seconds": IDLE_SECONDS,
    }


def finalize_conversation(
    session_id: str,
    *,
    now: float | None = None,
) -> dict:
    session = str(session_id or "").strip()
    if not session:
        raise ValueError("session_id required")

    init_conversation_autosync_db()
    due = float(time.time() if now is None else now)
    with _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE pending_conversation_commits
            SET due_at=?
            WHERE session_id=?
            """,
            (due, session),
        )
        conn.commit()

    return {
        "ok": True,
        "session_id": session,
        "pending": cursor.rowcount > 0,
        "due_at": due if cursor.rowcount > 0 else None,
    }


def _due_rows(now: float, limit: int = 8) -> list[dict]:
    init_conversation_autosync_db()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT session_id, path, title, last_activity, due_at, attempts, last_error
            FROM pending_conversation_commits
            WHERE due_at <= ?
            ORDER BY due_at ASC
            LIMIT ?
            """,
            (now, max(1, min(int(limit), 50))),
        ).fetchall()
    return [dict(row) for row in rows]


def _pending_rows(limit: int = 100) -> list[dict]:
    init_conversation_autosync_db()
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT session_id, path, title, last_activity, due_at, attempts, last_error
            FROM pending_conversation_commits
            ORDER BY last_activity ASC
            LIMIT ?
            """,
            (max(1, min(int(limit), 500)),),
        ).fetchall()
    return [dict(row) for row in rows]


def _commit_message(row: dict) -> str:
    title = str(row.get("title") or "").strip()
    if title:
        return f"NOVA 대화 자동 저장: {title[:72]}"
    return "NOVA 대화 자동 저장"


def _delete_if_unchanged(session_id: str, last_activity: float) -> bool:
    with _connect() as conn:
        cursor = conn.execute(
            """
            DELETE FROM pending_conversation_commits
            WHERE session_id=? AND last_activity=?
            """,
            (session_id, last_activity),
        )
        conn.commit()
    return cursor.rowcount > 0


def _schedule_retry(row: dict, error: str, now: float) -> None:
    attempts = int(row.get("attempts") or 0) + 1
    retry_seconds = min(60 * (2 ** min(attempts - 1, 6)), MAX_RETRY_SECONDS)
    with _connect() as conn:
        conn.execute(
            """
            UPDATE pending_conversation_commits
            SET attempts=?, last_error=?, due_at=?
            WHERE session_id=? AND last_activity=?
            """,
            (
                attempts,
                str(error)[:2000],
                now + retry_seconds,
                row["session_id"],
                row["last_activity"],
            ),
        )
        conn.commit()


def _process_rows(rows: list[dict], *, current: float) -> list[dict]:
    results = []

    # Lazy import keeps the archive/auto-sync modules independent at import time.
    from .lucid_sync_service import commit_lucid_paths

    for row in rows:
        try:
            result = commit_lucid_paths(
                [row["path"]],
                message=_commit_message(row),
            )
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            _schedule_retry(row, error, current)
            LOGGER.warning(
                "LUCID conversation auto-commit failed session=%s path=%s: %s",
                row["session_id"],
                row["path"],
                error,
            )
            results.append(
                {
                    "ok": False,
                    "session_id": row["session_id"],
                    "path": row["path"],
                    "error": error,
                }
            )
            continue

        removed = _delete_if_unchanged(
            row["session_id"],
            float(row["last_activity"]),
        )
        results.append(
            {
                "ok": True,
                "session_id": row["session_id"],
                "path": row["path"],
                "removed": removed,
                "commit": result.get("commit"),
                "changed": result.get("changed", 0),
            }
        )

    return results


def process_due_conversation_commits(
    *,
    now: float | None = None,
    limit: int = 8,
) -> list[dict]:
    current = float(time.time() if now is None else now)
    return _process_rows(
        _due_rows(current, limit=limit),
        current=current,
    )


def flush_all_pending_conversation_commits(
    *,
    now: float | None = None,
    limit: int = 100,
) -> list[dict]:
    """Commit all pending conversation logs before a background Safe Pull."""
    current = float(time.time() if now is None else now)
    return _process_rows(
        _pending_rows(limit=limit),
        current=current,
    )


def _pending_count() -> int:
    init_conversation_autosync_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS count FROM pending_conversation_commits"
        ).fetchone()
    return int(row["count"] or 0)


def run_periodic_force_pull(*, now: float | None = None) -> dict:
    """Flush NOVA conversation writes, then safe-pull remote-only changes."""
    global _last_pull_at, _last_pull_ok, _last_pull_error, _next_pull_at

    current = float(time.time() if now is None else now)

    from .lucid_sync_service import (
        commit_lucid_paths,
        local_paths_different_from_remote,
        safe_pull_remote_changes,
    )

    try:
        with lucid_vault_lock():
            flushed = flush_all_pending_conversation_commits(
                now=current,
                limit=500,
            )
            failed = [item for item in flushed if not item.get("ok")]
            remaining = _pending_count()
            if failed or remaining:
                raise RuntimeError(
                    "대화 로그 선행 커밋이 끝나지 않아 Safe Pull을 보류했습니다."
                )

            orphan_logs = local_paths_different_from_remote("04 NOVA/Logs")
            orphan_sync = None
            if orphan_logs:
                orphan_sync = commit_lucid_paths(
                    orphan_logs,
                    message="NOVA: flush conversation logs before periodic Safe Pull",
                )

            result = safe_pull_remote_changes()
    except Exception as exc:
        _last_pull_at = current
        _last_pull_ok = False
        _last_pull_error = f"{type(exc).__name__}: {exc}"
        _next_pull_at = current + PULL_RETRY_SECONDS
        LOGGER.warning("Periodic LUCID Safe Pull failed: %s", _last_pull_error)
        return {
            "ok": False,
            "error": _last_pull_error,
            "flushed": [],
            "next_pull_at": _next_pull_at,
        }

    _last_pull_at = current
    _last_pull_ok = True
    _last_pull_error = None
    _next_pull_at = current + PULL_INTERVAL_SECONDS
    return {
        "ok": True,
        "flushed": flushed,
        "orphan_log_sync": orphan_sync,
        "pull": result,
        "next_pull_at": _next_pull_at,
    }


def autosync_status() -> dict:
    init_conversation_autosync_db()
    with _connect() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS pending,
                MIN(due_at) AS next_due_at,
                SUM(CASE WHEN last_error IS NOT NULL THEN 1 ELSE 0 END) AS errors
            FROM pending_conversation_commits
            """
        ).fetchone()

    return {
        "enabled": True,
        "scope": "nova-conversation-logs",
        "idle_seconds": IDLE_SECONDS,
        "poll_seconds": POLL_SECONDS,
        "pending": int(row["pending"] or 0),
        "errors": int(row["errors"] or 0),
        "next_due_at": row["next_due_at"],
        "worker_running": bool(_thread is not None and _thread.is_alive()),
        "periodic_pull": {
            "enabled": True,
            "mode": "safe_pull",
            "interval_seconds": PULL_INTERVAL_SECONDS,
            "retry_seconds": PULL_RETRY_SECONDS,
            "next_pull_at": _next_pull_at,
            "last_pull_at": _last_pull_at,
            "last_pull_ok": _last_pull_ok,
            "last_pull_error": _last_pull_error,
        },
    }


def _worker_loop() -> None:
    while not _stop_event.wait(POLL_SECONDS):
        try:
            process_due_conversation_commits()
        except Exception:
            LOGGER.exception("LUCID conversation auto-commit worker failed")

        current = time.time()
        if _next_pull_at is not None and current >= _next_pull_at:
            try:
                run_periodic_force_pull(now=current)
            except Exception:
                LOGGER.exception("Periodic LUCID Safe Pull worker failed")


def start_conversation_autosync_worker() -> dict:
    global _thread, _next_pull_at
    init_conversation_autosync_db()
    if _thread is not None and _thread.is_alive():
        return autosync_status()

    _stop_event.clear()
    if _next_pull_at is None:
        _next_pull_at = time.time() + min(5, POLL_SECONDS)
    _thread = threading.Thread(
        target=_worker_loop,
        name="nova-lucid-conversation-autosync",
        daemon=True,
    )
    _thread.start()
    return autosync_status()


def stop_conversation_autosync_worker() -> None:
    _stop_event.set()
    if _thread is not None:
        _thread.join(timeout=max(2, POLL_SECONDS + 1))
