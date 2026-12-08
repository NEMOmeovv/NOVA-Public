"""NOVA Skill bridge to the independent ECHO Chromium workspace."""
from __future__ import annotations

import json
from urllib import error, parse, request

ECHO_BASE = "http://127.0.0.1:8771"


def _json_request(
    path: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    timeout: float = 12.0,
) -> dict:
    body = (
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if payload is not None
        else None
    )
    req = request.Request(
        ECHO_BASE + path,
        data=body,
        method=method,
        headers={
            "Accept": "application/json",
            **({"Content-Type": "application/json"} if body is not None else {}),
        },
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(
            f"ECHO browser request failed ({exc.code}): {detail}"
        ) from exc
    except (error.URLError, OSError) as exc:
        raise RuntimeError("ECHO Web Workspace에 연결할 수 없습니다.") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("ECHO browser가 JSON 응답을 반환하지 않았습니다.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("ECHO browser 응답 형식이 올바르지 않습니다.")
    return data


def browser_status() -> dict:
    return _json_request("/api/browser/status", timeout=5.0)


def browser_open(url: str) -> dict:
    value = str(url or "").strip()
    parsed = parse.urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("http 또는 https URL만 열 수 있습니다.")
    return _json_request(
        "/api/browser/open",
        method="POST",
        payload={"url": value},
        timeout=15.0,
    )


def browser_read(
    target_id: str | None = None,
    *,
    max_chars: int = 20000,
) -> dict:
    limit = max(1000, min(int(max_chars), 50000))
    params = {"max_chars": str(limit)}
    if target_id:
        params["target_id"] = str(target_id)
    query = parse.urlencode(params)
    return _json_request(
        "/api/browser/text?" + query,
        timeout=15.0,
    )
