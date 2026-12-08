"""NOVA FastAPI 애플리케이션 진입점.

이 파일은 앱 조립만 담당합니다.
기능별 HTTP 라우트는 controllers/, 데이터 스키마는 models/,
비즈니스 로직은 services/ 및 기존 도메인 모듈에 분리되어 있습니다.
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .account_store import init_auth_db
from .controllers import (
    api_key_controller,
    approval_controller,
    atlas_controller,
    mobile_actuator_controller,
    app_build_controller,
    auth_controller,
    server_log_controller,
    bridge_controller,
    chat_controller,
    discord_controller,
    device_controller,
    echo_controller,
    echo_google_browser_controller,
    echo_account_controller,
    echo_profiles_controller,
    lucid_controller,
    page_controller,
    planner_controller,
    pc_controller,
    schedule_controller,
    system_controller,
    task_controller,
    version_controller,
)
from .file_security import apply_runtime_file_security
from .memory_store import init_db
from .services.lucid_conversation_autosync import (
    init_conversation_autosync_db,
    start_conversation_autosync_worker,
    stop_conversation_autosync_worker,
)
from .services.llm_usage import init_llm_usage_db
from .version import product_version
from .device_registry import init_device_registry
from .server_logging import configure_logging
from .echo_sync_mount import mount_echo_sync
from .scheduler import (
    init_scheduler_db,
    start_scheduler,
    stop_scheduler,
)
from .tasks import init_task_db, start_task_worker, stop_task_worker

WEB_ROOT = Path(__file__).parent / "web"
STATIC_ROOT = WEB_ROOT / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """서버 시작/종료 시 필요한 리소스를 관리합니다."""
    apply_runtime_file_security()
    configure_logging()
    init_db()
    init_auth_db()
    init_device_registry()
    init_scheduler_db()
    init_task_db()
    init_conversation_autosync_db()
    init_llm_usage_db()
    start_scheduler()
    start_task_worker()
    start_conversation_autosync_worker()
    try:
        yield
    finally:
        stop_conversation_autosync_worker()
        stop_task_worker()
        stop_scheduler()


app = FastAPI(
    title="NOVA",
    version=product_version(),
    lifespan=lifespan,
)

# CSS/JavaScript 같은 View 정적 자산은 /static 아래에서 제공합니다.
app.mount(
    "/static",
    StaticFiles(directory=STATIC_ROOT),
    name="static",
)

# URL을 바꾸지 않고 기능별 Controller만 분리했습니다.
app.include_router(page_controller.router)
app.include_router(planner_controller.router)
app.include_router(echo_controller.router)
# ECHO labels are not Google-authenticated accounts; replace the OIDC binding route.
app.include_router(echo_profiles_controller.router)
# Google OIDC login/profile endpoints run alongside legacy alpha.15
# label-based routes during migration. Existing sessions are not erased.
app.include_router(echo_google_browser_controller.router)

# Retired alpha.12 NOVA-owner sync: Google-account isolation requires OIDC-scoped /api/echo-sync.
# Historical controller/database retained but endpoints are no longer exposed.
app.include_router(auth_controller.router)
app.include_router(api_key_controller.router)
app.include_router(approval_controller.router)
app.include_router(atlas_controller.router)
app.include_router(mobile_actuator_controller.router)
app.include_router(app_build_controller.router)
app.include_router(server_log_controller.router)
app.include_router(system_controller.router)
app.include_router(version_controller.router)
app.include_router(schedule_controller.router)
app.include_router(task_controller.router)
app.include_router(discord_controller.router)
app.include_router(device_controller.router)
app.include_router(lucid_controller.router)
app.include_router(pc_controller.router)
app.include_router(bridge_controller.router)
app.include_router(chat_controller.router)

# ECHO Google tab synchronization uses NOVA's existing HTTPS/mTLS ingress.
# OAuth identity/storage remain isolated in the independent ECHO repository.
mount_echo_sync(app)
