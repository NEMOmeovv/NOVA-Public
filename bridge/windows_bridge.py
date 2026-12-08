import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib import error, request

BASE_DIR = Path(__file__).resolve().parent
TOKEN_PATH = BASE_DIR / "windows_bridge_token"
CONFIG_PATH = BASE_DIR / "windows_bridge_config.json"
LEGACY_URL_PATH = BASE_DIR / "nova_url.txt"
LUCID_PATH_FILE = BASE_DIR / "lucid_vault_path.txt"
LOG_PATH = BASE_DIR / "windows_bridge.log"
POLL_SECONDS = 2

_BLOCKED_PARTS = {".obsidian", ".git", ".trash", "node_modules"}
_MAX_NOTE_BYTES = 2_000_000


def nova_url() -> str:
    value = os.environ.get("NOVA_URL", "").strip()
    if value:
        return value.rstrip("/")

    if CONFIG_PATH.is_file():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            value = str(data.get("nova_url") or "").strip()
            if value:
                return value.rstrip("/")
        except (OSError, json.JSONDecodeError):
            pass

    if LEGACY_URL_PATH.is_file():
        value = LEGACY_URL_PATH.read_text(encoding="utf-8").strip()
        if value:
            return value.rstrip("/")

    raise RuntimeError(
        "NOVA server URL is not configured. Set NOVA_URL or "
        "windows_bridge_config.json."
    )


def token() -> str:
    return TOKEN_PATH.read_text(encoding="utf-8").strip()


def log(message: str) -> None:
    stamp = datetime.now().isoformat(timespec="seconds")
    try:
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"[{stamp}] {message}\n")
    except OSError:
        pass


def api(path: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None
    headers = {"Authorization": "Bearer " + token()}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = request.Request(nova_url() + path, data=data, headers=headers, method=method)
    with request.urlopen(req, timeout=8) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def report(
    command_id: str,
    status: str,
    result: dict | list | str | None = None,
    error_message: str | None = None,
) -> None:
    payload = {"id": command_id, "status": status}
    if result is not None:
        payload["result"] = result
    if error_message:
        payload["error"] = error_message
    try:
        api("/api/bridge/result", "POST", payload)
    except Exception as exc:
        log(f"result report failed id={command_id}: {type(exc).__name__}")


def _lucid_root() -> Path:
    if not LUCID_PATH_FILE.is_file():
        raise RuntimeError("LUCID Vault path is not configured")
    raw = LUCID_PATH_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        raise RuntimeError("LUCID Vault path is empty")
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise RuntimeError("LUCID Vault path is unavailable")
    return root


def _relative_text(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _allowed_relative_path(relative: str, *, markdown_only: bool = True) -> Path:
    root = _lucid_root()
    raw = str(relative or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("note path required")
    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("unsafe note path")
    if any(part.lower() in _BLOCKED_PARTS or part.startswith(".") for part in candidate.parts):
        raise ValueError("protected LUCID path")
    full = (root / candidate).resolve()
    try:
        full.relative_to(root)
    except ValueError as exc:
        raise ValueError("path escapes LUCID Vault") from exc
    if markdown_only and full.suffix.lower() != ".md":
        raise ValueError("only Markdown notes are available in this phase")
    return full


def _iter_markdown(root: Path):
    for current_root, dirs, files in os.walk(root):
        dirs[:] = [
            name for name in dirs
            if name.lower() not in _BLOCKED_PARTS and not name.startswith(".")
        ]
        current = Path(current_root)
        for name in files:
            if name.lower().endswith(".md"):
                yield current / name


def _lucid_status() -> dict:
    root = _lucid_root()
    markdown = 0
    drawings = 0
    pdfs = 0
    for current_root, dirs, files in os.walk(root):
        dirs[:] = [
            name for name in dirs
            if name.lower() not in _BLOCKED_PARTS and not name.startswith(".")
        ]
        for name in files:
            lower = name.lower()
            if lower.endswith(".md"):
                markdown += 1
            elif lower.endswith(".lucid-drawing"):
                drawings += 1
            elif lower.endswith(".pdf"):
                pdfs += 1
    return {
        "configured": True,
        "reachable": True,
        "bridge": "windows",
        "vault_path": str(root),
        "vault_name": root.name,
        "markdown_files": markdown,
        "drawing_files": drawings,
        "pdf_files": pdfs,
        "obsidian_vault": (root / ".obsidian").is_dir(),
        "mode": "explicit_read_inbox_write",
        "conversation_export_enabled": False,
        "content_read_enabled": True,
        "write_enabled": True,
        "write_scope": "00 Inbox/NOVA",
        "sql_memory_unchanged": True,
    }


def _lucid_set_path(payload: dict) -> dict:
    raw = str(payload.get("vault_path", "")).strip()
    if not raw:
        raise ValueError("vault_path required")
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise ValueError("LUCID Vault folder not found")
    if not (path / ".obsidian").is_dir():
        raise ValueError("Obsidian Vault (.obsidian) not found")
    LUCID_PATH_FILE.write_text(str(path) + "\n", encoding="utf-8")
    return _lucid_status()


def _lucid_clear_path() -> dict:
    LUCID_PATH_FILE.unlink(missing_ok=True)
    return {
        "configured": False,
        "reachable": False,
        "bridge": "windows",
        "vault_path": "",
        "vault_name": "",
        "markdown_files": 0,
        "drawing_files": 0,
        "pdf_files": 0,
        "mode": "explicit_read_inbox_write",
        "conversation_export_enabled": False,
        "content_read_enabled": True,
        "write_enabled": True,
        "write_scope": "00 Inbox/NOVA",
        "sql_memory_unchanged": True,
    }


def _lucid_list(payload: dict) -> dict:
    root = _lucid_root()
    try:
        limit = max(1, min(int(payload.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50
    notes = []
    for path in _iter_markdown(root):
        try:
            stat = path.stat()
        except OSError:
            continue
        notes.append({
            "path": _relative_text(path, root),
            "title": path.stem,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })
    notes.sort(key=lambda item: item["modified"], reverse=True)
    return {"notes": notes[:limit], "total": len(notes)}


def _read_text_limited(path: Path, max_chars: int = 12000) -> str:
    if not path.is_file():
        raise ValueError("note not found")
    if path.stat().st_size > _MAX_NOTE_BYTES:
        raise ValueError("note is too large")
    text = path.read_text(encoding="utf-8", errors="replace")
    return text[:max(1, min(max_chars, 50000))]


def _lucid_search(payload: dict) -> dict:
    root = _lucid_root()
    query = str(payload.get("query", "")).strip()
    if not query:
        raise ValueError("search query required")
    try:
        limit = max(1, min(int(payload.get("limit", 8)), 20))
    except (TypeError, ValueError):
        limit = 8

    q = query.casefold()
    results = []
    for path in _iter_markdown(root):
        rel = _relative_text(path, root)
        score = 0
        snippet = ""
        if q in rel.casefold() or q in path.stem.casefold():
            score += 10
        try:
            text = _read_text_limited(path, 50000)
        except (OSError, ValueError):
            text = ""
        folded = text.casefold()
        pos = folded.find(q)
        if pos >= 0:
            score += 5
            start = max(0, pos - 90)
            end = min(len(text), pos + len(query) + 180)
            snippet = re.sub(r"\s+", " ", text[start:end]).strip()
        if score:
            results.append({
                "path": rel,
                "title": path.stem,
                "snippet": snippet[:320],
                "score": score,
            })

    results.sort(key=lambda item: (-item["score"], item["path"].casefold()))
    return {"query": query, "results": results[:limit], "count": len(results[:limit])}


def _lucid_read(payload: dict) -> dict:
    relative = str(payload.get("path", "")).strip()
    path = _allowed_relative_path(relative)
    try:
        max_chars = int(payload.get("max_chars", 12000))
    except (TypeError, ValueError):
        max_chars = 12000
    content = _read_text_limited(path, max_chars)
    return {
        "path": relative.replace("\\", "/"),
        "title": path.stem,
        "content": content,
        "truncated": path.stat().st_size > len(content.encode("utf-8")),
    }


def _safe_title(value: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", value)
    title = re.sub(r"\s+", " ", title).strip().strip(".")
    if not title:
        title = "NOVA Note"
    return title[:80]


def _lucid_create_note(payload: dict) -> dict:
    root = _lucid_root()
    title = _safe_title(str(payload.get("title", "")))
    body = str(payload.get("content", "")).strip()
    if len(body) > 20000:
        raise ValueError("note content is too long")

    inbox = root / "00 Inbox" / "NOVA"
    inbox.mkdir(parents=True, exist_ok=True)

    target = inbox / f"{title}.md"
    suffix = 2
    while target.exists():
        target = inbox / f"{title} ({suffix}).md"
        suffix += 1

    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    text = (
        "---\n"
        "created_by: NOVA\n"
        f"created: {stamp}\n"
        "lucid_source: nova-explicit\n"
        "---\n\n"
        f"# {title}\n\n"
    )
    if body:
        text += body + "\n"

    fd, temp_name = tempfile.mkstemp(
        prefix=".nova-",
        suffix=".tmp",
        dir=str(inbox),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass

    return {
        "ok": True,
        "path": _relative_text(target, root),
        "title": target.stem,
        "write_scope": "00 Inbox/NOVA",
    }


def execute(command: dict) -> None:
    command_id = str(command.get("id", ""))
    action = str(command.get("action", ""))
    payload = command.get("payload")
    if not isinstance(payload, dict):
        payload = {}

    log(f"execute action={action} id={command_id}")

    try:
        if action == "shutdown":
            report(command_id, "accepted")
            subprocess.Popen(
                [r"C:\Windows\System32\shutdown.exe", "/s", "/t", "0"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return

        if action == "shutdown_schedule":
            delay_seconds = int(payload.get("delay_seconds", 0))
            if delay_seconds < 1 or delay_seconds > 315360000:
                raise ValueError("invalid shutdown delay")
            proc = subprocess.run(
                [
                    r"C:\Windows\System32\shutdown.exe",
                    "/s",
                    "/t",
                    str(delay_seconds),
                ],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                raise RuntimeError(detail or f"shutdown.exe returned {proc.returncode}")
            report(
                command_id,
                "completed",
                {
                    "ok": True,
                    "scheduled": True,
                    "delay_seconds": delay_seconds,
                    "returncode": proc.returncode,
                },
            )
            return

        if action == "shutdown_cancel":
            proc = subprocess.run(
                [r"C:\Windows\System32\shutdown.exe", "/a"],
                capture_output=True,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
            report(
                command_id,
                "completed",
                {
                    "ok": proc.returncode == 0,
                    "cancelled": proc.returncode == 0,
                    "returncode": proc.returncode,
                    "message": (proc.stderr or proc.stdout or "").strip(),
                },
            )
            return

        if action == "restart":
            report(command_id, "accepted")
            subprocess.Popen(
                [r"C:\Windows\System32\shutdown.exe", "/r", "/t", "0"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return

        if action == "lock":
            subprocess.Popen(
                [r"C:\Windows\System32\rundll32.exe", "user32.dll,LockWorkStation"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            report(command_id, "completed", {"ok": True})
            return

        handlers = {
            "lucid_status": lambda: _lucid_status(),
            "lucid_set_path": lambda: _lucid_set_path(payload),
            "lucid_clear_path": lambda: _lucid_clear_path(),
            "lucid_list": lambda: _lucid_list(payload),
            "lucid_search": lambda: _lucid_search(payload),
            "lucid_read": lambda: _lucid_read(payload),
            "lucid_create_note": lambda: _lucid_create_note(payload),
        }
        handler = handlers.get(action)
        if handler is None:
            report(command_id, "unknown_action")
            return

        result = handler()
        report(command_id, "completed", result)
    except Exception as exc:
        log(f"action failed action={action} id={command_id}: {type(exc).__name__}: {exc}")
        report(command_id, "error", error_message=str(exc))


def main() -> None:
    log("bridge starting")
    while True:
        try:
            api("/api/bridge/heartbeat", "POST", {})
            response = api("/api/bridge/poll?client=lucid-v1")
            command = response.get("command")
            if command:
                execute(command)
        except (
            error.URLError,
            error.HTTPError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
            RuntimeError,
        ) as exc:
            log(f"connection/config error: {type(exc).__name__}: {exc}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
