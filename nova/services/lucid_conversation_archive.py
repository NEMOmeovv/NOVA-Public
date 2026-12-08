"""Automatic NOVA conversation archive and recall backed by LUCID.

Only user-visible USER/NOVA messages are written. Internal prompts, reasoning,
tool traces, and credentials outside the visible chat transcript are not
added by this service.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path
from threading import Lock

from .lucid_coordination import lucid_vault_lock
from .lucid_service import LucidError, _root


ARCHIVE_ENABLED = os.getenv(
    "NOVA_LUCID_CONVERSATION_ARCHIVE",
    "1",
).strip().lower() not in {"0", "false", "no", "off"}

ARCHIVE_DIR = Path("04 NOVA") / "Logs"
CONVERSATION_HUB = "[[04 NOVA/Conversations/대화 내역|대화 내역]]"
_MAX_LOG_BYTES = 4_000_000
_MAX_SEARCH_FILES = 300
_archive_lock = Lock()


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _yaml_quote(value: str) -> str:
    return json.dumps(str(value or ""), ensure_ascii=False)


def _safe_session_name(session_id: str) -> str:
    raw = str(session_id or "").strip()
    if not raw:
        raise ValueError("session_id required")
    safe = re.sub(r"[^0-9A-Za-z가-힣_.-]+", "-", raw).strip(".-")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    if not safe:
        return f"session-{digest}"
    safe = safe[:88]
    return f"{safe}-{digest}"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=".nova-log-",
        suffix=".tmp",
        dir=str(path.parent),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


def _existing_session_path(root: Path, session_name: str) -> Path | None:
    base = root / ARCHIVE_DIR
    if not base.is_dir():
        return None
    matches = list(base.glob(f"*/{session_name}.md"))
    if not matches:
        return None
    return max(matches, key=lambda item: item.stat().st_mtime)


def _message_marker(message_id: str) -> str:
    value = str(message_id or "").strip()
    if not value:
        return ""
    return f"<!-- LUCID_NOVA_MESSAGE_ID {_yaml_quote(value)} -->"


def _queue_autocommit(
    *,
    session_id: str,
    path: str,
    title: str,
) -> dict:
    from .lucid_conversation_autosync import mark_conversation_dirty

    return mark_conversation_dirty(
        session_id=session_id,
        path=path,
        title=title,
    )


def _message_block(
    *,
    role: str,
    content: str,
    message_id: str,
    timestamp: str,
) -> str:
    label = "USER" if role == "user" else "NOVA"
    marker = _message_marker(message_id)
    pieces = []
    if marker:
        pieces.append(marker)
    pieces.append(
        "<!-- LUCID_NOVA_MESSAGE "
        + json.dumps(
            {
                "id": str(message_id or ""),
                "role": role,
                "at": timestamp,
            },
            ensure_ascii=False,
        )
        + " -->"
    )
    pieces.append(f"## {timestamp[11:16]} · {label}\n\n{content.strip()}")
    return "\n".join(pieces)


def archive_turn(
    *,
    session_id: str,
    title: str,
    user_text: str,
    assistant_text: str,
    request_id: str,
    timestamp: str | None = None,
) -> dict:
    """Append one visible USER/NOVA turn to a single LUCID session note."""
    if not ARCHIVE_ENABLED:
        return {"ok": False, "reason": "disabled"}

    user_text = str(user_text or "").strip()
    assistant_text = str(assistant_text or "").strip()
    if not user_text and not assistant_text:
        return {"ok": False, "reason": "empty"}

    try:
        root = _root()
    except LucidError as exc:
        return {"ok": False, "reason": "lucid_unreachable", "error": str(exc)}

    stamp = str(timestamp or "").strip() or _now()
    if len(stamp) < 16:
        stamp = _now()

    session_name = _safe_session_name(session_id)
    existing_path = _existing_session_path(root, session_name)
    target = existing_path or (
        root / ARCHIVE_DIR / stamp[:7] / f"{session_name}.md"
    )
    relative = target.relative_to(root).as_posix()

    user_id = f"{request_id}:user" if request_id else ""
    assistant_id = f"{request_id}:assistant" if request_id else ""
    safe_title = re.sub(r"\s+", " ", str(title or "")).strip()
    safe_title = safe_title[:100] or f"NOVA Session {session_name[:24]}"

    with lucid_vault_lock(), _archive_lock:
        if target.is_file():
            if target.stat().st_size > _MAX_LOG_BYTES:
                return {
                    "ok": False,
                    "reason": "log_too_large",
                    "path": relative,
                }
            text = target.read_text(encoding="utf-8", errors="replace")
        else:
            text = (
                "---\n"
                "type: nova-log\n"
                "source: NOVA\n"
                "recording: automatic\n"
                f"session_id: {_yaml_quote(session_id)}\n"
                f"started_at: {_yaml_quote(stamp)}\n"
                f"updated_at: {_yaml_quote(stamp)}\n"
                f"conversation_hub: {_yaml_quote(CONVERSATION_HUB)}\n"
                "tags:\n"
                f"  - {_yaml_quote('nova')}\n"
                f"  - {_yaml_quote('conversation-log')}\n"
                "---\n\n"
                f"# {safe_title}\n"
            )

        if not re.search(r"^conversation_hub:\s*.*$", text, flags=re.MULTILINE):
            if re.search(r"^updated_at:\s*.*$", text, flags=re.MULTILINE):
                text = re.sub(
                    r"^(updated_at:\s*.*)$",
                    r"\1\nconversation_hub: " + _yaml_quote(CONVERSATION_HUB),
                    text,
                    count=1,
                    flags=re.MULTILINE,
                )
            else:
                text = text.rstrip() + "\n\n" + CONVERSATION_HUB + "\n"

        blocks = []
        if user_text:
            marker = _message_marker(user_id)
            if not marker or marker not in text:
                blocks.append(
                    _message_block(
                        role="user",
                        content=user_text,
                        message_id=user_id,
                        timestamp=stamp,
                    )
                )

        if assistant_text:
            marker = _message_marker(assistant_id)
            if not marker or marker not in text:
                blocks.append(
                    _message_block(
                        role="assistant",
                        content=assistant_text,
                        message_id=assistant_id,
                        timestamp=stamp,
                    )
                )

        if not blocks:
            autosync = _queue_autocommit(
                session_id=session_id,
                path=relative,
                title=safe_title,
            )
            return {
                "ok": True,
                "path": relative,
                "deduplicated": True,
                "autosync": autosync,
            }

        text = text.rstrip() + "\n\n" + "\n\n".join(blocks) + "\n"
        if re.search(r"^updated_at:\s*.*$", text, flags=re.MULTILINE):
            text = re.sub(
                r"^updated_at:\s*.*$",
                f"updated_at: {_yaml_quote(stamp)}",
                text,
                count=1,
                flags=re.MULTILINE,
            )
        _atomic_write(target, text)
        autosync = _queue_autocommit(
            session_id=session_id,
            path=relative,
            title=safe_title,
        )

    return {
        "ok": True,
        "path": relative,
        "deduplicated": False,
        "messages_added": len(blocks),
        "autosync": autosync,
    }


def _search_terms(text: str) -> list[str]:
    words = re.findall(r"[0-9A-Za-z가-힣_\-]{2,}", str(text or "").casefold())
    seen = []
    for word in words:
        if word not in seen:
            seen.append(word)
    return seen[:12]


def _clean_log_for_recall(text: str) -> str:
    text = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.DOTALL)
    text = re.sub(r"<!--\s*LUCID_NOVA_MESSAGE.*?-->", "", text)
    return text.strip()


def recent_session_context(
    session_id: str,
    *,
    max_chars: int = 3500,
) -> dict | None:
    """Return the tail of the current archived session for reload recovery."""
    if not ARCHIVE_ENABLED:
        return None

    try:
        root = _root()
        session_name = _safe_session_name(session_id)
    except (LucidError, ValueError):
        return None

    path = _existing_session_path(root, session_name)
    if not path or not path.is_file():
        return None

    try:
        if path.stat().st_size > _MAX_LOG_BYTES:
            return None
        clean = _clean_log_for_recall(
            path.read_text(encoding="utf-8", errors="replace")
        )
    except OSError:
        return None

    clean = clean[-max(800, min(int(max_chars), 6000)):].strip()
    if not clean:
        return None

    return {
        "kind": "nova_session_tail",
        "content": (
            path.relative_to(root).as_posix()
            + "\n"
            + clean
        ),
        "keywords": "current session, recent conversation",
        "importance": 3,
    }


def search_conversation_logs(
    query: str,
    *,
    limit: int = 2,
    exclude_session_id: str | None = None,
) -> list[dict]:
    """Return compact relevant excerpts from archived NOVA conversations."""
    if not ARCHIVE_ENABLED:
        return []

    terms = _search_terms(query)
    if not terms:
        return []

    try:
        root = _root()
    except LucidError:
        return []

    base = root / ARCHIVE_DIR
    if not base.is_dir():
        return []

    exclude_name = ""
    if exclude_session_id:
        try:
            exclude_name = _safe_session_name(exclude_session_id)
        except ValueError:
            exclude_name = ""

    files = [path for path in base.glob("*/*.md") if path.is_file()]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    files = files[:_MAX_SEARCH_FILES]

    folded_query = str(query or "").casefold().strip()
    scored = []

    for path in files:
        if exclude_name and path.stem == exclude_name:
            continue
        try:
            if path.stat().st_size > _MAX_LOG_BYTES:
                continue
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        clean = _clean_log_for_recall(raw)
        folded = clean.casefold()
        score = 0

        if folded_query and folded_query in folded:
            score += 8

        first_pos = None
        matched = []
        for term in terms:
            pos = folded.find(term)
            if pos < 0:
                continue
            matched.append(term)
            score += 1
            if first_pos is None or pos < first_pos:
                first_pos = pos

        if not matched or first_pos is None:
            continue

        start = max(0, first_pos - 260)
        end = min(len(clean), first_pos + 980)
        snippet = clean[start:end].strip()
        if start:
            snippet = "…" + snippet
        if end < len(clean):
            snippet += "…"

        relative = path.relative_to(root).as_posix()
        scored.append(
            {
                "kind": "nova_conversation",
                "content": f"{relative}\n{snippet}",
                "keywords": ", ".join(matched[:8]),
                "importance": 2,
                "score": score,
                "_mtime": path.stat().st_mtime,
            }
        )

    scored.sort(
        key=lambda item: (-item["score"], -item["_mtime"])
    )
    result = []
    for item in scored[: max(1, min(int(limit), 5))]:
        item = dict(item)
        item.pop("_mtime", None)
        item.pop("score", None)
        result.append(item)
    return result


def archive_status() -> dict:
    try:
        root = _root()
        base = root / ARCHIVE_DIR
        logs = len(list(base.glob("*/*.md"))) if base.is_dir() else 0
        return {
            "enabled": ARCHIVE_ENABLED,
            "reachable": True,
            "path": ARCHIVE_DIR.as_posix(),
            "logs": logs,
        }
    except LucidError as exc:
        return {
            "enabled": ARCHIVE_ENABLED,
            "reachable": False,
            "path": ARCHIVE_DIR.as_posix(),
            "logs": 0,
            "error": str(exc),
        }
