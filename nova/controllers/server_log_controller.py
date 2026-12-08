"""NOVA 서버 로그 조회 Controller."""

from collections import deque
from pathlib import Path
import os

from fastapi import APIRouter, Request

from .dependencies import require_user

router = APIRouter(prefix="/api/server-logs", tags=["server-logs"])

ROOT = Path(__file__).resolve().parents[2]
LOG_PATHS = (
    Path(os.environ.get("NOVA_SERVER_LOG", ROOT / "logs" / "server.log")),
    Path("/tmp/nova-uvicorn.log"),
)


def _tail(path: Path, limit: int) -> list[str]:
    if not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as file:
            return list(deque((line.rstrip() for line in file), maxlen=limit))
    except OSError:
        return []


@router.get("")
def get_logs(request: Request, lines: int = 200):
    require_user(request)
    limit = max(20, min(lines, 500))
    sections = []
    for path in LOG_PATHS:
        items = _tail(path, limit)
        if items:
            sections.append({
                "source": str(path),
                "lines": items,
            })
    return {"sections": sections}
