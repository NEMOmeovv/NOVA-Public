"""NOVA owner-managed assignment of the current Chromium workspace to a Google identity.

Do not expose the same live Chromium tabs to all connected Google accounts.
Owner explicitly chooses which *verified* Google identity gets this browser's tabs.
Changing assignment while it contains web tabs is denied to prevent leaks.
"""
from __future__ import annotations
import sqlite3
import os
import re
import shlex
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from .dependencies import require_user
from .echo_controller import _require_same_origin

router = APIRouter(prefix="/api/echo-google-browser", tags=["echo-google-browser"])
ROOT = Path(__file__).resolve().parents[3]
GOOGLE_DB = ROOT / "ECHO" / "sync_server" / "data" / "echo_google_sync.db"
BINDING_DB = Path(__file__).resolve().parents[2] / "data" / "echo_google_browser_binding.db"
WORKSPACE_STATUS = "http://127.0.0.1:8771/api/browser/status"
WORKSPACE_SWITCH = "http://127.0.0.1:8771/api/browser/profile/switch"
OAUTH_SECRETS_DIR = Path(__file__).resolve().parents[2] / ".secrets"
OAUTH_SECRETS = OAUTH_SECRETS_DIR / "echo-google-oauth.env"
CLIENT_ID = re.compile(r"^[0-9]+-[A-Za-z0-9_-]{8,}\.apps\.googleusercontent\.com$")
CLIENT_SECRET = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
OAUTH_BASE = os.getenv("NOVA_PUBLIC_ORIGIN", "https://nova.example.com:5074").rstrip("/") + "/api/echo-sync"
OAUTH_CALLBACK = OAUTH_BASE + "/v2/oauth/callback"


def _open_binding_db() -> sqlite3.Connection:
    BINDING_DB.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if not BINDING_DB.exists():
        BINDING_DB.touch(mode=0o600)
    BINDING_DB.chmod(0o600)
    db = sqlite3.connect(BINDING_DB,timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS active_binding (slot INTEGER PRIMARY KEY CHECK(slot=1), account_id INTEGER)")
    return db


def _selected_account() -> int | None:
    with _open_binding_db() as db:
        record = db.execute("SELECT account_id FROM active_binding WHERE slot=1").fetchone()
    return int(record[0]) if record else None


def _verified_accounts():
    if not GOOGLE_DB.is_file():
        return []
    with sqlite3.connect(f"file:{GOOGLE_DB}?mode=ro",uri=True) as db:
        rows=db.execute("SELECT id,email FROM google_accounts ORDER BY email").fetchall()
    return [{"id":row[0],"email":row[1]} for row in rows]


async def _live_browser_tabs():
    async with httpx.AsyncClient(timeout=3.5,trust_env=False) as client:
        resp=await client.get(WORKSPACE_STATUS)
        resp.raise_for_status()
        return resp.json()


@router.get("/oauth-config")
def oauth_config_status(request: Request):
    require_user(request)
    return {
        "configured": bool(os.getenv("ECHO_GOOGLE_CLIENT_ID") and
                           os.getenv("ECHO_GOOGLE_CLIENT_SECRET")),
        "redirect_uri": OAUTH_CALLBACK,
        "secret_stored": OAUTH_SECRETS.is_file(),
    }


class SaveGoogleOAuth(BaseModel):
    client_id: str
    client_secret: str


@router.post("/oauth-config")
def save_oauth_config(request: Request, body: SaveGoogleOAuth):
    require_user(request)
    _require_same_origin(request)
    if (not CLIENT_ID.fullmatch(body.client_id) or
            not CLIENT_SECRET.fullmatch(body.client_secret)):
        raise HTTPException(422,"Invalid Google OAuth web client credentials")
    # Server-owned, never committed to Git and never returned to the browser.
    OAUTH_SECRETS_DIR.mkdir(mode=0o700,parents=True,exist_ok=True)
    OAUTH_SECRETS_DIR.chmod(0o700)
    contents=(
        "ECHO_GOOGLE_CLIENT_ID="+shlex.quote(body.client_id)+"\n"+
        "ECHO_GOOGLE_CLIENT_SECRET="+shlex.quote(body.client_secret)+"\n"+
        "ECHO_PUBLIC_BASE_URL="+shlex.quote(OAUTH_BASE)+"\n"
    )
    handle,path=tempfile.mkstemp(prefix=".echo-google-",dir=OAUTH_SECRETS_DIR)
    try:
        os.chmod(path,0o600)
        with os.fdopen(handle,"w",encoding="utf-8") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(path,OAUTH_SECRETS)
        OAUTH_SECRETS.chmod(0o600)
    finally:
        if os.path.exists(path):
            os.unlink(path)
    # Google OIDC mounted in same NOVA process: activation is immediate.
    os.environ["ECHO_GOOGLE_CLIENT_ID"]=body.client_id
    os.environ["ECHO_GOOGLE_CLIENT_SECRET"]=body.client_secret
    os.environ["ECHO_PUBLIC_BASE_URL"]=OAUTH_BASE
    return {"ok":True,"configured":True,"redirect_uri":OAUTH_CALLBACK}


@router.get("/accounts")
async def accounts(request: Request):
    require_user(request)
    return {"accounts":_verified_accounts(),"active_account_id":_selected_account()}


@router.get("/tabs")
async def selected_account_tabs(request: Request):
    require_user(request)
    account_id=_selected_account()
    if account_id is None:
        return {"account_id":None,"tabs":[],"browser_linked":False}
    accounts=_verified_accounts()
    if not any(a["id"]==account_id for a in accounts):
        return {"account_id":None,"tabs":[],"browser_linked":False}
    with sqlite3.connect(f"file:{GOOGLE_DB}?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=db.execute(
            "SELECT device_id,tab_id,url,title,updated_at FROM tabs"
            " WHERE account_id=? ORDER BY updated_at DESC LIMIT 400",
            (account_id,),
        ).fetchall()
    tabs=[dict(row) for row in rows]
    tabs.extend(live_tabs_for_account(account_id))
    return {"account_id":account_id,"tabs":tabs,"browser_linked":True}


class SelectBinding(BaseModel):
    account_id: int


@router.post("/bind")
async def bind(request: Request, body: SelectBinding):
    require_user(request)
    _require_same_origin(request)
    if body.account_id not in [row["id"] for row in _verified_accounts()]:
        raise HTTPException(404,"Verified Google account not connected to ECHO")
    previous=_selected_account()
    if previous is not None and previous!=body.account_id:
        try:
            status=await _live_browser_tabs()
        except (httpx.HTTPError,ValueError) as exc:
            raise HTTPException(503,"Cannot verify browser state for safe account switch") from exc
        if any(
            str(t.get("url","")).startswith(("https://","http://"))
            for t in status.get("tabs",[])
        ):
            raise HTTPException(
                409,
                "Close the previous account's Chromium web tabs before switching Google accounts."
            )
    # Cookie stores must be isolated BEFORE the binding becomes visible.
    # The profile-specific directory is persistent and is never overwritten
    # by another verified Google account's Chromium process.
    try:
        async with httpx.AsyncClient(timeout=12.0, trust_env=False) as client:
            switched=await client.post(
                WORKSPACE_SWITCH,
                json={"profile_key":f"google_{body.account_id}"},
            )
            if switched.status_code!=200:
                detail=switched.text[:350]
                raise HTTPException(409,f"Chromium profile switch denied: {detail}")
    except httpx.HTTPError as exc:
        raise HTTPException(503,"Could not isolate NOVA Chromium account") from exc
    with _open_binding_db() as db:
        db.execute(
            "INSERT INTO active_binding(slot,account_id) VALUES(1,?)"
            " ON CONFLICT(slot) DO UPDATE SET account_id=excluded.account_id",
            (body.account_id,),
        )
    return {"ok":True,"active_account_id":body.account_id}


@router.delete("/binding")
def unbind(request: Request):
    require_user(request)
    _require_same_origin(request)
    with _open_binding_db() as db:
        db.execute("DELETE FROM active_binding")
    return {"ok":True}


def live_tabs_for_account(account_id: int):
    """Called only after the Google Bearer token has been verified by ECHO."""
    if account_id!=_selected_account():
        return []
    try:
        with httpx.Client(timeout=3.5,trust_env=False) as client:
            response=client.get(WORKSPACE_STATUS)
            response.raise_for_status()
            browser=response.json()
    except (httpx.HTTPError,ValueError,TypeError):
        return []
    if not browser.get("running"):
        return []
    selected=str(browser.get("profile",""))
    if not selected.endswith(f"/google-accounts/google_{account_id}"):
        return []
    tabs=[]
    for item in browser.get("tabs",[])[:200]:
        url=str(item.get("url",""))
        parsed=urlsplit(url)
        if parsed.scheme not in ("https","http") or not parsed.hostname or parsed.username or parsed.password:
            continue
        tab_id=str(item.get("id",""))[:72]
        if not tab_id:continue
        tabs.append({
            "device_id":"nova-browser",
            "tab_id":tab_id,
            "url":url[:2048],
            "title":str(item.get("title") or "NOVA 브라우저")[:180],
            "updated_at":"live",
        })
    return tabs
