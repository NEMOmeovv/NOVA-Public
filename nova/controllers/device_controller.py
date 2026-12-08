from __future__ import annotations

import re

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import FileResponse

from ..device_registry import (
    delete_download,
    get_download,
    init_device_registry,
    list_devices,
    record_app_heartbeat,
    register_device,
    revoke_device,
    reissue_device,
)
from ..models.schemas import DeviceRegisterRequest
from .dependencies import require_user

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.get("")
def devices(request: Request):
    require_user(request)
    init_device_registry()
    return {"devices": list_devices()}


@router.post("/app-heartbeat")
def app_heartbeat(body: dict, request: Request):
    require_user(request)
    try:
        return record_app_heartbeat(
            str(body.get("platform", "")),
            body.get("version_name"),
            body.get("version_code"),
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("")
def create_device(body: DeviceRegisterRequest, request: Request):
    require_user(request)
    try:
        return register_device(body.name, body.platform)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{device_id}/revoke")
def revoke(device_id: str, request: Request):
    require_user(request)
    if not re.fullmatch(r"[0-9a-f]{32}", device_id):
        raise HTTPException(status_code=400, detail="잘못된 기기 ID입니다.")
    try:
        return revoke_device(device_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{device_id}/reissue")
def reissue(device_id: str, request: Request):
    require_user(request)
    if not re.fullmatch(r"[0-9a-f]{32}", device_id):
        raise HTTPException(status_code=400, detail="잘못된 기기 ID입니다.")
    try:
        return reissue_device(device_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{device_id}/download")
def download_device_certificate(
    device_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    require_user(request)
    if not re.fullmatch(r"[0-9a-f]{32}", device_id):
        raise HTTPException(status_code=400, detail="잘못된 기기 ID입니다.")

    try:
        path, device_name = get_download(device_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    background_tasks.add_task(delete_download, device_id)
    return FileResponse(
        path=path,
        filename=path.name,
        media_type="application/x-pkcs12",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Pragma": "no-cache",
        },
    )
