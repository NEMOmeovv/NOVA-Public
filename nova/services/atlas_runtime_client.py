"""NOVA client for independently running ATLAS on the Raspberry Pi.

Only authenticated, read-only status requests are enabled. This is distinct
from the pre-existing Windows Bridge and does not relay Android actions.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib import error, request

_TOKEN_FILE = Path.home() / "ATLAS" / ".secrets" / "nova_gateway_token"
_BASE = "http://127.0.0.1:8787"


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def query(path: str) -> dict:
    if path not in ("/v1/status", "/v1/catalog"):
        raise ValueError("ATLAS read-only endpoint not allowed.")
    token = _TOKEN_FILE.read_text(encoding="ascii").strip()
    if len(token) < 32:
        raise ValueError("ATLAS shared token has not been provisioned.")
    req = request.Request(
        _BASE + path,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        method="GET",
    )
    opener = request.build_opener(_NoRedirect())
    with opener.open(req, timeout=1.5) as response:
        if response.status != 200:
            raise OSError("ATLAS service returned unexpected status.")
        return json.loads(response.read(32768).decode("utf-8"))


def status() -> dict:
    try:
        response = query("/v1/status")
    except (OSError, error.URLError, ValueError, UnicodeError, json.JSONDecodeError):
        return {
            "connected": False,
            "service": "atlas",
            "execution_enabled": False,
            "message": "ATLAS 독립 서비스를 사용할 수 없습니다.",
        }
    if response.get("service") != "atlas":
        return {
            "connected": False,
            "service": "atlas",
            "execution_enabled": False,
            "message": "ATLAS 서비스 식별이 일치하지 않습니다.",
        }
    return {"connected": True, **response}
