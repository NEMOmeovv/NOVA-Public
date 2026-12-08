"""Deterministic chat handling for Windows shutdown reservations.

Power commands are handled before the generic Scheduler so a phrase such as
"컴퓨터 1시간 뒤에 꺼줘" becomes a Windows shutdown timer rather than a
generic NOVA reminder/task. Cancellation also cleans up legacy Scheduler rows.
"""
from __future__ import annotations

from ..scheduler import cancel_pc_shutdown_tasks
from ..skills.pc_control import (
    cancel_windows_shutdown,
    format_shutdown_delay,
    is_shutdown_cancel_followup,
    schedule_shutdown_pc,
    shutdown_delay_from_text,
)


def handle_pc_power_chat(
    messages: list[dict],
    *,
    cancel_only: bool = False,
) -> dict | None:
    if not messages:
        return None

    latest = str(messages[-1].get("content") or "").strip()
    if not latest:
        return None

    if is_shutdown_cancel_followup(messages):
        legacy = cancel_pc_shutdown_tasks()

        windows_result = None
        windows_error = None
        try:
            windows_result = cancel_windows_shutdown()
        except Exception as exc:
            windows_error = str(exc)

        windows_cancelled = bool(
            isinstance(windows_result, dict)
            and windows_result.get("cancelled")
        )
        legacy_count = len(legacy)

        if windows_cancelled and legacy_count:
            reply = (
                f"주인님, Windows 종료 예약을 실제로 취소했고 "
                f"기존 NOVA 종료 예약 {legacy_count}개도 삭제했습니다."
            )
            ok = True
        elif windows_cancelled:
            reply = "주인님, Windows에 걸려 있던 종료 예약을 실제로 취소했습니다."
            ok = True
        elif legacy_count and windows_error:
            reply = (
                f"주인님, NOVA의 종료 예약 {legacy_count}개는 삭제했습니다. "
                f"다만 Windows 쪽 예약 취소는 확인하지 못했습니다: {windows_error}"
            )
            ok = False
        elif legacy_count:
            reply = (
                f"주인님, NOVA의 종료 예약 {legacy_count}개를 삭제했습니다. "
                "Windows 자체에는 취소할 종료 예약이 없었습니다."
            )
            ok = True
        elif windows_error:
            reply = (
                "주인님, 종료 예약 취소를 확인하지 못했습니다. "
                f"{windows_error}"
            )
            ok = False
        else:
            reply = "주인님, 현재 취소할 Windows PC 종료 예약을 찾지 못했습니다."
            ok = True

        return {
            "skill": "pc_shutdown_cancel",
            "reply": reply,
            "data": {
                "ok": ok,
                "windows": windows_result,
                "windows_error": windows_error,
                "legacy_scheduler_cancelled": [
                    {
                        "id": task.get("id"),
                        "title": task.get("title"),
                    }
                    for task in legacy
                ],
            },
        }

    if cancel_only:
        return None

    delay_seconds = shutdown_delay_from_text(latest)
    if delay_seconds is None:
        return None

    try:
        result = schedule_shutdown_pc(delay_seconds)
    except Exception as exc:
        return {
            "skill": "pc_shutdown_schedule",
            "reply": f"주인님, PC 종료 예약에 실패했습니다. {exc}",
            "data": {
                "ok": False,
                "delay_seconds": delay_seconds,
                "error": str(exc),
            },
        }

    if not result.get("scheduled"):
        return {
            "skill": "pc_shutdown_schedule",
            "reply": "주인님, Windows에서 종료 예약 성공을 확인하지 못했습니다.",
            "data": {
                **result,
                "ok": False,
                "delay_seconds": delay_seconds,
            },
        }

    return {
        "skill": "pc_shutdown_schedule",
        "reply": (
            f"주인님, Windows PC가 {format_shutdown_delay(delay_seconds)} 뒤에 "
            "종료되도록 예약했고 Windows의 성공 응답까지 확인했습니다."
        ),
        "data": {
            **result,
            "ok": True,
            "delay_seconds": delay_seconds,
        },
    }
