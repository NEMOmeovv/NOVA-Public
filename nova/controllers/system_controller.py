"""상태/메모리/스킬 조회 Controller."""

from fastapi import APIRouter, Request

from ..memory_store import list_episodes, list_memories, memory_status
from ..skills.router import list_skills
from ..skills.system_status import get_system_status
from .dependencies import require_user

router = APIRouter(tags=["system"])


@router.get("/health")
def health(request: Request):
    require_user(request)
    return {"status": "ok", "service": "NOVA"}


@router.get("/api/system")
def system_status(request: Request):
    require_user(request)
    return get_system_status()


@router.get("/api/memory/status")
def api_memory_status(request: Request):
    require_user(request)
    return memory_status()


@router.get("/api/memory/items")
def api_memory_items(request: Request, limit: int = 50):
    require_user(request)
    return {"items": list_memories(limit)}


@router.get("/api/memory/episodes")
def api_memory_episodes(request: Request, limit: int = 30):
    require_user(request)
    return {"items": list_episodes(limit)}


@router.get("/api/skills")
def api_skills(request: Request):
    require_user(request)
    return {"items": list_skills()}
