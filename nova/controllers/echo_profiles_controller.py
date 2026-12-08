"""Owner-approved ECHO profile labels, scoped by NOVA account and label.

Google-looking email addresses are ONLY labels, never Google authentication.
Device privileges require NOVA mTLS plus explicit owner-approved pairing.
"""
from __future__ import annotations
import hashlib
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from . import echo_account_controller as pairing
from .dependencies import require_user
from .echo_controller import _require_same_origin

router = APIRouter(prefix="/api/echo-profiles", tags=["echo-profiles"])
ROOT=Path(__file__).resolve().parents[2]
DB=ROOT/"data"/"echo_profiles.db"
BROWSER="http://127.0.0.1:8771/api/browser/status"
PROFILE_KEY=re.compile(r"^[0-9a-f]{64}$")
DEVICE_ID=re.compile(r"^[A-Za-z0-9_-]{6,72}$")


def _db():
    DB.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if not DB.exists():DB.touch(mode=0o600)
    DB.chmod(0o600)
    db=sqlite3.connect(DB,timeout=10)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS profiles (
      owner_id INTEGER NOT NULL,
      profile_key TEXT NOT NULL,
      label TEXT NOT NULL,
      PRIMARY KEY(owner_id,profile_key)
    );
    CREATE TABLE IF NOT EXISTS tabs (
      owner_id INTEGER NOT NULL,
      profile_key TEXT NOT NULL,
      device_id TEXT NOT NULL,
      tab_id TEXT NOT NULL,
      url TEXT NOT NULL,
      title TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      PRIMARY KEY(owner_id,profile_key,device_id,tab_id)
    );
    CREATE TABLE IF NOT EXISTS browser_bindings (
      owner_id INTEGER PRIMARY KEY,
      profile_key TEXT NOT NULL
    );
    """)
    return db


def _normalize(label: str) -> str:
    name=label.strip().casefold()
    if not name or len(name)>120 or any(ord(c)<32 for c in name):
        raise HTTPException(400,"Invalid profile label")
    return name


def _key(label:str)->str:
    return hashlib.sha256(_normalize(label).encode("utf-8")).hexdigest()


def _owner_from_header(auth:str)->int:
    return pairing._device_owner(auth)


def _require_owner_profile(db,owner:int,key:str):
    if not PROFILE_KEY.fullmatch(key):
        raise HTTPException(400,"Invalid profile key")
    row=db.execute("SELECT label FROM profiles WHERE owner_id=? AND profile_key=?",
                   (owner,key)).fetchone()
    if not row:raise HTTPException(404,"Unknown ECHO profile")
    return row["label"]


class CreateProfile(BaseModel):
    label:str=Field(min_length=1,max_length=120)


class Tab(BaseModel):
    id:str=Field(min_length=1,max_length=72)
    url:str=Field(min_length=8,max_length=2048)
    title:str=Field(default="",max_length=180)

    @field_validator("url")
    @classmethod
    def http_only(cls,url:str):
        parsed=urlsplit(url)
        if parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Only HTTP(S) tab URLs")
        return url


class Snapshot(BaseModel):
    tabs:list[Tab]=Field(max_length=40)


class Binding(BaseModel):
    profile_key:str=Field(pattern=r"^[0-9a-f]{64}$")


@router.post("/pair/start")
def pair_start(body:pairing.PairStart):
    return pairing.pair_start(body)


@router.post("/pair/approve")
def pair_approve(body:pairing.PairApprove,request:Request):
    return pairing.pair_approve(body,request)


@router.post("/pair/poll")
def pair_poll(body:pairing.PairPoll):
    return pairing.pair_poll(body)


@router.delete("/session")
def logout(authorization:str=Header(default="")):
    return pairing.logout(authorization)


@router.get("/me")
def me(authorization:str=Header(default="")):
    return {"owner_id":_owner_from_header(authorization)}


@router.post("/profiles")
def register(body:CreateProfile,authorization:str=Header(default="")):
    uid=_owner_from_header(authorization)
    label=_normalize(body.label)
    key=_key(label)
    with _db() as db:
        db.execute("INSERT OR IGNORE INTO profiles(owner_id,profile_key,label) VALUES(?,?,?)",
                   (uid,key,label))
    return {"profile_key":key,"label":label}


@router.get("/profiles")
def profiles(request:Request):
    uid=int(require_user(request))
    with _db() as db:
        rows=db.execute("SELECT profile_key,label FROM profiles WHERE owner_id=? ORDER BY label",
                        (uid,)).fetchall()
        chosen=db.execute("SELECT profile_key FROM browser_bindings WHERE owner_id=?",
                          (uid,)).fetchone()
    return {"profiles":[dict(x) for x in rows],
            "active_profile_key":chosen["profile_key"] if chosen else None}


def _live():
    try:
        with httpx.Client(timeout=3.5,trust_env=False) as client:
            resp=client.get(BROWSER)
            resp.raise_for_status()
            data=resp.json()
    except (httpx.HTTPError,ValueError,TypeError):
        return []
    if not data.get("running"):
        return []
    out=[]
    for t in data.get("tabs",[])[:50]:
        try:
            entry=Tab(id=str(t["id"])[:72],url=str(t["url"])[:2048],
                      title=str(t.get("title",""))[:180])
        except (KeyError,ValueError,TypeError):
            continue
        out.append({"device_id":"nova-browser","tab_id":entry.id,
                    "url":entry.url,"title":entry.title,"updated_at":"live"})
    return out


def _tabs_for(db,uid,key):
    rows=db.execute(
        "SELECT device_id,tab_id,url,title,updated_at FROM tabs"
        " WHERE owner_id=? AND profile_key=? ORDER BY updated_at DESC LIMIT 400",(uid,key)
    ).fetchall()
    linked=db.execute(
        "SELECT 1 FROM browser_bindings WHERE owner_id=? AND profile_key=?",
        (uid,key)
    ).fetchone()
    results=[dict(x) for x in rows]
    if linked:results.extend(_live())
    return {"tabs":results,"browser_linked":bool(linked)}


@router.get("/profiles/{key}/tabs")
def list_profile_tabs(key:str,authorization:str=Header(default="")):
    uid=_owner_from_header(authorization)
    with _db() as db:
        label=_require_owner_profile(db,uid,key)
        result=_tabs_for(db,uid,key)
    return {"label":label,**result}


@router.put("/profiles/{key}/devices/{device_id}/tabs")
def replace(key:str,device_id:str,body:Snapshot,authorization:str=Header(default="")):
    uid=_owner_from_header(authorization)
    if not DEVICE_ID.fullmatch(device_id) or device_id=="nova-browser":
        raise HTTPException(400,"Invalid device id")
    with _db() as db:
        _require_owner_profile(db,uid,key)
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM tabs WHERE owner_id=? AND profile_key=? AND device_id=?",
                   (uid,key,device_id))
        db.executemany(
            "INSERT INTO tabs(owner_id,profile_key,device_id,tab_id,url,title,updated_at)"
            " VALUES(?,?,?,?,?,?,?)",
            ((uid,key,device_id,t.id,t.url,t.title,pairing._timestamp()) for t in body.tabs)
        )
    return {"ok":True,"count":len(body.tabs)}


@router.get("/browser-tabs")
def owner_browser_tabs(request:Request):
    uid=int(require_user(request))
    with _db() as db:
        active=db.execute(
            "SELECT profile_key FROM browser_bindings WHERE owner_id=?",(uid,)
        ).fetchone()
        if not active:return {"profile_key":None,"tabs":[],"browser_linked":False}
        key=active["profile_key"]
        _require_owner_profile(db,uid,key)
        result=_tabs_for(db,uid,key)
    return {"profile_key":key,**result}


@router.post("/browser-binding")
def bind(body:Binding,request:Request):
    uid=int(require_user(request))
    _require_same_origin(request)
    with _db() as db:
        _require_owner_profile(db,uid,body.profile_key)
        prev=db.execute("SELECT profile_key FROM browser_bindings WHERE owner_id=?",
                        (uid,)).fetchone()
        if prev and prev["profile_key"]!=body.profile_key:
            # Current single Chromium runtime is not safely account-isolated.
            # Refuse to reattribute open tabs to a different label.
            if _live():
                raise HTTPException(409,
                    "Close NOVA Chromium web tabs before changing the linked ECHO profile")
        db.execute("INSERT INTO browser_bindings(owner_id,profile_key) VALUES(?,?)"
                   " ON CONFLICT(owner_id) DO UPDATE SET profile_key=excluded.profile_key",
                   (uid,body.profile_key))
    return {"ok":True,"active_profile_key":body.profile_key}


@router.delete("/browser-binding")
def unbind(request:Request):
    uid=int(require_user(request))
    _require_same_origin(request)
    with _db() as db:
        db.execute("DELETE FROM browser_bindings WHERE owner_id=?",(uid,))
    return {"ok":True}


@router.get("/health")
def health(request:Request):
    require_user(request)
    return {"ok":True,"service":"ECHO profile-label sync","google_auth_required":False}
