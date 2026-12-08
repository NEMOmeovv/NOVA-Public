"""NOVA Planner: calendar, tasks, notes, budget and Google Calendar OAuth."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from .dependencies import current_user, require_user

router = APIRouter(tags=["planner"])
ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "planner"
DB = DATA / "planner.sqlite3"
KEYFILE = DATA / ".token_key"
VIEW = ROOT / "nova" / "web" / "templates" / "planner.html"
PUBLIC_ORIGIN = os.getenv("NOVA_PUBLIC_ORIGIN", "https://nova.example.com:5074").rstrip("/")
GOOGLE_CALLBACK = PUBLIC_ORIGIN + "/api/planner/google/callback"
GOOGLE_SCOPE = "https://www.googleapis.com/auth/calendar.events"
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_TIME = re.compile(r"^\d{2}:\d{2}$")
KINDS = {"event", "task", "note", "transaction"}
MAX_AMOUNT = 1_000_000_000_000


@contextmanager
def _conn():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    DATA.chmod(0o700)
    if not DB.exists():
        DB.touch(mode=0o600)
    DB.chmod(0o600)
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS entries (
        id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
        kind TEXT NOT NULL, title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '', event_date TEXT,
        start_time TEXT, end_time TEXT,
        completed INTEGER NOT NULL DEFAULT 0,
        amount INTEGER NOT NULL DEFAULT 0,
        category TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS ix_planner_user_kind_date ON entries(user_id,kind,event_date)")
    db.execute("""CREATE TABLE IF NOT EXISTS google_tokens (
        user_id INTEGER PRIMARY KEY, refresh_token TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS oauth_states (
        state_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at TEXT NOT NULL
    )""")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _fernet():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    DATA.chmod(0o700)
    if not KEYFILE.exists():
        # O_EXCL ensures never overwriting another process's key.
        try:
            fd = os.open(KEYFILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(Fernet.generate_key())
        except FileExistsError:
            pass
    KEYFILE.chmod(0o600)
    return Fernet(KEYFILE.read_bytes())


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _same_origin(request):
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site request rejected")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != PUBLIC_ORIGIN:
        raise HTTPException(403, "Origin rejected")


def _date(value):
    if value is None or value == "":
        return None
    if not ISO_DATE.fullmatch(value):
        raise HTTPException(422, "날짜 형식은 YYYY-MM-DD여야 합니다.")
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "유효하지 않은 날짜입니다.")
    return value


def _time(value):
    if value is None or value == "":
        return None
    if not ISO_TIME.fullmatch(value):
        raise HTTPException(422, "시간 형식은 HH:MM이어야 합니다.")
    try:
        datetime.strptime(value, "%H:%M")
    except ValueError:
        raise HTTPException(422, "유효하지 않은 시간입니다.")
    return value


class EntryPayload(BaseModel):
    kind: str
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=20000)
    event_date: str | None = None
    start_time: str | None = None
    end_time: str | None = None
    completed: bool = False
    amount: int = 0
    category: str = Field(default="", max_length=80)


def _validated(body):
    obj = body.model_dump()
    obj["title"] = obj["title"].strip()
    if not obj["title"]:
        raise HTTPException(422, "제목을 입력하십시오.")
    if obj["kind"] not in KINDS:
        raise HTTPException(422, "지원하지 않는 유형입니다.")
    obj["event_date"] = _date(obj["event_date"])
    obj["start_time"] = _time(obj["start_time"])
    obj["end_time"] = _time(obj["end_time"])
    if obj["kind"] in {"event", "task", "transaction"} and not obj["event_date"]:
        raise HTTPException(422, "날짜를 입력하십시오.")
    if obj["kind"] == "transaction":
        if obj["amount"] <= 0 or obj["amount"] > MAX_AMOUNT:
            raise HTTPException(422, "금액은 1원 이상이어야 합니다.")
        if obj["category"] not in {"income", "expense"}:
            raise HTTPException(422, "수입 또는 지출을 선택하십시오.")
    return obj


@router.get("/calendar", response_class=HTMLResponse)
def planner_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(VIEW.read_text(encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


@router.get("/api/planner/entries")
def entries(request: Request, kind: str | None = None, start: str | None = None, end: str | None = None):
    user_id = require_user(request)
    if kind is not None and kind not in KINDS:
        raise HTTPException(422, "지원하지 않는 유형입니다.")
    start, end = _date(start), _date(end)
    sql = "SELECT * FROM entries WHERE user_id=?"
    args = [user_id]
    if kind:
        sql += " AND kind=?"; args.append(kind)
    if start:
        sql += " AND event_date>=?"; args.append(start)
    if end:
        sql += " AND event_date<?"; args.append(end)
    sql += " ORDER BY COALESCE(event_date,'9999-12-31'),COALESCE(start_time,''),id DESC LIMIT 2000"
    with _conn() as db:
        return {"items": [dict(row) for row in db.execute(sql, args)]}


@router.post("/api/planner/entries", status_code=201)
def create_entry(body: EntryPayload, request: Request):
    user_id = require_user(request); _same_origin(request)
    o = _validated(body)
    now = _stamp()
    with _conn() as db:
        cur = db.execute("""INSERT INTO entries
           (user_id,kind,title,body,event_date,start_time,end_time,completed,amount,category,created_at,updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (user_id, o["kind"],o["title"],o["body"],o["event_date"],o["start_time"],
             o["end_time"],int(o["completed"]),o["amount"],o["category"],now,now))
        return {"id": cur.lastrowid, "ok": True}


@router.put("/api/planner/entries/{entry_id}")
def update_entry(entry_id: int, body: EntryPayload, request: Request):
    user_id = require_user(request); _same_origin(request)
    o = _validated(body)
    with _conn() as db:
        old = db.execute("SELECT kind FROM entries WHERE id=? AND user_id=?",
                         (entry_id,user_id)).fetchone()
        if old is None:
            raise HTTPException(404, "항목을 찾지 못했습니다.")
        if old["kind"] != o["kind"]:
            raise HTTPException(422, "항목 유형은 변경할 수 없습니다.")
        db.execute("""UPDATE entries SET title=?,body=?,event_date=?,start_time=?,end_time=?,
              completed=?,amount=?,category=?,updated_at=? WHERE id=? AND user_id=?""",
           (o["title"],o["body"],o["event_date"],o["start_time"],o["end_time"],
            int(o["completed"]),o["amount"],o["category"],_stamp(),entry_id,user_id))
    return {"ok":True}


@router.delete("/api/planner/entries/{entry_id}")
def delete_entry(entry_id: int, request: Request):
    user_id = require_user(request); _same_origin(request)
    with _conn() as db:
        cur = db.execute("DELETE FROM entries WHERE id=? AND user_id=?", (entry_id,user_id))
        if cur.rowcount != 1:
            raise HTTPException(404, "항목을 찾지 못했습니다.")
    return {"ok":True}


def _google_creds():
    # Explicit planner-specific credentials take priority. Existing ECHO OAuth
    # client may be reused only for a separately consented Calendar scope.
    return (os.getenv("PLANNER_GOOGLE_CLIENT_ID") or os.getenv("ECHO_GOOGLE_CLIENT_ID"),
            os.getenv("PLANNER_GOOGLE_CLIENT_SECRET") or os.getenv("ECHO_GOOGLE_CLIENT_SECRET"))


def _google_connected(user_id):
    with _conn() as db:
        return db.execute("SELECT 1 FROM google_tokens WHERE user_id=?", (user_id,)).fetchone() is not None


@router.get("/api/planner/google/status")
def google_status(request: Request):
    uid = require_user(request)
    cid, secret = _google_creds()
    return {"configured": bool(cid and secret), "connected": _google_connected(uid),
            "redirect_uri": GOOGLE_CALLBACK, "scope": GOOGLE_SCOPE}


@router.get("/api/planner/google/connect")
def google_connect(request: Request):
    uid = require_user(request)
    cid, secret = _google_creds()
    if not cid or not secret:
        raise HTTPException(503, "Google OAuth 클라이언트 설정이 필요합니다.")
    state = secrets.token_urlsafe(40)
    now = datetime.now(timezone.utc)
    with _conn() as db:
        db.execute("DELETE FROM oauth_states WHERE expires_at<?", (now.isoformat(),))
        db.execute("INSERT INTO oauth_states(state_hash,user_id,expires_at) VALUES(?,?,?)",
                   (hashlib.sha256(state.encode()).hexdigest(),uid,(now + timedelta(minutes=10)).isoformat()))
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id":cid, "redirect_uri":GOOGLE_CALLBACK, "response_type":"code",
        "scope":GOOGLE_SCOPE, "access_type":"offline", "prompt":"consent",
        "state":state,
    })
    return RedirectResponse(url, status_code=303)


@router.get("/api/planner/google/callback")
async def google_callback(state: str = "", code: str = "", error: str = ""):
    if error:
        return RedirectResponse("/calendar?google=denied", status_code=303)
    if not code or not state:
        raise HTTPException(400, "OAuth 응답이 유효하지 않습니다.")
    hashed = hashlib.sha256(state.encode()).hexdigest()
    with _conn() as db:
        row = db.execute("SELECT user_id,expires_at FROM oauth_states WHERE state_hash=?", (hashed,)).fetchone()
        db.execute("DELETE FROM oauth_states WHERE state_hash=?", (hashed,))
    if row is None or row["expires_at"] <= _stamp():
        raise HTTPException(400, "OAuth 상태가 만료되었거나 사용되었습니다.")
    cid, secret = _google_creds()
    if not cid or not secret:
        raise HTTPException(503, "Google OAuth 설정이 없습니다.")
    async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
        resp = await client.post("https://oauth2.googleapis.com/token", data={
            "code":code, "client_id":cid, "client_secret":secret,
            "redirect_uri":GOOGLE_CALLBACK, "grant_type":"authorization_code"})
    if resp.status_code != 200:
        return RedirectResponse("/calendar?google=failed", status_code=303)
    tokens = resp.json()
    scopes = tokens.get("scope", "").split()
    refresh = tokens.get("refresh_token")
    if GOOGLE_SCOPE not in scopes or not refresh:
        return RedirectResponse("/calendar?google=scope", status_code=303)
    ciphertext = _fernet().encrypt(refresh.encode()).decode()
    with _conn() as db:
        db.execute("""INSERT INTO google_tokens(user_id,refresh_token,updated_at) VALUES(?,?,?)
                      ON CONFLICT(user_id) DO UPDATE SET refresh_token=excluded.refresh_token,
                      updated_at=excluded.updated_at""", (row["user_id"],ciphertext,_stamp()))
    return RedirectResponse("/calendar?google=connected",status_code=303)


@router.post("/api/planner/google/disconnect")
def google_disconnect(request: Request):
    uid = require_user(request); _same_origin(request)
    with _conn() as db:
        db.execute("DELETE FROM google_tokens WHERE user_id=?", (uid,))
    return {"ok":True}


async def _access_token(uid):
    cid, secret = _google_creds()
    if not cid or not secret:
        raise HTTPException(503, "Google OAuth 설정이 없습니다.")
    with _conn() as db:
        row = db.execute("SELECT refresh_token FROM google_tokens WHERE user_id=?", (uid,)).fetchone()
    if not row:
        raise HTTPException(409, "Google Calendar를 연결하십시오.")
    try:
        refresh = _fernet().decrypt(row["refresh_token"].encode()).decode()
    except Exception:
        raise HTTPException(503, "저장된 인증 정보를 읽을 수 없습니다.")
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False) as client:
            res = await client.post("https://oauth2.googleapis.com/token",data={
                "client_id":cid, "client_secret":secret,"refresh_token":refresh,
                "grant_type":"refresh_token"})
        if res.status_code != 200:
            raise HTTPException(502, "Google 인증 갱신에 실패했습니다. 다시 연결하십시오.")
        return res.json()["access_token"]
    except httpx.HTTPError:
        raise HTTPException(502, "Google 인증 서버에 연결할 수 없습니다.")


async def _google_api(uid, method, path, *, params=None, body=None):
    access = await _access_token(uid)
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            res = await client.request(method, "https://www.googleapis.com/calendar/v3/" + path,
                headers={"Authorization":"Bearer "+access},params=params,json=body)
        if res.status_code >= 400:
            raise HTTPException(502, "Google Calendar API 오류 ("+str(res.status_code)+")")
        return res.json() if res.content else {"ok":True}
    except httpx.HTTPError:
        raise HTTPException(502, "Google Calendar 서버에 연결할 수 없습니다.")


@router.get("/api/planner/google/events")
async def google_events(request: Request, start: str, end: str):
    uid = require_user(request)
    start,end = _date(start),_date(end)
    if not start or not end or end <= start:
        raise HTTPException(422, "유효한 조회 기간이 필요합니다.")
    if (datetime.fromisoformat(end)-datetime.fromisoformat(start)).days > 95:
        raise HTTPException(422, "조회 기간은 95일 이하여야 합니다.")
    items=[]; page=None
    for _ in range(8):
        params={"timeMin":start+"T00:00:00+09:00","timeMax":end+"T00:00:00+09:00",
                "singleEvents":"true","orderBy":"startTime","maxResults":250,"timeZone":"Asia/Seoul"}
        if page: params["pageToken"]=page
        data=await _google_api(uid,"GET","calendars/primary/events",params=params)
        for event in data.get("items", []):
            if event.get("status") == "cancelled": continue
            st=event.get("start",{})
            en=event.get("end",{})
            when=st.get("date") or st.get("dateTime","")[:10]
            time=st.get("dateTime","")[11:16] or None
            endtime=en.get("dateTime","")[11:16] or None
            items.append({"id":event.get("id"),"kind":"event","title":event.get("summary") or "(제목 없음)",
                          "body":event.get("description") or "","event_date":when,
                          "start_time":time,"end_time":endtime,"source":"google",
                          "html_link":event.get("htmlLink")})
        page=data.get("nextPageToken")
        if not page: break
    return {"items":items,"truncated":bool(page)}


def _event_data(payload):
    o=_validated(payload)
    if o["kind"] != "event":
        raise HTTPException(422, "일정만 동기화할 수 있습니다.")
    day=o["event_date"]
    if o["start_time"]:
        start=day+"T"+o["start_time"]+":00+09:00"
        if o["end_time"]:
            end=day+"T"+o["end_time"]+":00+09:00"
            if o["end_time"] <= o["start_time"]:
                enddt=datetime.fromisoformat(end)+timedelta(days=1)
                end=enddt.isoformat()
        else:
            end=(datetime.fromisoformat(start)+timedelta(hours=1)).isoformat()
        interval={"start":{"dateTime":start,"timeZone":"Asia/Seoul"},
                  "end":{"dateTime":end,"timeZone":"Asia/Seoul"}}
    else:
        interval={"start":{"date":day}, "end":{"date":(datetime.fromisoformat(day)+timedelta(days=1)).date().isoformat()}}
    return {"summary":o["title"], "description":o["body"], **interval}


@router.post("/api/planner/google/events",status_code=201)
async def google_event_create(body: EntryPayload, request: Request):
    uid=require_user(request); _same_origin(request)
    return await _google_api(uid,"POST","calendars/primary/events",body=_event_data(body))


@router.put("/api/planner/google/events/{event_id}")
async def google_event_update(event_id: str, body: EntryPayload, request: Request):
    uid=require_user(request); _same_origin(request)
    if not re.fullmatch("[a-zA-Z0-9_@.-]{1,400}", event_id):
        raise HTTPException(422,"일정 ID가 유효하지 않습니다.")
    return await _google_api(uid,"PATCH","calendars/primary/events/"+event_id,body=_event_data(body))


@router.delete("/api/planner/google/events/{event_id}")
async def google_event_delete(event_id: str, request: Request):
    uid=require_user(request); _same_origin(request)
    if not re.fullmatch("[a-zA-Z0-9_@.-]{1,400}", event_id):
        raise HTTPException(422,"일정 ID가 유효하지 않습니다.")
    return await _google_api(uid,"DELETE","calendars/primary/events/"+event_id)
