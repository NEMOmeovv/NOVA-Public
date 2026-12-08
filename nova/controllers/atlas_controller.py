"""Authenticated NOVA API to ATLAS diagnostics. Execution is disabled for now."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..api_key_config import api_key_status
from ..external_llm import provider_status
from ..services import mausbot_connection
from ..services import atlas_runtime_client
from ..services.llm_usage import llm_usage_status
from ..models.schemas import ApiKeysRequest, LLMProviderRequest
from ..services.mobile_actuator_service import devices as android_devices
from . import api_key_controller

from ..services.atlas_service import diagnose, result, status
from .dependencies import require_user

router = APIRouter(prefix="/api/atlas", tags=["atlas"])


@router.get("/status")
def atlas_status(request: Request):
    require_user(request)
    return status()


@router.post("/diagnose")
def atlas_diagnose(request: Request):
    require_user(request)
    return diagnose()


@router.get("/jobs/{command_id}")
def atlas_job(command_id: str, request: Request):
    require_user(request)
    if len(command_id) != 38 or not command_id.startswith("atlas_"):
        raise HTTPException(status_code=400, detail="invalid command id")
    return result(command_id)

# Compatibility façade: the source of truth for credentials is not moved yet.
# Existing /api/api-keys/* callers remain functional during the transition.
@router.get("/connections")
def atlas_connections(request: Request):
    require_user(request)
    return api_key_controller.status(request)


@router.post("/connections/config")
def atlas_connections_save(body: ApiKeysRequest, request: Request):
    require_user(request)
    return api_key_controller.config(body, request)


@router.delete("/connections/{key_name}")
def atlas_connections_delete(key_name: str, request: Request):
    require_user(request)
    return api_key_controller.delete_key(key_name, request)


@router.post("/connections/test/{key_name}")
def atlas_connections_test(key_name: str, request: Request):
    require_user(request)
    return api_key_controller.test_key(key_name, request)


@router.get("/connections/llm-provider")
def atlas_llm_status(request: Request):
    require_user(request)
    return api_key_controller.llm_provider_status(request)


@router.post("/connections/llm-provider")
def atlas_llm_config(body: LLMProviderRequest, request: Request):
    require_user(request)
    return api_key_controller.llm_provider_config(body, request)


@router.get("/connections/llm-usage")
def atlas_llm_usage(request: Request, force: bool = False):
    require_user(request)
    return llm_usage_status(force_codex=force)


@router.get("/catalog")
def atlas_catalog(request: Request):
    """Capabilities are reported separately from installed/available tools."""
    require_user(request)
    connections = api_key_status()
    llm_providers = provider_status()
    codex = llm_providers["codex"]
    items = [
        {"id": "weather", "name": "날씨", "group": "API",
         "stage": "configured" if connections["weather"] else "needs_key",
         "description": "기상청 날씨 데이터"},
        {"id": "air_quality", "name": "대기질", "group": "API",
         "stage": "configured" if connections["air_quality"] else "needs_key",
         "description": "AirKorea 대기질"},
        {"id": "exchange_rate", "name": "환율", "group": "API",
         "stage": "configured" if connections["exchange_rate"] else "needs_key",
         "description": "환율 데이터 API"},
        {"id": "naver", "name": "NAVER 검색", "group": "API",
         "stage": "configured" if connections["naver"] else "needs_key",
         "description": "NAVER 검색"},
        {"id": "gemini", "name": "Gemini", "group": "AI API",
         "stage": "configured" if connections["gemini"] else "needs_key",
         "description": "NOVA의 외부 모델 연결"},
        {"id": "codex", "name": "Codex CLI", "group": "AI 계정",
         "stage": "configured" if codex["authenticated"] else "integration",
         "description": (
             f"{codex.get('version') or 'Codex CLI'} · "
             + ("ChatGPT 로그인됨" if codex["authenticated"] else "ChatGPT 로그인 필요")
         )},
        {"id": "artemis", "name": "ARTEMIS", "group": "Android",
         "stage": "integration",
         "description": "외부 Windows Worker 어댑터: 실제 Android 자동화는 검증 중"},
        {"id": "android_native", "name": "NOVA Android", "group": "Android",
         "stage": "integration",
         "description": "NOVA APK 네이티브 HOME/BACK, 실기기 테스트 전"},
        {"id": "mausbot", "name": "OpenMausBot", "group": "MCP / 에이전트",
         "stage": "integration" if mausbot_connection.public_status()["configured"] else "planned",
         "description": "Pi 로컬 서버 연결 및 상태 진단 준비. MCP 명령 실행은 아직 비활성화"},
        {"id": "mcp", "name": "MCP 도구 관리", "group": "MCP",
         "stage": "planned",
         "description": "범용 MCP 등록·권한·연결 관리 미구현"},
        {"id": "foresight", "name": "Foresight / EmbeddingGemma 2", "group": "연구",
         "stage": "research",
         "description": "멀티모달 로컬 검색 기술 도입 후보"},
        {"id": "opendots", "name": "OpenDots", "group": "연구",
         "stage": "research",
         "description": "승인·지속 작업 인터페이스 연구"},
        {"id": "clef", "name": "Cloudflare Clef", "group": "연구",
         "stage": "research",
         "description": "도구 선택·확률 분류 기술 연구"},
    ]
    return {"tools": items}


@router.get("/overview")
def atlas_overview(request: Request):
    require_user(request)
    worker = status()
    mobile = android_devices()
    keys = api_key_status()
    return {
        "worker": worker,
        "independent_runtime": atlas_runtime_client.status(),
        "android": {
            "registered": len(mobile),
            "online": sum(bool(device["online"]) for device in mobile),
            "ready": sum(bool(device["ready"]) for device in mobile),
        },
        "connections": {
            "configured": sum(bool(value) for value in keys.values()),
            "available": len(keys),
        },
        "repository": {
            "project": "ATLAS",
            "integration": "compatibility_layer",
            "credentials_location": "nova_legacy",
        },
    }


class MausBotConfig(BaseModel):
    endpoint: str = Field(max_length=80)
    enabled: bool = False
    token: str | None = Field(default=None, max_length=512)


@router.get("/mausbot")
def mausbot_status(request: Request):
    require_user(request)
    return mausbot_connection.public_status()


@router.post("/mausbot")
def mausbot_update(body: MausBotConfig, request: Request):
    require_user(request)
    try:
        return mausbot_connection.configure(
            endpoint=body.endpoint, enabled=body.enabled, token=body.token
        )
    except mausbot_connection.MausBotConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/mausbot/probe")
def mausbot_probe(request: Request):
    require_user(request)
    return mausbot_connection.probe()


@router.get("/mausbot/blueprint")
def mausbot_blueprint(request: Request):
    require_user(request)
    return mausbot_connection.connection_blueprint()
