import re
import socket
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ..bridge_state import bridge_online, enqueue, wait_result
from ..instance_config import (
    apollo_port,
    windows_broadcast,
    windows_host,
    windows_mac,
    wol_port,
)

TZ = ZoneInfo("Asia/Seoul")
MAX_SHUTDOWN_DELAY_SECONDS = 315_360_000
PC_WORDS = ("pc", "컴퓨터", "컴터", "본체", "윈도우", "windows")
SHUTDOWN_WORDS = ("꺼", "끄", "종료", "shutdown", "전원 내려")
CANCEL_WORDS = ("취소", "해제", "없애", "삭제", "지워", "중단")


def _mac_bytes(mac: str) -> bytes:
    clean = mac.replace(":", "").replace("-", "")
    if len(clean) != 12:
        raise ValueError("Invalid MAC address")
    return bytes.fromhex(clean)


def wake_pc() -> dict:
    host = windows_host()
    mac = _mac_bytes(windows_mac())
    packet = b"\xff" * 6 + mac * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (windows_broadcast(), wol_port()))
    return {"ok": True, "action": "wake_pc", "target": host}


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def shutdown_pc() -> dict:
    return _queue_bridge_action("shutdown")


def restart_pc() -> dict:
    return _queue_bridge_action("restart")


def lock_pc() -> dict:
    return _queue_bridge_action("lock")


def schedule_shutdown_pc(delay_seconds: int) -> dict:
    seconds = int(delay_seconds)
    if seconds < 1:
        raise ValueError("종료 예약 시간은 1초 이상이어야 합니다.")
    if seconds > MAX_SHUTDOWN_DELAY_SECONDS:
        raise ValueError("Windows 종료 예약 가능 범위를 초과했습니다.")

    return _queue_bridge_action_wait(
        "shutdown_schedule",
        {"delay_seconds": seconds},
        timeout=10.0,
    )


def cancel_windows_shutdown() -> dict:
    """Abort a shutdown/restart timer already registered in Windows.

    A successful bridge round-trip is required before reporting cancellation.
    Windows shutdown.exe /a returns a non-zero status when nothing is pending;
    that is reported as cancelled=False rather than a fabricated success.
    """
    result = _queue_bridge_action_wait("shutdown_cancel", timeout=10.0)
    result.setdefault("cancelled", bool(result.get("ok")))
    return result


def _queue_bridge_action(action: str, payload: dict | None = None) -> dict:
    if not bridge_online():
        raise RuntimeError("Windows Bridge is offline")
    item = enqueue(action, payload)
    return {
        "ok": True,
        "queued": True,
        "command_id": item["id"],
        "action": action,
    }


def _queue_bridge_action_wait(
    action: str,
    payload: dict | None = None,
    *,
    timeout: float = 8.0,
) -> dict:
    if not bridge_online():
        raise RuntimeError("Windows Bridge is offline")

    item = enqueue(action, payload)
    response = wait_result(item["id"], timeout=timeout)
    status = str(response.get("status") or "")
    if status != "completed":
        detail = str(response.get("error") or status or "unknown result")
        raise RuntimeError(f"Windows Bridge 명령 실패: {detail}")

    result = response.get("result")
    if not isinstance(result, dict):
        result = {}

    return {
        **result,
        "command_id": item["id"],
        "action": action,
        "bridge_status": status,
    }


def _has_pc_context(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(word in lowered for word in PC_WORDS)


def _has_shutdown_context(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(word in lowered for word in SHUTDOWN_WORDS)


def is_shutdown_cancel_text(text: str) -> bool:
    lowered = str(text or "").lower().strip()
    return (
        any(word in lowered for word in CANCEL_WORDS)
        and _has_shutdown_context(lowered)
        and (_has_pc_context(lowered) or "예약" in lowered)
    )


def recent_shutdown_context(messages: list[dict], lookback: int = 5) -> bool:
    for item in messages[-lookback:]:
        content = str(item.get("content") or "")
        if _has_pc_context(content) and _has_shutdown_context(content):
            return True
        if "pc_shutdown_schedule" in content or "Windows PC 종료 예약" in content:
            return True
    return False


def is_shutdown_cancel_followup(messages: list[dict]) -> bool:
    if not messages:
        return False
    latest = str(messages[-1].get("content") or "").lower().strip()
    if is_shutdown_cancel_text(latest):
        return True
    if not any(word in latest for word in CANCEL_WORDS):
        return False
    return recent_shutdown_context(messages[:-1])


def relative_delay_seconds_from_text(text: str) -> int | None:
    """Parse composite Korean delays such as '1시간 5분 정도 뒤'."""
    raw = str(text or "")
    match = re.search(
        r"((?:\d+\s*(?:시간|분|초)\s*){1,3})"
        r"(?:정도|쯤|가량)?\s*(?:뒤|후)(?:에)?",
        raw,
    )
    if not match:
        return None

    seconds = 0
    multipliers = {"시간": 3600, "분": 60, "초": 1}
    for amount_text, unit in re.findall(
        r"(\d+)\s*(시간|분|초)",
        match.group(1),
    ):
        seconds += int(amount_text) * multipliers[unit]
    return seconds if seconds > 0 else None


def _relative_delay_seconds(text: str) -> int | None:
    return relative_delay_seconds_from_text(text)


def _clock_target_delay(text: str, now: datetime | None = None) -> int | None:
    raw = str(text or "")
    current = now or datetime.now(TZ)
    if current.tzinfo is None:
        current = current.replace(tzinfo=TZ)
    else:
        current = current.astimezone(TZ)

    match = re.search(
        r"(?:(오전|오후)\s*)?(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?",
        raw,
    )
    if match:
        ampm, hour_text, minute_text = match.groups()
        hour = int(hour_text)
        minute = int(minute_text or 0)
        if hour > 23 or minute > 59:
            return None
        if ampm == "오전" and hour == 12:
            hour = 0
        elif ampm == "오후" and hour < 12:
            hour += 12
    else:
        match = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", raw)
        if not match:
            return None
        hour, minute = map(int, match.groups())

    target_date = current.date()
    if "내일" in raw:
        target_date = (current + timedelta(days=1)).date()

    target = datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        hour,
        minute,
        tzinfo=TZ,
    )
    if "오늘" not in raw and "내일" not in raw and target <= current:
        target += timedelta(days=1)
    if target <= current:
        return None

    return max(1, int((target - current).total_seconds()))


def shutdown_delay_from_text(
    text: str,
    *,
    now: datetime | None = None,
) -> int | None:
    raw = str(text or "")
    if not (_has_pc_context(raw) and _has_shutdown_context(raw)):
        return None
    if any(word in raw.lower() for word in CANCEL_WORDS):
        return None

    relative = _relative_delay_seconds(raw)
    if relative is not None:
        return relative

    return _clock_target_delay(raw, now=now)


def format_shutdown_delay(delay_seconds: int) -> str:
    seconds = int(delay_seconds)
    if seconds % 3600 == 0:
        return f"{seconds // 3600}시간"
    if seconds >= 3600:
        hours, rem = divmod(seconds, 3600)
        minutes = rem // 60
        return f"{hours}시간 {minutes}분" if minutes else f"{hours}시간"
    if seconds % 60 == 0:
        return f"{seconds // 60}분"
    if seconds >= 60:
        minutes, rem = divmod(seconds, 60)
        return f"{minutes}분 {rem}초"
    return f"{seconds}초"


def wait_pc_online(
    *,
    timeout_seconds: int = 180,
    poll_seconds: float = 2.0,
) -> dict:
    """Wait until Apollo or the Windows Bridge reports the PC reachable."""
    timeout = max(5, min(int(timeout_seconds), 600))
    poll = max(0.5, min(float(poll_seconds), 10.0))
    deadline = time.monotonic() + timeout
    last_status = None

    while time.monotonic() < deadline:
        last_status = get_pc_status()
        if bool(last_status.get("pc_reachable")):
            return {
                "ok": True,
                "online": True,
                "status": last_status,
            }
        time.sleep(poll)

    raise RuntimeError(
        "PC 전원 켜기 후 온라인 상태를 확인하지 못했습니다. "
        f"마지막 상태: {last_status}"
    )


def wait_pc_offline(
    *,
    timeout_seconds: int = 180,
    poll_seconds: float = 2.0,
) -> dict:
    """Wait until both Apollo and the Windows Bridge stop responding.

    Two consecutive offline observations are required so a transient network
    miss cannot be mistaken for a completed shutdown.
    """
    timeout = max(5, min(int(timeout_seconds), 600))
    poll = max(0.5, min(float(poll_seconds), 10.0))
    deadline = time.monotonic() + timeout
    consecutive_offline = 0
    last_status = None

    while time.monotonic() < deadline:
        last_status = get_pc_status()
        if not bool(last_status.get("pc_reachable")):
            consecutive_offline += 1
            if consecutive_offline >= 2:
                return {
                    "ok": True,
                    "offline": True,
                    "status": last_status,
                }
        else:
            consecutive_offline = 0
        time.sleep(poll)

    raise RuntimeError(
        "PC 종료 명령 후 오프라인 상태를 확인하지 못했습니다. "
        f"마지막 상태: {last_status}"
    )


def get_pc_status() -> dict:
    host = windows_host()
    apollo_online = bool(host) and _port_open(host, apollo_port())
    bridge = bridge_online()
    return {
        "pc_ip": host,
        "apollo_online": apollo_online,
        "bridge_online": bridge,
        "pc_reachable": apollo_online or bridge,
    }
