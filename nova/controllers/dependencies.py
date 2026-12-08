"""Controller에서 공통으로 사용하는 인증 도우미.

쿠키 이름이나 인증 정책을 바꾸고 싶다면 이 파일만 수정하면 됩니다.
"""

from fastapi import HTTPException, Request, Response

from ..account_store import session_user

COOKIE_NAME = "nova_session"


def current_user(request: Request):
    """현재 로그인한 사용자 정보를 반환합니다. 없으면 None입니다."""
    return session_user(request.cookies.get(COOKIE_NAME))


def require_user(request: Request):
    """로그인이 필요한 API에서 호출하는 공통 인증 검사입니다."""
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="login required")
    return user


def set_session_cookie(response: Response, token: str) -> None:
    """Owner 로그인 세션 쿠키를 안전한 기본값으로 저장합니다."""
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=60 * 60 * 24 * 30,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
