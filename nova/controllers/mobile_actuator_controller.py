"""Authenticated mobile automation control plane with device-local consent."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..services import mobile_actuator_service as svc
from .dependencies import require_user

router = APIRouter(prefix="/api/atlas/mobile", tags=["atlas-mobile"])


class Heartbeat(BaseModel):
    device_id: str
    device_token: str
    enabled: bool
    accessibility: bool


class Command(BaseModel):
    device_id: str
    action: str


class DeviceCredentials(BaseModel):
    device_id: str
    device_token: str


class Report(DeviceCredentials):
    status: str


def _require(request: Request):
    require_user(request)


def _handle(call):
    try:
        return call()
    except svc.ActuatorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/heartbeat")
def heartbeat(body: Heartbeat, request: Request):
    _require(request)
    return _handle(lambda: svc.heartbeat(body.device_id, body.device_token, body.enabled, body.accessibility))


@router.get("/devices")
def list_devices(request: Request):
    _require(request)
    return {"devices": svc.devices()}


@router.post("/jobs")
def create_job(body: Command, request: Request):
    _require(request)
    return _handle(lambda: svc.submit(body.device_id, body.action))


@router.post("/poll")
def poll_post(body: DeviceCredentials, request: Request):
    _require(request)
    return {"job": _handle(lambda: svc.poll(body.device_id, body.device_token))}


@router.post("/jobs/{job_id}/result")
def report_job(job_id: str, body: Report, request: Request):
    _require(request)
    return _handle(lambda: svc.complete(body.device_id, body.device_token, job_id, body.status))


@router.get("/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    _require(request)
    job = svc.result(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job
