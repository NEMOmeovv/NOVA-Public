import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "nova_auth.db"
SESSION_DAYS = 30
_hasher = PasswordHasher()


def _now():
    return datetime.now(timezone.utc)


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_auth_db():
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions(
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)


def setup_required():
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def create_owner(username, password):
    username = username.strip()

    if not 3 <= len(username) <= 32:
        raise ValueError("아이디는 3~32자로 설정하십시오.")
    if not 12 <= len(password) <= 128:
        raise ValueError("비밀번호는 12~128자로 설정하십시오.")

    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")

        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            raise RuntimeError("회원가입이 이미 완료되었습니다.")

        cur = conn.execute(
            "INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",
            (
                username,
                _hasher.hash(password),
                _now().isoformat(timespec="seconds"),
            ),
        )
        return int(cur.lastrowid)


def authenticate(username, password):
    with _connect() as conn:
        row = conn.execute(
            "SELECT id,password_hash FROM users WHERE username=?",
            (username.strip(),),
        ).fetchone()

    if row is None:
        return None

    try:
        _hasher.verify(row["password_hash"], password)
    except (VerifyMismatchError, VerificationError):
        return None

    return int(row["id"])


def create_session(user_id):
    token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    now = _now()
    expires = now + timedelta(days=SESSION_DAYS)

    with _connect() as conn:
        conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ?",
            (now.isoformat(),),
        )
        conn.execute(
            "INSERT INTO sessions(token_hash,user_id,created_at,expires_at) "
            "VALUES(?,?,?,?)",
            (
                token_hash,
                user_id,
                now.isoformat(),
                expires.isoformat(),
            ),
        )

    return token


def session_user(token):
    if not token:
        return None

    token_hash = hashlib.sha256(token.encode()).hexdigest()
    now = _now().isoformat()

    with _connect() as conn:
        row = conn.execute(
            "SELECT user_id,expires_at FROM sessions WHERE token_hash=?",
            (token_hash,),
        ).fetchone()

        if row is None:
            return None

        if row["expires_at"] <= now:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash=?",
                (token_hash,),
            )
            return None

    return int(row["user_id"])


def delete_session(token):
    if not token:
        return

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with _connect() as conn:
        conn.execute(
            "DELETE FROM sessions WHERE token_hash=?",
            (token_hash,),
        )
