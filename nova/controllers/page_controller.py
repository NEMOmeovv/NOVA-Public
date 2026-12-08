"""HTML View 라우팅.

서버 렌더링 변수는 아직 사용하지 않으므로 정적 HTML을 그대로 반환합니다.
나중에 Jinja2를 도입할 경우 이 Controller만 교체하면 됩니다.
"""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .dependencies import current_user

router = APIRouter()

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
TEMPLATES = WEB_ROOT / "templates"


@router.get("/", response_class=HTMLResponse)
def home(request: Request):
    """로그인 여부에 따라 대시보드 또는 인증 View를 반환합니다."""
    filename = "index.html" if current_user(request) is not None else "auth.html"
    return (TEMPLATES / filename).read_text(encoding="utf-8")


@router.get("/lucid", response_class=HTMLResponse)
def lucid_page(request: Request):
    """LUCID를 NOVA 대시보드와 분리된 독립 View로 제공합니다."""
    if current_user(request) is None:
        return RedirectResponse(url="/", status_code=303)
    return (TEMPLATES / "lucid.html").read_text(encoding="utf-8")


@router.get("/atlas", response_class=HTMLResponse)
def atlas_page(request: Request):
    """ATLAS 외부 도구 관리 View. NOVA와 동일한 사용자 세션을 적용합니다."""
    if current_user(request) is None:
        return RedirectResponse(url="/", status_code=303)
    return (TEMPLATES / "atlas.html").read_text(encoding="utf-8")
