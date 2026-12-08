"""Private, disabled-by-default OpenMausBot connection prepared for ATLAS.

Only local OpenMausBot health can be probed in this version. No remote HTTP
targets, MCP tools or agent actions are executed by this connector.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.request

from ..api_key_config import SECRETS

_CONFIG = SECRETS / "atlas_mausbot.json"
_PORTS = (8799, 18799, 28799)
_DEFAULT = "http://127.0.0.1:8799"
_MAX_TOKEN_LENGTH = 512


class MausBotConfigError(ValueError):
    pass


def _endpoint(value: str) -> str:
    value = value.strip().rstrip("/")
    match = re.fullmatch(r"http://127\.0\.0\.1:(8799|18799|28799)", value)
    if not match:
        raise MausBotConfigError(
            "현재 버전은 Raspberry Pi의 OpenMausBot 로컬 포트만 연결할 수 있습니다."
        )
    return value


def _load() -> dict:
    try:
        state = json.loads(_CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"enabled": False, "endpoint": _DEFAULT, "token": ""}
    except (OSError, ValueError) as exc:
        raise MausBotConfigError("MausBot 연결 설정을 읽지 못했습니다.") from exc
    return {
        "enabled": bool(state.get("enabled", False)),
        "endpoint": _endpoint(str(state.get("endpoint", _DEFAULT))),
        "token": str(state.get("token", "")),
    }


def public_status() -> dict:
    state = _load()
    return {
        "configured": bool(state["token"]),
        "enabled": state["enabled"],
        "endpoint": state["endpoint"],
        "mcp_execution": "not_implemented",
        "installed": "not_checked",
    }


def configure(*, endpoint: str, enabled: bool, token: str | None = None) -> dict:
    address = _endpoint(endpoint)
    existing = _load()
    if token is not None:
        if len(token) > _MAX_TOKEN_LENGTH or any(ord(ch) < 32 for ch in token):
            raise MausBotConfigError("토큰 형식이 올바르지 않습니다.")
        existing["token"] = token.strip()
    existing["endpoint"] = address
    # Disabling or clearing credentials takes effect immediately.
    if enabled and not existing["token"]:
        raise MausBotConfigError("연결을 켜려면 OpenMausBot 페어링 토큰이 필요합니다.")
    existing["enabled"] = bool(enabled)
    SECRETS.mkdir(parents=True, exist_ok=True)
    os.chmod(SECRETS, 0o700)
    # Write atomically with owner-only file permissions; never return token.
    temp = _CONFIG.with_suffix(".tmp")
    fd = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(existing, file)
        os.replace(temp, _CONFIG)
    finally:
        if temp.exists():
            temp.unlink()
    os.chmod(_CONFIG, 0o600)
    return public_status()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def probe() -> dict:
    """Only GET /api/health on fixed loopback ports; never execute a tool."""
    state = _load()
    if not state["enabled"]:
        return {"ok": False, "state": "disabled", "message": "MausBot 연결이 꺼져 있습니다."}
    request = urllib.request.Request(
        state["endpoint"] + "/api/health",
        method="GET",
        headers={"Accept": "application/json"},
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=2.0) as response:
            if response.status != 200:
                return {"ok": False, "state": "unreachable", "message": "서버 응답이 정상이 아닙니다."}
            payload = json.loads(response.read(2048).decode("utf-8"))
        if isinstance(payload, dict) and payload.get("app") == "openmausbot":
            return {
                "ok": True,
                "state": "health_ok",
                "message": "OpenMausBot 서버 식별 완료. MCP 페어링·실행은 별도 검증이 필요합니다.",
            }
        return {"ok": False, "state": "unexpected_service", "message": "OpenMausBot 서버가 아닙니다."}
    except (OSError, urllib.error.HTTPError, json.JSONDecodeError, UnicodeError):
        return {"ok": False, "state": "unreachable", "message": "로컬 OpenMausBot 서버에 연결할 수 없습니다."}


def connection_blueprint() -> dict:
    """Redacted MCP interface blueprint. No executable transport is started."""
    state = _load()
    return {
        "transport": "stdio",
        "source": "https://github.com/milind-soni/OpenMausBot/blob/main/docs/mcp-server.md",
        "endpoint": state["endpoint"],
        "mcp_command_example": "pnpm --dir <OpenMausBot checkout> mcp",
        "requires_paired_session_for_mutations": True,
        "read_only_tools": ["get_system_health", "list_bots", "list_channels", "list_available_models"],
        "mutating_tools_enabled": False,
        "token_included": False,
    }
