"""Native Git synchronization for the Raspberry Pi LUCID mirror.

The Pi uses the local Vault as a Git worktree with metadata stored outside the
Vault under NOVA data. Network synchronization is handled by native git
fetch/commit/push rather than per-file GitHub Contents/Tree API operations.

User-facing semantics remain familiar:
- Sync: compare local/remote against the last known file state and resolve.
- Upload: mirror the current local Vault to GitHub in one commit.
- Pull: explicitly force the GitHub Vault state onto the local Vault.
- Full-Vault compare/upload/force-pull remains manual.

NOVA conversation logs may auto-commit only the paths NOVA owns. Periodic
background refresh uses safe pull semantics and refuses to overwrite unsynced
local work.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from .lucid_service import LucidError, _root
from ..instance_config import (
    lucid_github_branch,
    lucid_github_owner,
    lucid_github_repo,
)

ROOT = Path(__file__).resolve().parents[2]
TOKEN_FILE = ROOT / ".secrets" / "lucid_github_token"
STATE_FILE = ROOT / "data" / "lucid_sync_state.json"

GITHUB_OWNER = lucid_github_owner()
GITHUB_REPO = lucid_github_repo()
GITHUB_BRANCH = lucid_github_branch()


NATIVE_GIT_DIR = ROOT / "data" / "lucid-native-git"
NATIVE_GIT_REMOTE = (
    f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}.git"
)


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C.UTF-8")
    return env


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    input_bytes: bytes | None = None,
    timeout: int = 120,
    check: bool = True,
) -> subprocess.CompletedProcess:
    root = _root()
    command = ["git", "-C", str(cwd or root), *args]
    try:
        result = subprocess.run(
            command,
            input=input_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LucidSyncError(f"Git 실행 실패: {exc}") from exc

    if check and result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        if not detail:
            detail = result.stdout.decode("utf-8", errors="replace").strip()
        raise LucidSyncError(
            "Git 명령 실패"
            + (f": {detail[:900]}" if detail else "")
        )
    return result


def _git_text(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 120,
    check: bool = True,
) -> str:
    return _run_git(
        args,
        cwd=cwd,
        timeout=timeout,
        check=check,
    ).stdout.decode("utf-8", errors="replace").strip()


def _native_repo_ready() -> bool:
    root = _root()
    marker = root / ".git"
    return marker.exists() and NATIVE_GIT_DIR.exists()


def _ensure_native_repo(*, fetch: bool = True) -> Path:
    """Use the Vault as a Git worktree while keeping metadata outside the Vault."""
    root = _root()
    root.mkdir(parents=True, exist_ok=True)
    NATIVE_GIT_DIR.parent.mkdir(parents=True, exist_ok=True)

    if not _native_repo_ready():
        marker = root / ".git"
        if marker.exists():
            raise LucidSyncError(
                "LUCID Vault에 기존 Git 메타데이터가 있어 자동 초기화를 중단했습니다."
            )

        result = subprocess.run(
            [
                "git",
                "init",
                "--separate-git-dir",
                str(NATIVE_GIT_DIR),
                str(root),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_git_env(),
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise LucidSyncError(
                f"LUCID native Git 초기화 실패: {detail[:900]}"
            )

        _run_git(["config", "user.name", "NOVA LUCID Sync"])
        _run_git(["config", "user.email", "nova@localhost"])
        _run_git(["config", "core.autocrlf", "false"])

        try:
            _run_git(["remote", "add", "origin", NATIVE_GIT_REMOTE])
        except LucidSyncError:
            _run_git(["remote", "set-url", "origin", NATIVE_GIT_REMOTE])

        if fetch:
            _fetch_native_remote()
        else:
            return root

        _run_git(["symbolic-ref", "HEAD", f"refs/heads/{GITHUB_BRANCH}"])
        _run_git(["reset", "--mixed", f"origin/{GITHUB_BRANCH}"])
        _write_native_excludes()
        return root

    current_remote = _git_text(
        ["remote", "get-url", "origin"],
        check=False,
    )
    if current_remote != NATIVE_GIT_REMOTE:
        if current_remote:
            _run_git(["remote", "set-url", "origin", NATIVE_GIT_REMOTE])
        else:
            _run_git(["remote", "add", "origin", NATIVE_GIT_REMOTE])

    _write_native_excludes()
    if fetch:
        _fetch_native_remote()
    return root


def _write_native_excludes() -> None:
    if not _native_repo_ready():
        return
    exclude_path = Path(_git_text(["rev-parse", "--git-path", "info/exclude"]))
    if not exclude_path.is_absolute():
        exclude_path = (_root() / exclude_path).resolve()
    exclude_path.parent.mkdir(parents=True, exist_ok=True)

    wanted = [
        ".obsidian/",
        "_lucid/recovery/",
        "_lucid/pdf/importtemp/",
        "**/.secrets/",
        ".env",
        ".env.*",
        "*.pem",
        "*.key",
        ".gitignore",
    ]
    existing = (
        exclude_path.read_text(encoding="utf-8", errors="replace")
        if exclude_path.exists()
        else ""
    )
    additions = [
        item for item in wanted
        if item not in {line.strip() for line in existing.splitlines()}
    ]
    if additions:
        with exclude_path.open("a", encoding="utf-8") as handle:
            if existing and not existing.endswith("\n"):
                handle.write("\n")
            handle.write("\n# NOVA LUCID native sync exclusions\n")
            for item in additions:
                handle.write(item + "\n")


def _fetch_native_remote() -> str:
    _run_git(
        [
            "fetch",
            "--quiet",
            "--prune",
            "origin",
            f"+refs/heads/{GITHUB_BRANCH}:refs/remotes/origin/{GITHUB_BRANCH}",
        ],
        timeout=120,
    )
    head = _git_text(["rev-parse", f"origin/{GITHUB_BRANCH}"])
    if not head:
        raise LucidSyncError("LUCID 원격 브랜치 HEAD를 확인하지 못했습니다.")
    return head


def _stage_native_paths(paths: list[str]) -> None:
    normalized = sorted({
        _normalize_path(path)
        for path in paths
        if _normalize_path(path)
    })
    if not normalized:
        return
    payload = b"".join(
        path.encode("utf-8") + b"\0"
        for path in normalized
    )
    _run_git(
        [
            "add",
            "-A",
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
        ],
        input_bytes=payload,
    )


def _native_head() -> str:
    return _git_text(["rev-parse", "HEAD"], check=False)


def _align_native_index_to_remote(remote_head: str) -> None:
    """Move the local baseline to remote while preserving the Vault working tree."""
    local_head = _native_head()
    if local_head and local_head != remote_head:
        ahead = _run_git(
            ["merge-base", "--is-ancestor", remote_head, local_head],
            check=False,
        ).returncode == 0
        behind = _run_git(
            ["merge-base", "--is-ancestor", local_head, remote_head],
            check=False,
        ).returncode == 0

        if ahead and not behind:
            try:
                _run_git(
                    ["push", "origin", f"HEAD:refs/heads/{GITHUB_BRANCH}"],
                    timeout=120,
                )
                remote_head = _fetch_native_remote()
            except LucidSyncError as exc:
                raise LucidSyncError(
                    "이전 LUCID native Git 커밋이 아직 원격에 반영되지 않았습니다. "
                    "먼저 Git 인증/Push 상태를 확인하십시오."
                ) from exc
        elif not behind:
            raise LucidSyncError(
                "LUCID 로컬 Git 이력과 원격 이력이 분기되었습니다. 자동 동기화를 중단했습니다."
            )

    _run_git(["reset", "--mixed", remote_head])

_SYNC_LOCK = threading.Lock()
_TEXT_EXTENSIONS = {
    ".md", ".txt", ".json", ".base", ".canvas", ".svg", ".css", ".js",
    ".inklayer", ".lucid-drawing",
}
_PREVIEW_LIMIT = 80_000


class LucidSyncError(RuntimeError):
    pass


def _token() -> str:
    env = os.getenv("LUCID_GITHUB_TOKEN", "").strip()
    if env:
        return env
    if TOKEN_FILE.is_file():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    return ""


def _normalize_path(value: str) -> str:
    return str(value or "").replace("\\", "/").lstrip("/")


def _should_sync_path(path: str) -> bool:
    path = _normalize_path(path)
    if not path:
        return False

    lower = path.lower()
    parts = [part for part in lower.split("/") if part]
    name = parts[-1] if parts else lower

    if lower == ".gitignore":
        return False
    if lower == ".obsidian" or lower.startswith(".obsidian/"):
        return False
    if lower == ".git" or lower.startswith(".git/"):
        return False
    if lower == "_lucid/recovery" or lower.startswith("_lucid/recovery/"):
        return False
    if lower == "_lucid/pdf/importtemp" or lower.startswith("_lucid/pdf/importtemp/"):
        return False
    if ".secrets" in parts:
        return False
    if name == ".env" or name.startswith(".env."):
        return False
    if name.endswith(".pem") or name.endswith(".key"):
        return False
    return True


def _safe_local_path(root: Path, relative: str) -> Path:
    relative = _normalize_path(relative)
    candidate = Path(relative)
    if not relative or candidate.is_absolute() or ".." in candidate.parts:
        raise LucidSyncError(f"안전하지 않은 LUCID 경로입니다: {relative}")
    full = (root / candidate).resolve()
    try:
        full.relative_to(root.resolve())
    except ValueError as exc:
        raise LucidSyncError(f"LUCID Vault 밖의 경로입니다: {relative}") from exc
    return full


def _git_blob_sha(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("utf-8")
    return hashlib.sha1(header + data).hexdigest()


def _request(endpoint: str, *, method: str = "GET", body: dict | None = None) -> Any:
    token = _token()
    if not token:
        raise LucidSyncError("GitHub Token이 설정되지 않았습니다.")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "NOVA-LUCID-Sync",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        "https://api.github.com" + endpoint,
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            payload = json.loads(exc.read().decode("utf-8", errors="replace"))
            detail = str(payload.get("message") or "")
        except Exception:
            detail = ""
        suffix = f": {detail}" if detail else ""
        raise LucidSyncError(f"GitHub API 오류 HTTP {exc.code}{suffix}") from exc
    except urllib.error.URLError as exc:
        raise LucidSyncError(f"GitHub 연결 실패: {exc.reason}") from exc

    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise LucidSyncError("GitHub 응답 JSON을 해석할 수 없습니다.") from exc


def _repo_endpoint(suffix: str = "") -> str:
    owner = urllib.parse.quote(GITHUB_OWNER, safe="")
    repo = urllib.parse.quote(GITHUB_REPO, safe="")
    return f"/repos/{owner}/{repo}{suffix}"


def _read_state() -> dict:
    if not STATE_FILE.is_file():
        return {}
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(data: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATE_FILE)


def _update_state(
    *,
    ok: bool,
    summary: dict,
    remote_head: str | None = None,
    base_files: dict[str, str] | None = None,
    error: str | None = None,
) -> None:
    state = _read_state()
    state.update({
        "last_sync_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "last_sync_ok": ok,
        "last_summary": summary,
        "last_error": error,
    })
    if remote_head is not None:
        state["base_head"] = remote_head
    if base_files is not None:
        state["base_files"] = base_files
    _write_state(state)


def get_lucid_sync_status() -> dict:
    state = _read_state()
    return {
        "token_configured": bool(_token()),
        "native_git": True,
        "git_repo_ready": _native_repo_ready(),
        "owner": GITHUB_OWNER,
        "repo": GITHUB_REPO,
        "branch": GITHUB_BRANCH,
        "mode": "native_git",
        "auto_sync": False,
        "last_sync_at": state.get("last_sync_at"),
        "last_sync_ok": state.get("last_sync_ok"),
        "last_summary": state.get("last_summary"),
        "last_error": state.get("last_error"),
        "base_head": state.get("base_head"),
    }


def save_lucid_github_token(token: str) -> dict:
    value = str(token or "").strip()
    if len(value) < 20:
        raise ValueError("GitHub Token 형식이 올바르지 않습니다.")

    old = os.getenv("LUCID_GITHUB_TOKEN")
    os.environ["LUCID_GITHUB_TOKEN"] = value
    try:
        repo = _request(_repo_endpoint())
        permissions = repo.get("permissions") or {}
        if repo.get("full_name", "").casefold() != f"{GITHUB_OWNER}/{GITHUB_REPO}".casefold():
            raise LucidSyncError("설정된 LUCID 저장소를 확인하지 못했습니다.")
        if permissions and not (
            permissions.get("push")
            or permissions.get("maintain")
            or permissions.get("admin")
        ):
            raise LucidSyncError("LUCID 동기화에는 저장소 Contents 쓰기 권한이 필요합니다.")
    finally:
        if old is None:
            os.environ.pop("LUCID_GITHUB_TOKEN", None)
        else:
            os.environ["LUCID_GITHUB_TOKEN"] = old

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(value + "\n", encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
    return get_lucid_sync_status()


def clear_lucid_github_token() -> dict:
    TOKEN_FILE.unlink(missing_ok=True)
    return get_lucid_sync_status()


def test_lucid_github_connection() -> dict:
    _ensure_native_repo(fetch=True)
    head = _git_text(["rev-parse", f"origin/{GITHUB_BRANCH}"])
    return {
        **get_lucid_sync_status(),
        "ok": True,
        "git_repo_ready": True,
        "remote_head": head,
        "message": (
            f"Native Git 연결 정상 · "
            f"{GITHUB_OWNER}/{GITHUB_REPO} · {GITHUB_BRANCH}"
        ),
    }



def _remote_snapshot(*, fetch: bool = True) -> dict:
    _ensure_native_repo(fetch=fetch)
    head_sha = _git_text(["rev-parse", f"origin/{GITHUB_BRANCH}"])
    if not head_sha:
        raise LucidSyncError("GitHub 브랜치 HEAD를 확인하지 못했습니다.")

    tree_sha = _git_text(["rev-parse", f"{head_sha}^{{tree}}"])
    raw = _run_git(
        ["ls-tree", "-r", "-l", "-z", head_sha],
        timeout=60,
    ).stdout

    files: dict[str, dict] = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        try:
            meta_raw, path_raw = record.split(b"\t", 1)
            meta = meta_raw.decode("utf-8", errors="replace").split()
            if len(meta) < 4 or meta[1] != "blob":
                continue
            path = _normalize_path(
                path_raw.decode("utf-8", errors="surrogateescape")
            )
            if not _should_sync_path(path):
                continue
            size_text = meta[3]
            files[path] = {
                "sha": meta[2],
                "size": int(size_text) if size_text.isdigit() else 0,
            }
        except (ValueError, IndexError):
            continue

    return {
        "head": head_sha,
        "tree": tree_sha,
        "files": files,
    }


def _remote_blob(sha: str) -> bytes:
    if not _native_repo_ready():
        _ensure_native_repo(fetch=True)
    result = _run_git(
        ["cat-file", "blob", str(sha)],
        timeout=60,
    )
    return bytes(result.stdout)


def _iter_local_sync_files(root: Path):
    for current_root, dirs, files in os.walk(root):
        current = Path(current_root)
        rel_dir = current.relative_to(root).as_posix()
        dirs[:] = [
            name for name in dirs
            if _should_sync_path(
                (Path(rel_dir) / name).as_posix() if rel_dir != "." else name
            )
        ]
        for name in files:
            path = current / name
            rel = path.relative_to(root).as_posix()
            if _should_sync_path(rel):
                yield rel, path


def _local_snapshot(root: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for rel, path in _iter_local_sync_files(root):
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise LucidSyncError(f"로컬 파일을 읽지 못했습니다: {rel}: {exc}") from exc
        result[rel] = {
            "sha": _git_blob_sha(data),
            "size": len(data),
            "path": path,
        }
    return result


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=".nova-sync-",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


def _remove_empty_dirs(root: Path) -> None:
    for current_root, _, _ in os.walk(root, topdown=False):
        current = Path(current_root)
        if current == root:
            continue
        rel = current.relative_to(root).as_posix()
        if not _should_sync_path(rel):
            continue
        try:
            if not any(current.iterdir()):
                current.rmdir()
        except OSError:
            pass


def _preview(data: bytes | None, path: str) -> str | None:
    if data is None:
        return None
    if Path(path).suffix.lower() not in _TEXT_EXTENSIONS:
        return None
    if len(data) > _PREVIEW_LIMIT:
        return None
    try:
        return data.decode("utf-8", errors="replace")
    except Exception:
        return None


def _comparison_status(
    local_sha: str | None,
    remote_sha: str | None,
    base_sha: str | None,
) -> tuple[str, str | None]:
    if local_sha and remote_sha:
        if local_sha == remote_sha:
            return "unchanged", None
        if not base_sha:
            return "conflict", None
        local_changed = local_sha != base_sha
        remote_changed = remote_sha != base_sha
        if local_changed and remote_changed:
            return "conflict", None
        if local_changed:
            return "local-newer", "local"
        if remote_changed:
            return "remote-newer", "remote"
        return "conflict", None

    if local_sha and not remote_sha:
        if not base_sha:
            return "local-new", "local"
        if local_sha == base_sha:
            return "remote-deleted", "remote"
        return "conflict", None

    if remote_sha and not local_sha:
        if not base_sha:
            return "remote-new", "remote"
        if remote_sha == base_sha:
            return "local-deleted", "local"
        return "conflict", None

    return "unchanged", None


def _build_comparison(*, include_previews: bool = True) -> dict:
    root = _root()
    remote = _remote_snapshot()
    local = _local_snapshot(root)
    state = _read_state()
    base_files = state.get("base_files") or {}
    if not isinstance(base_files, dict):
        base_files = {}

    changes = []
    counts: dict[str, int] = {}
    safe_equal_base = dict(base_files)

    for path in sorted(set(local) | set(remote["files"])):
        local_item = local.get(path)
        remote_item = remote["files"].get(path)
        local_sha = str(local_item.get("sha") or "") if local_item else None
        remote_sha = str(remote_item.get("sha") or "") if remote_item else None
        base_sha = str(base_files.get(path) or "") or None

        status, default_choice = _comparison_status(local_sha, remote_sha, base_sha)
        counts[status] = counts.get(status, 0) + 1

        if status == "unchanged":
            if local_sha:
                safe_equal_base[path] = local_sha
            continue

        local_bytes = None
        remote_bytes = None
        if include_previews:
            if local_item and local_item["size"] <= _PREVIEW_LIMIT:
                try:
                    local_bytes = local_item["path"].read_bytes()
                except OSError:
                    local_bytes = None
            if remote_item and remote_item["size"] <= _PREVIEW_LIMIT:
                try:
                    remote_bytes = _remote_blob(remote_item["sha"])
                except LucidSyncError:
                    remote_bytes = None

        changes.append({
            "path": path,
            "status": status,
            "default_choice": default_choice,
            "local": {
                "exists": bool(local_item),
                "sha": local_sha,
                "size": int(local_item.get("size") or 0) if local_item else 0,
                "preview": _preview(local_bytes, path),
            },
            "remote": {
                "exists": bool(remote_item),
                "sha": remote_sha,
                "size": int(remote_item.get("size") or 0) if remote_item else 0,
                "preview": _preview(remote_bytes, path),
            },
            "base_sha": base_sha,
        })

    # Files already identical are a safe baseline even before the first manual sync.
    state["base_head"] = remote["head"]
    state["base_files"] = safe_equal_base
    _write_state(state)

    return {
        "ok": True,
        "remote_head": remote["head"],
        "changes": changes,
        "changed_count": len(changes),
        "counts": counts,
        "message": (
            "변경 사항이 없습니다."
            if not changes
            else f"로컬/원격 차이 {len(changes)}개를 확인했습니다."
        ),
    }


def compare_lucid() -> dict:
    return _build_comparison(include_previews=True)


def local_paths_different_from_remote(prefix: str) -> list[str]:
    """List local files under prefix whose content differs from remote."""
    normalized_prefix = _normalize_path(prefix).rstrip("/") + "/"
    root = _root()
    remote = _remote_snapshot()
    local = _local_snapshot(root)

    changed = []
    for path, local_item in local.items():
        if not path.startswith(normalized_prefix):
            continue
        remote_item = remote["files"].get(path)
        remote_sha = remote_item["sha"] if remote_item else None
        if local_item["sha"] != remote_sha:
            changed.append(path)
    return sorted(changed)


def _commit_remote_changes(
    changes: dict[str, bytes | None],
    *,
    message: str,
    expected_head: str | None = None,
) -> str:
    """Commit selected Vault paths with native Git and push once."""
    _ensure_native_repo(fetch=True)
    remote_head = _git_text(["rev-parse", f"origin/{GITHUB_BRANCH}"])
    if expected_head and remote_head != expected_head:
        raise LucidSyncError(
            "원격 저장소가 비교 이후 변경되었습니다. 다시 비교하십시오."
        )
    if not changes:
        return remote_head

    normalized_changes: dict[str, bytes | None] = {}
    for path, data in changes.items():
        normalized = _normalize_path(path)
        if not _should_sync_path(normalized):
            raise LucidSyncError(f"동기화할 수 없는 경로입니다: {normalized}")
        normalized_changes[normalized] = data

    _align_native_index_to_remote(remote_head)
    root = _root()
    for path, data in sorted(normalized_changes.items()):
        target = _safe_local_path(root, path)
        if data is None:
            target.unlink(missing_ok=True)
        else:
            _atomic_write(target, data)

    _stage_native_paths(list(normalized_changes))
    staged = _run_git(["diff", "--cached", "--quiet"], check=False)
    if staged.returncode == 0:
        return remote_head
    if staged.returncode != 1:
        raise LucidSyncError("LUCID Git staged diff를 확인하지 못했습니다.")

    _run_git(["commit", "--no-gpg-sign", "-m", str(message)[:500]], timeout=60)
    try:
        _run_git(
            ["push", "origin", f"HEAD:refs/heads/{GITHUB_BRANCH}"],
            timeout=120,
        )
    except LucidSyncError as exc:
        raise LucidSyncError(
            "LUCID native Git commit은 생성했지만 Push에 실패했습니다. "
            "로컬 커밋은 보존되었습니다."
        ) from exc

    return _fetch_native_remote()


def _refresh_baseline(summary: dict, *, error: str | None = None) -> None:
    root = _root()
    remote = _remote_snapshot()
    local = _local_snapshot(root)
    base = {
        path: item["sha"]
        for path, item in local.items()
        if path in remote["files"] and remote["files"][path]["sha"] == item["sha"]
    }
    _update_state(
        ok=not bool(error),
        summary=summary,
        remote_head=remote["head"],
        base_files=base,
        error=error,
    )


def push_entire_vault(message: str | None = None) -> dict:
    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        remote = _remote_snapshot()
        local = _local_snapshot(root)
        changes: dict[str, bytes | None] = {}

        for path, item in local.items():
            remote_item = remote["files"].get(path)
            if remote_item and remote_item["sha"] == item["sha"]:
                continue
            changes[path] = item["path"].read_bytes()

        for path in remote["files"]:
            if path not in local:
                changes[path] = None

        commit_message = message or "LUCID Upload: mirror Vault from NOVA"
        new_head = _commit_remote_changes(
            changes,
            message=commit_message,
            expected_head=remote["head"],
        )
        summary = {
            "mode": "upload",
            "changed": len(changes),
            "commit": new_head,
            "message": (
                "전체 업로드 완료"
                if changes
                else "업로드할 변경 사항이 없습니다."
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()


def force_pull_entire_vault() -> dict:
    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        remote = _remote_snapshot()
        local = _local_snapshot(root)
        pulled = 0
        deleted = 0
        unchanged = 0

        for path, item in list(local.items()):
            remote_item = remote["files"].get(path)
            if remote_item:
                continue
            item["path"].unlink(missing_ok=True)
            deleted += 1

        for path, remote_item in remote["files"].items():
            target = _safe_local_path(root, path)
            local_item = local.get(path)
            if local_item and local_item["sha"] == remote_item["sha"]:
                unchanged += 1
                continue
            _atomic_write(target, _remote_blob(remote_item["sha"]))
            pulled += 1

        _remove_empty_dirs(root)
        summary = {
            "mode": "pull",
            "pulled": pulled,
            "deleted": deleted,
            "unchanged": unchanged,
            "message": (
                f"전체 가져오기 완료 · 변경 {pulled} · 삭제 {deleted} · 유지 {unchanged}"
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()




def safe_pull_remote_changes() -> dict:
    """Apply only remote-only changes; never overwrite unsynced local work."""
    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        comparison = _build_comparison(include_previews=False)

        blocking_statuses = {
            "local-new",
            "local-newer",
            "local-deleted",
            "conflict",
        }
        blockers = [
            item for item in comparison["changes"]
            if item.get("status") in blocking_statuses
        ]
        if blockers:
            summary = {
                "mode": "safe-pull",
                "skipped": True,
                "local_changes": len(blockers),
                "message": (
                    "로컬 변경이 있어 자동 Pull을 건너뛰었습니다. "
                    f"수동 동기화가 필요한 항목 {len(blockers)}개"
                ),
            }
            _update_state(
                ok=True,
                summary=summary,
                remote_head=comparison["remote_head"],
            )
            return {"ok": True, **summary}

        remote = _remote_snapshot(fetch=False)
        local = _local_snapshot(root)
        pulled = 0
        deleted = 0

        for item in comparison["changes"]:
            path = item["path"]
            status = item["status"]
            target = _safe_local_path(root, path)
            if status == "remote-deleted":
                target.unlink(missing_ok=True)
                deleted += 1
                continue
            if status not in {"remote-new", "remote-newer"}:
                continue

            remote_item = remote["files"].get(path)
            if remote_item:
                _atomic_write(target, _remote_blob(remote_item["sha"]))
                pulled += 1

        _remove_empty_dirs(root)
        summary = {
            "mode": "safe-pull",
            "skipped": False,
            "pulled": pulled,
            "deleted": deleted,
            "message": (
                f"안전 Pull 완료 · 변경 {pulled} · 삭제 {deleted}"
                if pulled or deleted
                else "가져올 원격 변경이 없습니다."
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()


def apply_lucid_sync(
    *,
    expected_head: str,
    resolutions: list[dict],
) -> dict:
    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        comparison = _build_comparison(include_previews=False)
        if comparison["remote_head"] != expected_head:
            raise LucidSyncError("원격 저장소가 비교 이후 변경되었습니다. 다시 비교하십시오.")

        available = {item["path"]: item for item in comparison["changes"]}
        remote = _remote_snapshot(fetch=False)
        local = _local_snapshot(root)

        remote_changes: dict[str, bytes | None] = {}
        local_writes: dict[str, bytes | None] = {}
        applied = []
        unresolved = []

        supplied = {
            _normalize_path(item.get("path") or ""): item
            for item in resolutions
            if isinstance(item, dict)
        }

        for path, change in available.items():
            resolution = supplied.get(path)
            if not resolution:
                unresolved.append(path)
                continue

            choice = str(resolution.get("choice") or "").strip().lower()
            if choice not in {"local", "remote", "merged"}:
                unresolved.append(path)
                continue

            if choice == "local":
                item = local.get(path)
                remote_changes[path] = item["path"].read_bytes() if item else None
                applied.append({"path": path, "choice": "local"})
                continue

            if choice == "remote":
                remote_item = remote["files"].get(path)
                local_writes[path] = (
                    _remote_blob(remote_item["sha"]) if remote_item else None
                )
                applied.append({"path": path, "choice": "remote"})
                continue

            if choice == "merged":
                if Path(path).suffix.lower() not in _TEXT_EXTENSIONS:
                    raise LucidSyncError(f"텍스트가 아닌 파일은 직접 병합할 수 없습니다: {path}")
                merged = str(resolution.get("content") or "")
                data = merged.encode("utf-8")
                remote_changes[path] = data
                local_writes[path] = data
                applied.append({"path": path, "choice": "merged"})

        new_head = _commit_remote_changes(
            remote_changes,
            message="LUCID Sync: resolve local/remote changes in NOVA web",
            expected_head=expected_head,
        )

        for path, data in local_writes.items():
            target = _safe_local_path(root, path)
            if data is None:
                target.unlink(missing_ok=True)
            else:
                _atomic_write(target, data)

        _remove_empty_dirs(root)
        summary = {
            "mode": "sync",
            "applied": len(applied),
            "unresolved": len(unresolved),
            "remaining": unresolved,
            "commit": new_head,
            "message": (
                f"동기화 적용 완료 · 처리 {len(applied)}"
                + (f" · 미해결 {len(unresolved)}" if unresolved else "")
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()


def commit_lucid_paths(
    paths: list[str],
    *,
    message: str,
) -> dict:
    """Commit only NOVA-finished paths without overwriting a remote edit."""
    normalized = sorted({_normalize_path(path) for path in paths if _normalize_path(path)})
    if not normalized:
        return {"ok": True, "changed": 0, "message": "커밋할 LUCID 변경이 없습니다."}

    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        remote = _remote_snapshot()
        local = _local_snapshot(root)
        state = _read_state()
        base_files = state.get("base_files") or {}
        if not isinstance(base_files, dict):
            base_files = {}

        changes: dict[str, bytes | None] = {}
        for path in normalized:
            if not _should_sync_path(path):
                raise LucidSyncError(f"동기화할 수 없는 경로입니다: {path}")

            local_item = local.get(path)
            remote_item = remote["files"].get(path)
            local_sha = local_item["sha"] if local_item else None
            remote_sha = remote_item["sha"] if remote_item else None
            base_sha = str(base_files.get(path) or "") or None

            if local_sha == remote_sha:
                continue

            # New local path is safe. Existing path must not have moved remotely
            # since the last baseline.
            if remote_item:
                if not base_sha:
                    raise LucidSyncError(
                        f"원격에 이미 다른 파일이 있어 자동 커밋을 중단했습니다: {path}"
                    )
                if remote_sha != base_sha:
                    raise LucidSyncError(
                        f"원격 파일이 다른 기기에서 변경되어 자동 커밋을 중단했습니다: {path}"
                    )

            changes[path] = local_item["path"].read_bytes() if local_item else None

        head = _commit_remote_changes(
            changes,
            message=message,
            expected_head=remote["head"],
        )
        summary = {
            "mode": "nova-commit",
            "changed": len(changes),
            "commit": head,
            "paths": normalized,
            "message": (
                f"NOVA 변경 {len(changes)}개를 커밋했습니다."
                if changes
                else "원격과 동일하여 새 커밋이 필요하지 않습니다."
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()


# Compatibility for the earlier single "sync" endpoint.
def force_sync_lucid() -> dict:
    return force_pull_entire_vault()


def commit_local_changes(*, message: str = "NOVA: commit local LUCID changes") -> dict:
    """Commit safe local modifications without propagating local deletions."""
    if not _SYNC_LOCK.acquire(blocking=False):
        raise LucidSyncError("LUCID 동기화가 이미 실행 중입니다.")
    try:
        root = _root()
        remote = _remote_snapshot()
        local = _local_snapshot(root)
        state = _read_state()
        base_files = state.get("base_files") or {}
        if not isinstance(base_files, dict):
            base_files = {}

        changes: dict[str, bytes | None] = {}
        conflicts = []

        for path, local_item in local.items():
            remote_item = remote["files"].get(path)
            local_sha = local_item["sha"]
            remote_sha = remote_item["sha"] if remote_item else None
            base_sha = str(base_files.get(path) or "") or None

            if local_sha == remote_sha:
                continue

            if remote_item:
                if not base_sha:
                    conflicts.append(path)
                    continue
                if remote_sha != base_sha:
                    conflicts.append(path)
                    continue

            changes[path] = local_item["path"].read_bytes()

        if conflicts:
            raise LucidSyncError(
                "원격 변경과 충돌 가능성이 있어 커밋을 중단했습니다: "
                + ", ".join(conflicts[:8])
            )

        head = _commit_remote_changes(
            changes,
            message=message,
            expected_head=remote["head"],
        )
        summary = {
            "mode": "nova-commit-local",
            "changed": len(changes),
            "commit": head,
            "message": (
                f"로컬 변경 {len(changes)}개를 커밋했습니다."
                if changes
                else "커밋할 로컬 변경이 없습니다."
            ),
        }
        _refresh_baseline(summary)
        return {"ok": True, **summary}
    finally:
        _SYNC_LOCK.release()
