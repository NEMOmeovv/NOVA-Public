"""NOVA instance-specific configuration.

Product code reads local deployment values from .secrets/instance.json or
environment variables. The real instance file is intentionally excluded from
Git; config/instance.example.json documents the portable schema.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
INSTANCE_FILE = ROOT / ".secrets" / "instance.json"


@lru_cache(maxsize=1)
def instance_config() -> dict[str, Any]:
    try:
        data = json.loads(INSTANCE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _section(name: str) -> dict[str, Any]:
    value = instance_config().get(name)
    return value if isinstance(value, dict) else {}


def _text(env_name: str, section: str, key: str, default: str = "") -> str:
    env = os.getenv(env_name, "").strip()
    if env:
        return env
    value = _section(section).get(key, default)
    return str(value or default).strip()


def _int(env_name: str, section: str, key: str, default: int) -> int:
    env = os.getenv(env_name, "").strip()
    raw = env if env else _section(section).get(key, default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def public_host() -> str:
    return _text("NOVA_PUBLIC_HOST", "network", "public_host")


def bridge_bind_host() -> str:
    return _text("NOVA_BRIDGE_BIND_HOST", "network", "bridge_bind_host", "0.0.0.0")


def bridge_port() -> int:
    return _int("NOVA_BRIDGE_PORT", "network", "bridge_port", 8766)


def network_probe_host() -> str:
    return _text("NOVA_NETWORK_PROBE_HOST", "network", "probe_host", "1.1.1.1")


def windows_host() -> str:
    return _text("NOVA_WINDOWS_HOST", "windows", "host")


def windows_user() -> str:
    return _text("NOVA_WINDOWS_USER", "windows", "user")


def windows_mac() -> str:
    return _text("NOVA_WINDOWS_MAC", "windows", "mac")


def windows_broadcast() -> str:
    return _text("NOVA_WINDOWS_BROADCAST", "windows", "broadcast", "255.255.255.255")


def wol_port() -> int:
    return _int("NOVA_WOL_PORT", "windows", "wol_port", 9)


def apollo_port() -> int:
    return _int("NOVA_APOLLO_PORT", "windows", "apollo_port", 47990)


def lucid_vault_path() -> Path:
    raw = _text("LUCID_VAULT_PATH", "lucid", "vault", "~/LUCID")
    return Path(raw).expanduser()


def lucid_github_owner() -> str:
    return _text("LUCID_GITHUB_OWNER", "lucid", "github_owner")


def lucid_github_repo() -> str:
    return _text("LUCID_GITHUB_REPO", "lucid", "github_repo", "LUCID")


def lucid_github_branch() -> str:
    return _text("LUCID_GITHUB_BRANCH", "lucid", "github_branch", "main")


def llm_host() -> str:
    return _text("NOVA_LLM_HOST", "llm", "host", "127.0.0.1")


def llm_port() -> int:
    return _int("NOVA_LLM_PORT", "llm", "port", 8080)


def llm_server_binary() -> str:
    return _text("NOVA_LLM_SERVER_BINARY", "llm", "server_binary")
