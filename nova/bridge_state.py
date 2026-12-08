import hmac
import time
import uuid
from collections import deque
from pathlib import Path
from threading import Condition, Lock

TOKEN_PATH = Path(__file__).resolve().parents[1] / ".secrets" / "windows_bridge_token"
_lock = Lock()
_result_condition = Condition(_lock)
_queue = deque()
_lucid_queue = deque()
_atlas_queue = deque()
_results: dict[str, dict] = {}
_last_seen = 0.0
_atlas_last_seen = 0.0
_last_result = None


def _token() -> str:
    return TOKEN_PATH.read_text(encoding="utf-8").strip()


def authorized(header: str | None) -> bool:
    if not header:
        return False
    return hmac.compare_digest(header, "Bearer " + _token())


def heartbeat() -> None:
    global _last_seen
    with _lock:
        _last_seen = time.monotonic()


def bridge_online(max_age: float = 6.0) -> bool:
    with _lock:
        return (time.monotonic() - _last_seen) <= max_age


def enqueue(action: str, payload: dict | None = None) -> dict:
    is_atlas = action.startswith("atlas_")
    item = {
        "id": ("atlas_" if is_atlas else "") + uuid.uuid4().hex,
        "action": action,
        "payload": payload or {},
    }
    with _lock:
        if is_atlas:
            _atlas_queue.append(item)
        elif action.startswith("lucid_") or action in {"restart", "lock"}:
            _lucid_queue.append(item)
        else:
            _queue.append(item)
    return item


def poll(client: str | None = None) -> dict | None:
    global _atlas_last_seen
    if client != "atlas-v1":
        heartbeat()
    with _lock:
        if client == "atlas-v1":
            _atlas_last_seen = time.monotonic()
            return _atlas_queue.popleft() if _atlas_queue else None
        if client == "lucid-v1" and _lucid_queue:
            return _lucid_queue.popleft()
        if not _queue:
            return None
        return _queue.popleft()


def record_result(payload: dict) -> None:
    global _last_result
    command_id = str(payload.get("id", "")).strip()
    if not command_id.startswith("atlas_"):
        heartbeat()
    with _result_condition:
        if not command_id.startswith("atlas_"):
            _last_result = payload
        if command_id:
            _results[command_id] = payload
        _result_condition.notify_all()


def wait_result(command_id: str, timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + max(0.1, timeout)
    with _result_condition:
        while True:
            result = _results.pop(command_id, None)
            if result is not None:
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Windows Bridge response timeout")
            _result_condition.wait(timeout=remaining)


def atlas_status() -> dict:
    with _lock:
        return {
            "online": bool(_atlas_last_seen) and (time.monotonic() - _atlas_last_seen) <= 10.0,
            "queued": len(_atlas_queue),
        }


def get_atlas_result(command_id: str) -> dict | None:
    if not command_id.startswith("atlas_"):
        return None
    with _lock:
        return _results.get(command_id)


def status() -> dict:
    with _lock:
        return {
            "online": (time.monotonic() - _last_seen) <= 6.0,
            "queued": len(_queue),
            "lucid_queued": len(_lucid_queue),
            "atlas_queued": len(_atlas_queue),
            "last_result": _last_result,
        }
