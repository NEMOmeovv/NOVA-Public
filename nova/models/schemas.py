"""웹 API에서 사용하는 Pydantic 요청 모델."""

from pydantic import BaseModel, Field


class AuthRequest(BaseModel):
    username: str
    password: str


class DiscordConfigRequest(BaseModel):
    bot_token: str | None = None
    owner_id: str
    guild_id: str | None = None


class ChatMessage(BaseModel):
    role: str
    content: str
    skill: str | None = None
    tool_args: dict | None = None
    skill_context: dict | None = None


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    session_id: str | None = None
    session_title: str | None = None
    request_id: str | None = None
    reasoning_mode: str | None = None


class ReasoningSettingsRequest(BaseModel):
    mode: str


class ConversationEndRequest(BaseModel):
    session_id: str


class ScheduleWorkflowStepRequest(BaseModel):
    action: str
    args: dict = Field(default_factory=dict)


class ScheduleRequest(BaseModel):
    title: str
    prompt: str
    schedule_type: str
    run_at: str | None = None
    time_of_day: str | None = None
    notify_discord: bool = True
    workflow_steps: list[ScheduleWorkflowStepRequest] = Field(default_factory=list)


class ScheduleEnabledRequest(BaseModel):
    enabled: bool


class TaskStepRequest(BaseModel):
    title: str
    instruction: str
    kind: str = "noop"
    input_refs: list[str] = Field(default_factory=list)


class TaskCreateRequest(BaseModel):
    title: str
    objective: str
    steps: list[TaskStepRequest]
    session_id: str | None = None
    priority: int = 0


class TaskPlanRequest(BaseModel):
    objective: str
    title: str | None = None
    session_id: str | None = None
    priority: int = 0


class TaskClassifyRequest(BaseModel):
    text: str


class ApiKeysRequest(BaseModel):
    weather: str | None = None
    air_quality: str | None = None
    exchange_rate: str | None = None
    naver_client_id: str | None = None
    naver_client_secret: str | None = None
    gemini_api_key: str | None = None


class ApolloRecoveryRequest(BaseModel):
    username: str
    password: str


class ApolloPairPinRequest(BaseModel):
    username: str
    password: str
    pin: str
    name: str = "NOVA Raspberry Pi"


class LLMProviderRequest(BaseModel):
    provider: str | None = None
    gemini_model: str | None = None
    gemini_reasoning: str | None = None
    codex_model: str | None = None
    codex_reasoning: str | None = None


class DeviceRegisterRequest(BaseModel):
    name: str
    platform: str


class LucidConfigRequest(BaseModel):
    vault_path: str


class LucidSearchRequest(BaseModel):
    query: str
    limit: int = 8


class LucidReadRequest(BaseModel):
    path: str
    max_chars: int = 12000


class LucidCreateNoteRequest(BaseModel):
    title: str
    content: str = ""


class LucidGenerateNoteRequest(BaseModel):
    format: str
    prompt: str


class LucidSaveGeneratedNoteRequest(BaseModel):
    format: str
    markdown: str
    title: str | None = None


class LucidGitHubTokenRequest(BaseModel):
    token: str


class LucidWebReadRequest(BaseModel):
    path: str
    max_chars: int = 120000


class LucidSyncResolution(BaseModel):
    path: str
    choice: str
    content: str | None = None


class LucidSyncApplyRequest(BaseModel):
    expected_head: str
    resolutions: list[LucidSyncResolution]


class LucidUploadRequest(BaseModel):
    message: str | None = None
