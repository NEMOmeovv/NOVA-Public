"""Discord 설정/제어 Controller."""

from fastapi import APIRouter, HTTPException, Request

from ..discord_config import (
    discord_status,
    save_discord_config,
    start_discord_bot,
    stop_discord_bot,
)
from ..models.schemas import DiscordConfigRequest
from ..skills.discord_notify import send_discord_notification
from .dependencies import require_user

router = APIRouter(prefix="/api/discord", tags=["discord"])


@router.get("/status")
def status(request: Request):
    require_user(request)
    return discord_status()


@router.post("/config")
def config(body: DiscordConfigRequest, request: Request):
    require_user(request)
    try:
        return save_discord_config(
            body.bot_token,
            body.owner_id,
            body.guild_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/start")
def start(request: Request):
    require_user(request)
    return start_discord_bot()


@router.post("/stop")
def stop(request: Request):
    require_user(request)
    stop_discord_bot()
    return {"ok": True}


@router.post("/test")
def test_dm(request: Request):
    require_user(request)
    try:
        return send_discord_notification(
            "NOVA Discord 연결 테스트입니다."
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
