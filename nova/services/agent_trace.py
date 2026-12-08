"""Privacy-safe structured trace log for NOVA Agent routing and execution."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = ROOT / "logs"
TRACE_FILE = LOG_DIR / "agent_trace.log"

_LOGGER = logging.getLogger("nova.agent_trace.events")
_LOGGER.setLevel(logging.INFO)
_LOGGER.propagate = False


def _ensure_handler() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    target = str(TRACE_FILE.resolve())
    for handler in _LOGGER.handlers:
        if (
            isinstance(handler, RotatingFileHandler)
            and getattr(handler, "baseFilename", "") == target
        ):
            return

    handler = RotatingFileHandler(
        TRACE_FILE,
        maxBytes=2_000_000,
        backupCount=4,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    _LOGGER.addHandler(handler)


def _safe_value(value: Any, *, depth: int = 0) -> Any:
    if depth >= 3:
        return str(value)[:300]

    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:500]
    if isinstance(value, (list, tuple, set)):
        return [
            _safe_value(item, depth=depth + 1)
            for item in list(value)[:20]
        ]
    if isinstance(value, dict):
        safe = {}
        for key, item in list(value.items())[:30]:
            safe[str(key)[:80]] = _safe_value(item, depth=depth + 1)
        return safe
    return str(value)[:500]


def trace_event(event: str, trace_id: str | None = None, **fields: Any) -> None:
    """Write one JSON-line trace without prompts, hidden reasoning, or secrets."""
    try:
        _ensure_handler()
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "event": str(event)[:120],
            "trace_id": str(trace_id or "")[:160],
        }
        for key, value in fields.items():
            payload[str(key)[:80]] = _safe_value(value)
        _LOGGER.info(
            json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                default=str,
            )
        )
    except Exception:
        # Observability must never break an Agent request.
        return


def read_trace_events(trace_id: str, limit: int = 120) -> list[dict]:
    """Return recent structured events for one request/Workflow trace."""
    target = str(trace_id or "").strip()[:160]
    if not target or not TRACE_FILE.exists():
        return []

    try:
        bounded_limit = max(1, min(int(limit), 300))
    except (TypeError, ValueError):
        bounded_limit = 120

    events: list[dict] = []
    try:
        with TRACE_FILE.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if target not in line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(item.get("trace_id") or "") != target:
                    continue
                events.append(item)
    except OSError:
        return []

    return events[-bounded_limit:]
