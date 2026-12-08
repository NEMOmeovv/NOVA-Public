"""Local LUCID Vault gateway for NOVA.

Phase policy:
- LUCID lives locally on the Raspberry Pi.
- NOVA conversation/memory SQLite remains unchanged.
- User-visible NOVA conversations are archived to 04 NOVA/Logs.
- Markdown reads happen for explicit LUCID operations and scoped conversation recall.
- General note writes remain limited to 00 Inbox/NOVA.
- Obsidian/Git/system metadata is excluded from content access.
"""

from __future__ import annotations

import os
import re
import tempfile
import urllib.parse
from datetime import datetime
from pathlib import Path

from ..instance_config import lucid_vault_path

ROOT = Path(__file__).resolve().parents[2]
PATH_FILE = ROOT / ".secrets" / "lucid_vault_path"

MODE = "local_read_scoped_write_conversation_archive"
CONVERSATION_EXPORT_ENABLED = True
CONTENT_READ_ENABLED = True
WRITE_ENABLED = True
WRITE_SCOPE = "00 Inbox/NOVA"
CONVERSATION_ARCHIVE_SCOPE = "04 NOVA/Logs"

_BLOCKED_PARTS = {".obsidian", ".git", ".trash", ".sync", "node_modules"}
_MAX_NOTE_BYTES = 2_000_000


class LucidError(RuntimeError):
    pass


def _configured_root() -> Path:
    raw = os.getenv("LUCID_VAULT_PATH", "").strip()
    if not raw and PATH_FILE.is_file():
        raw = PATH_FILE.read_text(encoding="utf-8").strip()
    if not raw:
        return lucid_vault_path()
    return Path(raw).expanduser()


def _root() -> Path:
    root = _configured_root().resolve()
    if not root.is_dir():
        raise LucidError(f"LUCID Vault가 없습니다: {root}")
    return root


def _iter_files(root: Path):
    for current_root, dirs, files in os.walk(root):
        dirs[:] = [
            name for name in dirs
            if name.lower() not in _BLOCKED_PARTS and not name.startswith(".")
        ]
        current = Path(current_root)
        for name in files:
            yield current / name


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _safe_markdown_path(relative: str) -> Path:
    root = _root()
    raw = str(relative or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("노트 경로가 필요합니다.")

    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("안전하지 않은 LUCID 경로입니다.")
    if any(part.lower() in _BLOCKED_PARTS or part.startswith(".") for part in candidate.parts):
        raise ValueError("보호된 LUCID 영역에는 접근할 수 없습니다.")

    full = (root / candidate).resolve()
    try:
        full.relative_to(root)
    except ValueError as exc:
        raise ValueError("LUCID Vault 밖의 경로에는 접근할 수 없습니다.") from exc

    if full.suffix.lower() != ".md":
        raise ValueError("현재 단계에서는 Markdown 노트만 읽을 수 있습니다.")
    return full


def _read_text_limited(path: Path, max_chars: int = 12000) -> str:
    if not path.is_file():
        raise ValueError("LUCID 노트를 찾지 못했습니다.")
    if path.stat().st_size > _MAX_NOTE_BYTES:
        raise ValueError("노트 파일이 너무 큽니다.")
    return path.read_text(encoding="utf-8", errors="replace")[:max_chars]


def _status(root: Path | None = None) -> dict:
    try:
        root = root or _root()
        reachable = True
        error = None
    except LucidError as exc:
        root = _configured_root()
        reachable = False
        error = str(exc)

    markdown = drawings = pdfs = 0
    if reachable:
        for path in _iter_files(root):
            lower = path.name.lower()
            if lower.endswith(".md"):
                markdown += 1
            elif lower.endswith(".lucid-drawing"):
                drawings += 1
            elif lower.endswith(".pdf"):
                pdfs += 1

    result = {
        "configured": True,
        "reachable": reachable,
        "storage": "local_pi",
        "vault_path": str(root),
        "vault_name": root.name,
        "markdown_files": markdown,
        "drawing_files": drawings,
        "pdf_files": pdfs,
        "obsidian_vault": bool(reachable and (root / ".obsidian").is_dir()),
        "mode": MODE,
        "conversation_export_enabled": CONVERSATION_EXPORT_ENABLED,
        "conversation_archive_scope": CONVERSATION_ARCHIVE_SCOPE,
        "content_read_enabled": CONTENT_READ_ENABLED,
        "write_enabled": WRITE_ENABLED,
        "write_scope": WRITE_SCOPE,
        "sql_memory_unchanged": True,
    }
    if error:
        result["error"] = error
    return result


def get_lucid_status() -> dict:
    return _status()


def save_lucid_path(vault_path: str) -> dict:
    raw = vault_path.strip()
    if not raw:
        raise ValueError("LUCID Vault 경로를 입력하십시오.")

    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ValueError("LUCID Vault 경로는 절대 경로여야 합니다.")
    path = path.resolve()
    if not path.is_dir():
        raise ValueError("해당 LUCID Vault 폴더가 존재하지 않습니다.")

    PATH_FILE.parent.mkdir(parents=True, exist_ok=True)
    PATH_FILE.write_text(str(path) + "\n", encoding="utf-8")
    PATH_FILE.chmod(0o600)
    return _status(path)


def test_lucid_connection() -> dict:
    status = get_lucid_status()
    if not status["reachable"]:
        return {
            **status,
            "ok": False,
            "message": status.get("error") or "LUCID Vault에 접근할 수 없습니다.",
        }

    return {
        **status,
        "ok": True,
        "message": (
            f"로컬 LUCID 연결 정상 · Markdown {status['markdown_files']}개 · "
            f"Drawing {status['drawing_files']}개 · 쓰기 범위 {WRITE_SCOPE}"
        ),
    }


def clear_lucid_path() -> dict:
    PATH_FILE.unlink(missing_ok=True)
    return _status()


def list_lucid_notes(limit: int = 50) -> dict:
    root = _root()
    limit = max(1, min(int(limit), 200))
    notes = []
    for path in _iter_files(root):
        if path.suffix.lower() != ".md":
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        notes.append({
            "path": _relative(path, root),
            "title": path.stem,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })
    notes.sort(key=lambda item: item["modified"], reverse=True)
    return {"notes": notes[:limit], "total": len(notes)}


def search_lucid_notes(query: str, limit: int = 8) -> dict:
    root = _root()
    query = query.strip()
    if not query:
        raise ValueError("검색어를 입력하십시오.")

    q = query.casefold()
    results = []
    for path in _iter_files(root):
        if path.suffix.lower() != ".md":
            continue

        rel = _relative(path, root)
        score = 0
        snippet = ""

        if q in rel.casefold() or q in path.stem.casefold():
            score += 10

        try:
            text = _read_text_limited(path, 50000)
        except (OSError, ValueError):
            text = ""

        pos = text.casefold().find(q)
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
    limit = max(1, min(int(limit), 20))
    return {"query": query, "results": results[:limit], "count": len(results[:limit])}


def read_lucid_note(path: str, max_chars: int = 12000) -> dict:
    full = _safe_markdown_path(path)
    max_chars = max(100, min(int(max_chars), 50000))
    content = _read_text_limited(full, max_chars)
    total_chars = len(full.read_text(encoding="utf-8", errors="replace"))
    return {
        "path": _relative(full, _root()),
        "title": full.stem,
        "content": content,
        "truncated": total_chars > len(content),
    }


def _safe_title(value: str) -> str:
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", value)
    title = re.sub(r"\s+", " ", title).strip().strip(".")
    return (title or "NOVA Note")[:80]


def create_lucid_note(title: str, content: str = "") -> dict:
    root = _root()
    title = _safe_title(title)
    body = str(content or "").strip()
    if len(body) > 20000:
        raise ValueError("초기 단계에서는 노트 본문을 20,000자 이하로 제한합니다.")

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

    fd, temp_name = tempfile.mkstemp(prefix=".nova-", suffix=".tmp", dir=str(inbox), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    finally:
        Path(temp_name).unlink(missing_ok=True)

    return {
        "ok": True,
        "path": _relative(target, root),
        "title": target.stem,
        "write_scope": WRITE_SCOPE,
    }

_WEB_VIEW_EXTENSIONS = {
    ".md", ".base", ".canvas", ".txt", ".json", ".svg",
    ".inklayer", ".lucid-drawing",
}


def _safe_web_path(relative: str) -> Path:
    root = _root()
    raw = str(relative or "").strip().replace("\\", "/")
    if not raw:
        raise ValueError("파일 경로가 필요합니다.")

    candidate = Path(raw)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("안전하지 않은 LUCID 경로입니다.")
    if any(part.lower() in _BLOCKED_PARTS or part.startswith(".") for part in candidate.parts):
        raise ValueError("보호된 LUCID 영역에는 접근할 수 없습니다.")

    full = (root / candidate).resolve()
    try:
        full.relative_to(root)
    except ValueError as exc:
        raise ValueError("LUCID Vault 밖의 경로에는 접근할 수 없습니다.") from exc

    if full.suffix.lower() not in _WEB_VIEW_EXTENSIONS:
        raise ValueError("웹에서 열 수 없는 파일 형식입니다.")
    if not full.is_file():
        raise ValueError("LUCID 파일을 찾지 못했습니다.")
    if full.stat().st_size > _MAX_NOTE_BYTES:
        raise ValueError("파일이 너무 큽니다.")
    return full


def list_lucid_documents() -> dict:
    root = _root()
    files = []
    for path in _iter_files(root):
        suffix = path.suffix.lower()
        if suffix not in _WEB_VIEW_EXTENSIONS:
            continue
        rel = _relative(path, root)
        stat = path.stat()
        kind = "markdown" if suffix == ".md" else "svg" if suffix == ".svg" else "text"
        files.append({
            "path": rel,
            "name": path.name,
            "title": path.stem,
            "folder": path.parent.relative_to(root).as_posix()
            if path.parent != root
            else "",
            "extension": suffix,
            "kind": kind,
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(
                stat.st_mtime
            ).astimezone().isoformat(timespec="seconds"),
        })

    files.sort(key=lambda item: item["path"].casefold())
    return {
        "vault": root.name,
        "count": len(files),
        "files": files,
    }


def read_lucid_web_file(path: str, max_chars: int = 120000) -> dict:
    full = _safe_web_path(path)
    max_chars = max(100, min(int(max_chars), 200000))
    text = full.read_text(encoding="utf-8", errors="replace")
    suffix = full.suffix.lower()
    kind = "markdown" if suffix == ".md" else "svg" if suffix == ".svg" else "text"
    return {
        "path": _relative(full, _root()),
        "title": full.stem,
        "extension": suffix,
        "kind": kind,
        "content": text[:max_chars],
        "truncated": len(text) > max_chars,
    }


def _resolve_graph_target(
    source_path: str,
    target: str,
    path_map: dict[str, str],
    title_map: dict[str, list[str]],
) -> str | None:
    raw = urllib.parse.unquote(str(target or "")).strip()
    if not raw:
        return None

    raw = raw.split("|", 1)[0].split("#", 1)[0].strip()
    raw = raw.replace("\\", "/")
    if not raw:
        return None

    source_parent = Path(source_path).parent

    candidates = []
    if raw.lower().endswith(".md"):
        candidates.append(raw)
    else:
        candidates.append(raw + ".md")

    relative_candidate = (source_parent / candidates[0]).as_posix()
    for candidate in (relative_candidate, candidates[0]):
        normalized = _normalize_graph_path(candidate)
        if normalized.casefold() in path_map:
            return path_map[normalized.casefold()]

    stem = Path(raw).stem.casefold()
    matches = title_map.get(stem) or []
    if len(matches) == 1:
        return matches[0]
    return None


def _normalize_graph_path(value: str) -> str:
    parts = []
    for part in str(value or "").replace("\\", "/").split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def get_lucid_graph() -> dict:
    root = _root()
    markdown_files = [
        path for path in _iter_files(root)
        if path.suffix.lower() == ".md"
    ]

    nodes = []
    path_map: dict[str, str] = {}
    title_map: dict[str, list[str]] = {}

    for path in markdown_files:
        rel = _relative(path, root)
        path_map[rel.casefold()] = rel
        title_map.setdefault(path.stem.casefold(), []).append(rel)
        nodes.append({
            "id": rel,
            "title": path.stem,
            "folder": path.parent.relative_to(root).as_posix()
            if path.parent != root
            else "",
        })

    edge_set: set[tuple[str, str]] = set()
    backlinks: dict[str, int] = {node["id"]: 0 for node in nodes}
    outlinks: dict[str, int] = {node["id"]: 0 for node in nodes}

    wiki_re = re.compile(r"\[\[([^\]]+)\]\]")
    md_re = re.compile(r"\[[^\]]*\]\(([^)]+\.md(?:#[^)]+)?)\)", re.IGNORECASE)

    for path in markdown_files:
        source = _relative(path, root)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        raw_targets = [match.group(1) for match in wiki_re.finditer(text)]
        raw_targets += [match.group(1) for match in md_re.finditer(text)]

        for raw_target in raw_targets:
            target = _resolve_graph_target(
                source,
                raw_target,
                path_map,
                title_map,
            )
            if not target or target == source:
                continue
            edge = (source, target)
            if edge in edge_set:
                continue
            edge_set.add(edge)
            outlinks[source] = outlinks.get(source, 0) + 1
            backlinks[target] = backlinks.get(target, 0) + 1

    for node in nodes:
        node["backlinks"] = backlinks.get(node["id"], 0)
        node["outlinks"] = outlinks.get(node["id"], 0)
        node["degree"] = node["backlinks"] + node["outlinks"]

    nodes.sort(key=lambda item: item["title"].casefold())
    edges = [
        {"source": source, "target": target}
        for source, target in sorted(edge_set)
    ]
    return {
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
    }
