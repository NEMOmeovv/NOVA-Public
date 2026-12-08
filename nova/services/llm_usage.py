"""LLM usage/quota telemetry for NOVA.

- Gemini: the API response exposes usage metadata, so NOVA records its own
  request/token consumption. Google does not expose this API-key project's
  exact remaining active quota through the generation response.
- Codex: Codex app-server exposes account/rateLimits/read for the authenticated
  ChatGPT plan. Only normalized quota values are returned; account identifiers
  are intentionally discarded.
"""
from __future__ import annotations

import json
import select
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data" / "llm_usage.db"
PACIFIC = ZoneInfo("America/Los_Angeles")
SEOUL = ZoneInfo("Asia/Seoul")

_CODEX_CACHE_TTL = 60.0
_codex_cache_lock = threading.Lock()
_codex_cache_at = 0.0
_codex_cache: dict | None = None


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_llm_usage_db() -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_usage_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                thought_tokens INTEGER NOT NULL DEFAULT 0,
                cached_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_llm_usage_provider_time
            ON llm_usage_events(provider, occurred_at)
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS llm_usage_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO llm_usage_meta(key, value)
            VALUES ('tracking_started_at', ?)
            """,
            (now,),
        )
        conn.commit()


def _meta_value(key: str) -> str | None:
    init_llm_usage_db()
    with _connect() as conn:
        row = conn.execute(
            "SELECT value FROM llm_usage_meta WHERE key=?",
            (key,),
        ).fetchone()
    return str(row["value"]) if row else None


def _safe_int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def record_gemini_usage(model: str, usage_metadata) -> None:
    """Persist token metadata from one successful Gemini response."""
    if usage_metadata is None:
        return

    prompt_tokens = _safe_int(getattr(usage_metadata, "prompt_token_count", 0))
    output_tokens = _safe_int(getattr(usage_metadata, "candidates_token_count", 0))
    thought_tokens = _safe_int(getattr(usage_metadata, "thoughts_token_count", 0))
    cached_tokens = _safe_int(getattr(usage_metadata, "cached_content_token_count", 0))
    total_tokens = _safe_int(getattr(usage_metadata, "total_token_count", 0))
    if not total_tokens:
        total_tokens = prompt_tokens + output_tokens + thought_tokens

    init_llm_usage_db()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO llm_usage_events (
                provider, model, occurred_at,
                prompt_tokens, output_tokens, thought_tokens,
                cached_tokens, total_tokens
            )
            VALUES ('gemini', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(model or "unknown")[:120],
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                prompt_tokens,
                output_tokens,
                thought_tokens,
                cached_tokens,
                total_tokens,
            ),
        )
        conn.commit()


def _gemini_quota_day_bounds() -> tuple[datetime, datetime]:
    """Gemini RPD resets at midnight Pacific time."""
    now_pt = datetime.now(PACIFIC)
    start_pt = now_pt.replace(hour=0, minute=0, second=0, microsecond=0)
    end_pt = start_pt + timedelta(days=1)
    return start_pt.astimezone(timezone.utc), end_pt.astimezone(timezone.utc)


def gemini_usage_status() -> dict:
    init_llm_usage_db()
    start_utc, reset_utc = _gemini_quota_day_bounds()
    start_iso = start_utc.isoformat(timespec="seconds")
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT
                model,
                COUNT(*) AS requests,
                COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                COALESCE(SUM(output_tokens), 0) AS output_tokens,
                COALESCE(SUM(thought_tokens), 0) AS thought_tokens,
                COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
                COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM llm_usage_events
            WHERE provider='gemini' AND occurred_at>=?
            GROUP BY model
            ORDER BY requests DESC, model ASC
            """,
            (start_iso,),
        ).fetchall()

    models = []
    totals = {
        "requests": 0,
        "prompt_tokens": 0,
        "output_tokens": 0,
        "thought_tokens": 0,
        "cached_tokens": 0,
        "total_tokens": 0,
    }
    for row in rows:
        item = {
            "model": str(row["model"]),
            "requests": int(row["requests"]),
            "prompt_tokens": int(row["prompt_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "thought_tokens": int(row["thought_tokens"]),
            "cached_tokens": int(row["cached_tokens"]),
            "total_tokens": int(row["total_tokens"]),
        }
        models.append(item)
        for key in totals:
            totals[key] += int(item[key])

    return {
        "available": True,
        "remaining_available": False,
        "remaining_reason": (
            "Gemini API 응답은 현재 프로젝트의 정확한 남은 RPM/TPM/RPD를 "
            "직접 반환하지 않습니다. 활성 한도는 Google AI Studio에서 확인해야 합니다."
        ),
        "scope": "nova_tracked",
        "quota_day_timezone": "America/Los_Angeles",
        "quota_day_started_at": start_utc.isoformat(timespec="seconds"),
        "resets_at": reset_utc.isoformat(timespec="seconds"),
        "tracking_started_at": _meta_value("tracking_started_at"),
        "totals": totals,
        "models": models,
    }


def _codex_binary() -> str | None:
    binary = shutil.which("codex")
    if binary:
        return binary
    fallback = Path.home() / ".npm-global" / "bin" / "codex"
    return str(fallback) if fallback.is_file() else None


def _read_json_response(process, request_id: int, timeout: float) -> dict | None:
    assert process.stdout is not None
    assert process.stderr is not None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ready, _, _ = select.select(
            [process.stdout, process.stderr],
            [],
            [],
            min(0.5, max(0.0, deadline - time.monotonic())),
        )
        for stream in ready:
            line = stream.readline()
            if not line or stream is process.stderr:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get("id") == request_id:
                return data
    return None


def _codex_rpc_rate_limits() -> dict:
    binary = _codex_binary()
    if not binary:
        return {
            "available": False,
            "remaining_available": False,
            "error": "Codex CLI가 설치되지 않았습니다.",
        }

    process = None
    try:
        process = subprocess.Popen(
            [binary, "app-server", "--listen", "stdio://"],
            cwd="/tmp",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        assert process.stdin is not None

        initialize = {
            "id": 1,
            "method": "initialize",
            "params": {
                "clientInfo": {
                    "name": "nova-usage",
                    "version": "1.0",
                }
            },
        }
        process.stdin.write(json.dumps(initialize, separators=(",", ":")) + "\n")
        process.stdin.flush()
        init_response = _read_json_response(process, 1, 6.0)
        if not init_response or "result" not in init_response:
            raise RuntimeError("Codex app-server 초기화에 실패했습니다.")

        request = {
            "id": 2,
            "method": "account/rateLimits/read",
            "params": {
                "excludeResetCreditDetails": True,
                "supportsLunaReserve": False,
            },
        }
        process.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
        process.stdin.flush()
        response = _read_json_response(process, 2, 12.0)
        if not response:
            raise RuntimeError("Codex 사용량 응답 시간이 초과되었습니다.")
        if "result" not in response:
            error = response.get("error")
            raise RuntimeError(f"Codex 사용량 조회 실패: {error}")

        result = response["result"]
        if not isinstance(result, dict):
            raise RuntimeError("Codex 사용량 응답 형식이 올바르지 않습니다.")

        by_id = result.get("rateLimitsByLimitId")
        snapshot = None
        if isinstance(by_id, dict):
            snapshot = by_id.get("codex")
            if snapshot is None and by_id:
                snapshot = next(iter(by_id.values()))
        if not isinstance(snapshot, dict):
            snapshot = result.get("rateLimits")
        if not isinstance(snapshot, dict):
            snapshot = {}

        def normalize_window(window):
            if not isinstance(window, dict):
                return None
            used = min(100, max(0, _safe_int(window.get("usedPercent"))))
            resets_at = window.get("resetsAt")
            return {
                "used_percent": used,
                "remaining_percent": max(0, 100 - used),
                "window_duration_minutes": (
                    _safe_int(window.get("windowDurationMins"))
                    if window.get("windowDurationMins") is not None
                    else None
                ),
                "resets_at": (
                    datetime.fromtimestamp(
                        int(resets_at),
                        tz=timezone.utc,
                    ).isoformat(timespec="seconds")
                    if resets_at
                    else None
                ),
            }

        credits = snapshot.get("credits")
        safe_credits = None
        if isinstance(credits, dict):
            safe_credits = {
                "has_credits": bool(credits.get("hasCredits")),
                "unlimited": bool(credits.get("unlimited")),
                "balance": credits.get("balance"),
            }

        return {
            "available": True,
            "remaining_available": True,
            "ordinary_usage_allowed": result.get("ordinaryUsageAllowed"),
            "plan_type": snapshot.get("planType"),
            "limit_id": snapshot.get("limitId"),
            "limit_name": snapshot.get("limitName"),
            "primary": normalize_window(snapshot.get("primary")),
            "secondary": normalize_window(snapshot.get("secondary")),
            "rate_limit_reached_type": snapshot.get("rateLimitReachedType"),
            "credits": safe_credits,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    except Exception as exc:
        return {
            "available": False,
            "remaining_available": False,
            "error": str(exc),
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    finally:
        if process is not None:
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass


def codex_usage_status(*, force: bool = False) -> dict:
    global _codex_cache_at, _codex_cache
    now = time.monotonic()
    with _codex_cache_lock:
        if (
            not force
            and _codex_cache is not None
            and now - _codex_cache_at < _CODEX_CACHE_TTL
        ):
            return dict(_codex_cache)

        result = _codex_rpc_rate_limits()
        _codex_cache = dict(result)
        _codex_cache_at = time.monotonic()
        return result


def llm_usage_status(*, force_codex: bool = False) -> dict:
    return {
        "gemini": gemini_usage_status(),
        "codex": codex_usage_status(force=force_codex),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
