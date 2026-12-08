"""Windows Bridge 전용 Controller.

브리지 인증은 웹 로그인 쿠키가 아니라 별도 Authorization 토큰을 사용합니다.
"""

from fastapi import APIRouter, Header, HTTPException

from ..bridge_state import authorized, heartbeat, poll, record_result
from ..services.atlas_service import diagnose as atlas_diagnose, result as atlas_result, status as atlas_status

router = APIRouter(prefix="/api/bridge", tags=["bridge"])


def _require_bridge(authorization: str | None) -> None:
    if not authorized(authorization):
        raise HTTPException(status_code=403, detail="forbidden")


@router.post("/heartbeat")
def bridge_heartbeat(
    authorization: str | None = Header(default=None),
):
    _require_bridge(authorization)
    heartbeat()
    return {"ok": True}


@router.get("/poll")
def bridge_poll(
    client: str | None = None,
    authorization: str | None = Header(default=None),
):
    _require_bridge(authorization)
    return {"command": poll(client=client)}


@router.post("/result")
def bridge_result(
    body: dict,
    authorization: str | None = Header(default=None),
):
    _require_bridge(authorization)
    record_result(body)
    return {"ok": True}

# Restricted to the same bearer-token and LAN-IP rules as the Windows Bridge.
@router.post("/atlas/diagnose")
def bridge_atlas_diagnose(authorization: str | None = Header(default=None)):
    _require_bridge(authorization)
    return atlas_diagnose()


@router.get("/atlas/status")
def bridge_atlas_status(authorization: str | None = Header(default=None)):
    _require_bridge(authorization)
    return atlas_status()


@router.get("/atlas/jobs/{command_id}")
def bridge_atlas_job(
    command_id: str,
    authorization: str | None = Header(default=None),
):
    _require_bridge(authorization)
    if len(command_id) != 38 or not command_id.startswith("atlas_"):
        raise HTTPException(status_code=400, detail="invalid command id")
    return atlas_result(command_id)
