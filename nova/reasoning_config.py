"""Global reasoning mode for interactive NOVA work.

The setting is persisted on disk so the web UI, Discord bot, and other
processes see the same mode without requiring a restart.

Scheduled jobs intentionally ignore this value and keep their dedicated
maximum-reasoning policy.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "data" / "reasoning.json"

REASONING_PROFILES = {
    "fast": {
        "budget": 0,
        "router_tokens": 160,
        "answer_tokens": 512,
        "timeout_seconds": 180,
    },
    "balanced": {
        "budget": 128,
        "router_tokens": 256,
        "answer_tokens": 640,
        "timeout_seconds": 180,
    },
    "deep": {
        "budget": 384,
        "router_tokens": 512,
        "answer_tokens": 1024,
        "timeout_seconds": 300,
    },
    "max": {
        "budget": -1,
        "router_tokens": 768,
        "answer_tokens": 1536,
        "timeout_seconds": 540,
    },
}

DEFAULT_REASONING_MODE = "balanced"


def normalize_reasoning_mode(mode: str | None) -> str:
    normalized = str(mode or "").strip().lower()
    if normalized not in REASONING_PROFILES:
        raise ValueError("invalid reasoning mode")
    return normalized


def get_reasoning_mode() -> str:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        mode = str(data.get("mode", "")).strip().lower()
        if mode in REASONING_PROFILES:
            return mode
    except (FileNotFoundError, OSError, json.JSONDecodeError, AttributeError):
        pass
    return DEFAULT_REASONING_MODE


def set_reasoning_mode(mode: str) -> str:
    normalized = normalize_reasoning_mode(mode)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_PATH.with_suffix(".tmp")
    temp.write_text(
        json.dumps({"mode": normalized}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(CONFIG_PATH)
    return normalized


def reasoning_profile(mode: str | None = None) -> tuple[str, dict]:
    selected = get_reasoning_mode() if mode is None else normalize_reasoning_mode(mode)
    return selected, dict(REASONING_PROFILES[selected])


def current_reasoning_profile() -> dict:
    return reasoning_profile()[1]


def current_reasoning_budget() -> int:
    return int(current_reasoning_profile()["budget"])
