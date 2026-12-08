"""NOVA-authenticated ingress for the independent ECHO Chromium workspace.

ECHO owns browser runtime and data on loopback :8771. NOVA supplies the
existing owner session and Caddy mTLS gate; no browser runtime is imported
into NOVA and NOVA does not read ECHO cookies.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .dependencies import current_user, require_user

router = APIRouter(tags=["echo"])
TEMPLATE = Path(__file__).resolve().parents[1] / "web" / "templates" / "echo.html"
ECHO_BASE = "http://127.0.0.1:8771"
ROUTE_PREFIX = "/echo/workspace"
ALLOWED_METHODS = {"GET", "HEAD", "POST"}


@router.get("/echo", response_class=HTMLResponse)
def echo_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(
        TEMPLATE.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/echo/workspace")
def echo_workspace_redirect(request: Request):
    require_user(request)
    return RedirectResponse(ROUTE_PREFIX + "/", status_code=307)


def _require_same_origin(request: Request):
    """Protect the owner-only browser control API from cross-origin POST."""
    site = request.headers.get("sec-fetch-site", "")
    if site and site not in {"same-origin", "none"}:
        raise HTTPException(403, "Cross-site browser control is blocked")
    origin = request.headers.get("origin")
    referer = request.headers.get("referer")
    if not origin and not referer:
        raise HTTPException(403, "Missing origin or referer")
    origin_url = urlsplit(origin or referer)
    expected_host = request.headers.get("host", "").split(":")[0].lower()
    if (
        origin_url.hostname != expected_host
        or origin_url.scheme not in {"http", "https"}
        or origin_url.username
        or origin_url.password
    ):
        raise HTTPException(403, "Cross-origin browser control is blocked")


@router.api_route(
    "/echo/workspace/{rest:path}",
    methods=["GET", "HEAD", "POST"],
)
async def echo_workspace_proxy(rest: str, request: Request):
    require_user(request)
    if request.method not in ALLOWED_METHODS:
        raise HTTPException(405, "Method not allowed")
    # Explicit allowlist: never turn this proxy into an arbitrary upstream fetch.
    if rest and not (
        rest.startswith("static/") or rest.startswith("api/browser/")
        or rest == "health"
    ):
        raise HTTPException(404, "Unknown ECHO resource")
    if ".." in rest.split("/") or "\\" in rest:
        raise HTTPException(404, "Invalid resource")
    if request.method == "POST":
        _require_same_origin(request)
    body = await request.body() if request.method == "POST" else b""
    if len(body) > 32768:
        raise HTTPException(413, "Browser control request too large")
    target = "/" + rest
    if request.url.query:
        target += "?" + request.url.query

    try:
        async with httpx.AsyncClient(
            base_url=ECHO_BASE, timeout=25, follow_redirects=False,
            trust_env=False,
        ) as client:
            upstream = await client.request(
                request.method, target, content=body,
                headers={
                    "Accept": request.headers.get("accept", "*/*"),
                    "Content-Type": request.headers.get(
                        "content-type", "application/json"
                    ),
                },
            )
    except (httpx.RequestError, httpx.TimeoutException) as exc:
        raise HTTPException(503, "ECHO Web Workspace is not running") from exc

    content = upstream.content
    content_type = upstream.headers.get("content-type", "application/octet-stream")
    # Standalone workspace uses root-absolute asset and API paths.
    # Rewrite ONLY its own static HTML/JS text, never image/JSON payloads.
    if (
        rest == "" or rest.startswith("static/")
    ) and ("text/html" in content_type or "javascript" in content_type):
        content = content.replace(b"/static/", b"/echo/workspace/static/")
        content = content.replace(b"/api/browser/", b"/echo/workspace/api/browser/")
    headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    # Content is from trusted localhost ECHO only; no cookies or auth headers
    # are forwarded to ECHO and no response Set-Cookie is propagated.
    return Response(
        content=content if request.method != "HEAD" else b"",
        status_code=upstream.status_code,
        media_type=content_type.split(";", 1)[0],
        headers=headers,
    )
