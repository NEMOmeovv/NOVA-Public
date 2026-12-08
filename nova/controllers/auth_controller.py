"""인증 관련 Controller.

회원가입/로그인/로그아웃 HTTP 처리만 담당하고,
실제 계정 저장 로직은 account_store.py에 위임합니다.
"""

from fastapi import APIRouter, HTTPException, Request, Response

from ..account_store import (
    authenticate,
    create_owner,
    create_session,
    delete_session,
    setup_required,
)
from ..models.schemas import AuthRequest
from .dependencies import COOKIE_NAME, current_user, set_session_cookie

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/status")
def auth_status(request: Request):
    return {
        "setup_required": setup_required(),
        "logged_in": current_user(request) is not None,
    }


@router.post("/signup")
def signup(body: AuthRequest, response: Response):
    if not setup_required():
        raise HTTPException(status_code=403, detail="회원가입이 비활성화되었습니다.")

    try:
        user_id = create_owner(body.username, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    set_session_cookie(response, create_session(user_id))
    return {"ok": True}


@router.post("/login")
def login(body: AuthRequest, response: Response):
    user_id = authenticate(body.username, body.password)
    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="아이디 또는 비밀번호가 올바르지 않습니다.",
        )

    set_session_cookie(response, create_session(user_id))
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, response: Response):
    delete_session(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}
