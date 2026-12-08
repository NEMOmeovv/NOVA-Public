"""외부 데이터 API Key 설정 Controller."""

from fastapi import APIRouter, HTTPException, Request

from ..api_key_config import api_key_status, delete_api_key, save_api_keys
from ..models.schemas import ApiKeysRequest, LLMProviderRequest
from ..skills.air_quality import validate_air_quality_key
from ..skills.exchange_rate import validate_exchange_rate_key
from ..skills.naver_search import validate_naver_api_key
from ..external_llm import codex_complete, gemini_available, gemini_complete, provider_status
from ..llm_provider_config import (
    GEMINI_MODEL_SPECS,
    get_llm_config,
    get_provider,
    update_llm_config,
)
from .dependencies import require_user

router = APIRouter(prefix="/api/api-keys", tags=["api-keys"])


@router.get("/status")
def status(request: Request):
    require_user(request)
    return {**api_key_status(), "llm_providers": provider_status()}


@router.get("/llm-provider")
def llm_provider_status(request: Request):
    require_user(request)
    return {
        "provider": get_provider(),
        "settings": get_llm_config(),
        "providers": provider_status(),
    }


@router.post("/llm-provider")
def llm_provider_config(body: LLMProviderRequest, request: Request):
    require_user(request)
    try:
        config = update_llm_config(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "provider": config["provider"],
        "settings": config,
        "providers": provider_status(),
    }


@router.post("/config")
def config(body: ApiKeysRequest, request: Request):
    require_user(request)
    return save_api_keys(body.model_dump())


@router.delete("/{key_name}")
def delete_key(key_name: str, request: Request):
    require_user(request)
    try:
        return delete_api_key(key_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test/{key_name}")
def test_key(key_name: str, request: Request):
    require_user(request)

    if key_name == "gemini":
        if not gemini_available():
            return {"ok": False, "message": "Gemini API Key가 설정되지 않았습니다."}
        try:
            gemini_settings = get_llm_config()["gemini"]
            model = gemini_settings["model"]
            lowest_level = GEMINI_MODEL_SPECS[model]["reasoning_levels"][0]
            reply = gemini_complete(
                [{"role": "user", "content": "Reply with exactly: NOVA Gemini 연결 정상"}],
                max_tokens=64,
                temperature=0,
                thinking_level=lowest_level,
                model=model,
            )
            return {
                "ok": True,
                "message": reply.strip() or "Gemini 연결 정상",
                "model": model,
                "reasoning": lowest_level,
            }
        except Exception as exc:
            detail = str(exc)
            if "503" in detail and "high demand" in detail.lower():
                return {
                    "ok": False,
                    "temporary": True,
                    "message": (
                        "선택한 Gemini 모델 연결은 확인됐지만 "
                        "현재 Google 서버 과부하(503)입니다. 잠시 후 다시 테스트하십시오."
                    ),
                }
            return {"ok": False, "message": detail}

    if key_name == "codex":
        codex = provider_status()["codex"]
        if not codex["installed"]:
            return {"ok": False, "message": "Codex CLI가 설치되지 않았습니다."}
        if not codex["authenticated"]:
            return {"ok": False, "message": "Codex CLI가 ChatGPT 계정으로 로그인되지 않았습니다."}
        try:
            reply = codex_complete(
                [{"role": "user", "content": "Reply with exactly: NOVA Codex 연결 정상"}],
                timeout=120,
            )
            return {
                "ok": True,
                "message": reply.strip() or "NOVA Codex 연결 정상",
                "version": codex.get("version"),
            }
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    validators = {
        "air_quality": validate_air_quality_key,
        "exchange_rate": validate_exchange_rate_key,
        "naver": validate_naver_api_key,
    }
    validator = validators.get(key_name)
    if validator is None:
        raise HTTPException(
            status_code=400,
            detail="아직 연결 테스트를 지원하지 않는 API입니다.",
        )

    return validator()
