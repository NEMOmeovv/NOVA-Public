"""Windows PC 제어 Controller."""

from fastapi import APIRouter, HTTPException, Request

from ..models.schemas import ApolloRecoveryRequest
from ..services.apollo_recovery import (
    ApolloRecoveryError,
    pair_moonlight,
    recover_tailscale,
    test_apollo_login,
)
from ..skills.pc_control import (
    get_pc_status,
    lock_pc,
    restart_pc,
    shutdown_pc,
    wake_pc,
)
from .dependencies import require_user

router = APIRouter(prefix="/api/pc", tags=["pc"])


@router.get("/status")
def status(request: Request):
    require_user(request)
    return get_pc_status()


@router.post("/wake")
def wake(request: Request):
    require_user(request)
    return wake_pc()


@router.post("/shutdown")
def shutdown(request: Request):
    require_user(request)
    try:
        return shutdown_pc()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@router.post("/apollo/test")
def apollo_test(body: ApolloRecoveryRequest, request: Request):
    require_user(request)
    try:
        return test_apollo_login(body.username, body.password)
    except ApolloRecoveryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/apollo/recover-tailscale")
def apollo_recover_tailscale(body: ApolloRecoveryRequest, request: Request):
    require_user(request)
    try:
        return recover_tailscale(body.username, body.password)
    except ApolloRecoveryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/apollo/pair-moonlight")
def apollo_pair_moonlight(body: ApolloRecoveryRequest, request: Request):
    require_user(request)
    try:
        return pair_moonlight(body.username, body.password)
    except ApolloRecoveryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
