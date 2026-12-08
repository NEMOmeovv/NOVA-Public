"""NOVA account ECHO sync: explicit owner-approved device pairing + open tabs.

All external connections traverse NOVA's existing HTTPS + client-mTLS Caddy gate.
Mobile clients receive scoped revocable tokens, never NOVA password/session cookies.
Only URLs and titles are synchronized, never cookies or browsing credentials.
"""
from __future__ import annotations

import hashlib
import os
import hmac
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .dependencies import require_user

router = APIRouter(prefix="/api/echo-account", tags=["echo-account"])
DB = Path(__file__).resolve().parents[2] / "data" / "echo_account_sync.db"
WEB_WORKSPACE = "http://127.0.0.1:8771"
PAIR_TTL = 600
SESSION_DAYS = 30
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,72}$")
CODE_RE = re.compile(r"^[A-Z2-9]{8}$")


def _utc() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(dt: datetime | None = None) -> str:
    return (dt or _utc()).isoformat(timespec="seconds")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _db() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not DB.exists():
        DB.touch(mode=0o600)
    DB.chmod(0o600)
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
       CREATE TABLE IF NOT EXISTS pairings(
         code TEXT PRIMARY KEY,
         secret_hash TEXT NOT NULL,
         expires_at TEXT NOT NULL,
         owner_id INTEGER,
         used INTEGER NOT NULL DEFAULT 0
       );
       CREATE TABLE IF NOT EXISTS device_sessions(
         token_hash TEXT PRIMARY KEY,
         owner_id INTEGER NOT NULL,
         created_at TEXT NOT NULL,
         expires_at TEXT NOT NULL
       );
       CREATE TABLE IF NOT EXISTS tabs(
         owner_id INTEGER NOT NULL,
         device_id TEXT NOT NULL,
         tab_id TEXT NOT NULL,
         url TEXT NOT NULL,
         title TEXT NOT NULL,
         updated_at TEXT NOT NULL,
         PRIMARY KEY(owner_id,device_id,tab_id)
       );
       CREATE INDEX IF NOT EXISTS idx_echo_tabs_owner ON tabs(owner_id);
    """)
    return conn


class PairStart(BaseModel):
    device_name: str = Field(min_length=1, max_length=80, default="ECHO Android")


class PairPoll(BaseModel):
    code: str = Field(min_length=8, max_length=8)
    secret: str = Field(min_length=32, max_length=128)


class PairApprove(BaseModel):
    code: str = Field(min_length=8, max_length=8)


class SyncTab(BaseModel):
    id: str = Field(min_length=1, max_length=72)
    url: str = Field(min_length=8, max_length=2048)
    title: str = Field(default="", max_length=180)

    @field_validator("url")
    @classmethod
    def check_url(cls, url: str):
        parsed = urlsplit(url)
        if (parsed.scheme not in {"https", "http"}
                or not parsed.hostname or parsed.username or parsed.password):
            raise ValueError("Only HTTP(S) tab URLs are supported")
        return url


class SyncSnapshot(BaseModel):
    tabs: list[SyncTab] = Field(max_length=40)


def _same_origin(request: Request) -> None:
    site = request.headers.get("sec-fetch-site", "")
    if site and site not in {"same-origin", "none"}:
        raise HTTPException(403, "Cross-site pairing approval rejected")
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        raise HTTPException(403, "Origin required for device pairing approval")
    parsed = urlsplit(origin)
    hostname = request.headers.get("host", "").split(":")[0]
    if parsed.hostname != hostname or parsed.scheme not in {"https", "http"} or parsed.username or parsed.password:
        raise HTTPException(403, "Wrong origin")


def _device_owner(authorization: str) -> int:
    if not authorization.startswith("Bearer ") or len(authorization) > 256:
        raise HTTPException(401, "ECHO NOVA login required")
    token = authorization[7:]
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise HTTPException(401, "Invalid ECHO session")
    with _db() as db:
        row = db.execute(
            "SELECT owner_id FROM device_sessions WHERE token_hash=? AND expires_at>?",
            (_hash(token), _timestamp()),
        ).fetchone()
    if row is None:
        raise HTTPException(401, "ECHO session expired or revoked")
    return int(row["owner_id"])


def _auth_owner(request: Request, authorization: str) -> int:
    # Owner cookie access only if the browser already holds an authenticated
    # NOVA session. Never allow bearer token to become a NOVA admin session.
    try:
        return int(require_user(request))
    except HTTPException:
        return _device_owner(authorization)


def _issue_token(db: sqlite3.Connection, owner_id: int):
    token = secrets.token_urlsafe(48)
    db.execute(
        "INSERT INTO device_sessions(token_hash,owner_id,created_at,expires_at)"
        " VALUES(?,?,?,?)",
        (_hash(token), owner_id, _timestamp(), _timestamp(_utc()+timedelta(days=SESSION_DAYS))),
    )
    return token


@router.post("/pair/start")
def pair_start(body: PairStart):
    secret = secrets.token_urlsafe(36)
    expiry = _timestamp(_utc()+timedelta(seconds=PAIR_TTL))
    with _db() as db:
        db.execute("DELETE FROM pairings WHERE expires_at<?", (_timestamp(),))
        for attempt in range(8):
            code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
            try:
                db.execute(
                    "INSERT INTO pairings(code,secret_hash,expires_at) VALUES(?,?,?)",
                    (code, _hash(secret), expiry),
                )
                break
            except sqlite3.IntegrityError:
                continue
        else:
            raise HTTPException(503, "Could not create pairing")
    return {"code": code, "secret": secret, "expires_in": PAIR_TTL,
            "approval_url": os.getenv("NOVA_PUBLIC_ORIGIN", "https://nova.example.com:5074").rstrip("/") + "/echo#connection"}


@router.post("/pair/approve")
def pair_approve(body: PairApprove, request: Request):
    owner_id = int(require_user(request))
    _same_origin(request)
    code = body.code.strip().upper()
    if not CODE_RE.fullmatch(code):
        raise HTTPException(400, "Invalid code")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT owner_id,expires_at,used FROM pairings WHERE code=?", (code,),
        ).fetchone()
        if not row or row["expires_at"] < _timestamp() or row["used"] or row["owner_id"] is not None:
            raise HTTPException(410, "Pairing code not found or expired")
        db.execute("UPDATE pairings SET owner_id=? WHERE code=?", (owner_id, code))
    return {"ok": True, "message": "ECHO device authorized"}


@router.post("/pair/poll")
def pair_poll(body: PairPoll):
    if not CODE_RE.fullmatch(body.code):
        raise HTTPException(401, "Invalid pairing")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM pairings WHERE code=?", (body.code,)).fetchone()
        if not row or not hmac.compare_digest(row["secret_hash"], _hash(body.secret)):
            raise HTTPException(401, "Invalid pairing")
        if row["used"] or row["expires_at"] < _timestamp():
            raise HTTPException(410, "Pairing expired")
        if row["owner_id"] is None:
            return {"status": "waiting"}
        token = _issue_token(db, int(row["owner_id"]))
        db.execute("UPDATE pairings SET used=1,secret_hash='' WHERE code=?", (body.code,))
    return {"status": "complete", "token": token, "owner_id": row["owner_id"]}


@router.get("/me")
def me(request: Request, authorization: str = Header(default="")):
    uid = _auth_owner(request, authorization)
    return {"account": "NOVA", "owner_id": uid}


@router.get("/tabs")
async def tabs(request: Request, authorization: str = Header(default="")):
    uid = _auth_owner(request, authorization)
    with _db() as db:
        stored = db.execute(
            "SELECT device_id,tab_id,url,title,updated_at FROM tabs"
            " WHERE owner_id=? ORDER BY updated_at DESC LIMIT 400", (uid,),
        ).fetchall()
    results = [dict(item) for item in stored]
    # Fresh, actual currently open tabs in NOVA's own Chromium workspace.
    try:
        async with httpx.AsyncClient(timeout=3.0, trust_env=False) as client:
            response = await client.get(WEB_WORKSPACE + "/api/browser/status")
            response.raise_for_status()
            data = response.json()
            if data.get("running"):
                for item in data.get("tabs", [])[:60]:
                    try:
                        url = SyncTab(id=str(item["id"]), url=str(item["url"]),
                                      title=str(item.get("title", "")))
                    except (ValueError, KeyError, TypeError):
                        continue
                    results.append({
                        "device_id": "nova-browser",
                        "tab_id": url.id, "url": url.url, "title": url.title,
                        "updated_at": _timestamp(),
                    })
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    return {"tabs": results, "nova_browser_live": any(
        item["device_id"] == "nova-browser" for item in results
    )}


@router.put("/devices/{device_id}/tabs")
def replace_tabs(device_id: str, body: SyncSnapshot, authorization: str = Header(default="")):
    uid = _device_owner(authorization)
    if not DEVICE_ID_RE.fullmatch(device_id) or device_id == "nova-browser":
        raise HTTPException(400, "Invalid device id")
    timestamp = _timestamp()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM tabs WHERE owner_id=? AND device_id=?", (uid, device_id))
        db.executemany(
            "INSERT INTO tabs(owner_id,device_id,tab_id,url,title,updated_at)"
            " VALUES(?,?,?,?,?,?)",
            ((uid,device_id,tab.id,tab.url,tab.title,timestamp) for tab in body.tabs),
        )
    return {"ok": True, "count": len(body.tabs)}


@router.delete("/session")
def logout(authorization: str = Header(default="")):
    uid = _device_owner(authorization)
    with _db() as db:
        db.execute("DELETE FROM device_sessions WHERE token_hash=? AND owner_id=?",
                   (_hash(authorization[7:]), uid))
    return {"ok": True}


@router.get("/health")
def health(request: Request):
    require_user(request)
    return {"ok": True, "service": "NOVA ECHO Account Sync", "method": "owner-approved-pairing"}
