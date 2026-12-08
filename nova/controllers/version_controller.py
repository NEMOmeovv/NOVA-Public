"""NOVA product/build version API."""

from fastapi import APIRouter, Request

from ..version import build_info
from .dependencies import require_user

router = APIRouter(prefix="/api/version", tags=["version"])


@router.get("")
def version_info(request: Request):
    require_user(request)
    return build_info()
