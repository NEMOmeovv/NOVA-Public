/**
 * API 설정 탭.
 * API별로 입력 → 저장 → 테스트/삭제를 독립적으로 처리합니다.
 */

import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);

const STATUS_IDS = {
  weather: "weatherKeyStatus",
  air_quality: "airQualityKeyStatus",
  exchange_rate: "exchangeRateKeyStatus",
  naver: "naverKeyStatus",
  gemini: "geminiKeyStatus",
  codex: "codexKeyStatus",
};

const ACTION_IDS = {
  weather: "weatherKeyAction",
  air_quality: "airQualityKeyAction",
  exchange_rate: "exchangeRateKeyAction",
  naver: "naverKeyAction",
  gemini: "geminiKeyAction",
  codex: "codexKeyAction",
};

const LABELS = {
  weather: "날씨",
  air_quality: "대기질",
  exchange_rate: "환율",
  naver: "네이버 API HUB",
  gemini: "Gemini API",
  codex: "Codex CLI",
};

function renderApiKeyStatus(status) {
  for (const [name, elementId] of Object.entries(STATUS_IDS)) {
    if (name === "codex") continue;

    const element = $(elementId);
    if (!element) continue;

    const configured = Boolean(status[name]);
    element.textContent = configured ? "저장됨 · 미검증" : "미설정";
    element.classList.toggle("configured", configured);
    element.classList.remove("valid", "error");
  }
}

function renderCodexStatus(codex) {
  const element = $("codexKeyStatus");
  const meta = $("codexMeta");
  if (!element) return;

  element.classList.remove("configured", "valid", "error");

  if (!codex.installed) {
    element.textContent = "미설치";
    if (meta) meta.textContent = "Raspberry Pi에 Codex CLI가 설치되지 않았습니다.";
    return;
  }

  if (!codex.authenticated) {
    element.textContent = "설치됨 · 로그인 필요";
    element.classList.add("error");
    if (meta) {
      meta.textContent = (codex.version || "Codex CLI") + " · ChatGPT 계정 인증 필요";
    }
    return;
  }

  element.textContent = "연결됨 · ChatGPT 로그인";
  element.classList.add("configured", "valid");
  if (meta) {
    const model = codex.model === "auto" ? "자동 모델" : (codex.model || "자동 모델");
    const reasoning = REASONING_LABELS[codex.reasoning] || codex.reasoning || "모델 기본값";
    meta.textContent =
      (codex.version || "Codex CLI") +
      " · " + model +
      " · 추론 " + reasoning +
      " · Pi에 인증 상태 저장됨";
  }
}

function formatUsageNumber(value) {
  return new Intl.NumberFormat("ko-KR").format(Number(value || 0));
}

function formatUsageTime(value) {
  if (!value) return "알 수 없음";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "알 수 없음";
  return date.toLocaleString("ko-KR", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatUsageWindow(minutes) {
  const value = Number(minutes || 0);
  if (!value) return "";
  if (value % 1440 === 0) return `${value / 1440}일`;
  if (value % 60 === 0) return `${value / 60}시간`;
  return `${value}분`;
}

function renderLlmUsage(data) {
  const gemini = data?.gemini || {};
  const geminiValue = $("geminiUsageValue");
  const geminiMeta = $("geminiUsageMeta");
  if (geminiValue) {
    geminiValue.textContent = "정확한 잔여량 조회 불가";
  }
  if (geminiMeta) {
    const totals = gemini.totals || {};
    const requests = formatUsageNumber(totals.requests);
    const tokens = formatUsageNumber(totals.total_tokens);
    const reset = formatUsageTime(gemini.resets_at);
    const trackingStarted = formatUsageTime(gemini.tracking_started_at);
    const models = Array.isArray(gemini.models)
      ? gemini.models
          .map((item) => `${item.model} ${formatUsageNumber(item.requests)}회`)
          .join(" · ")
      : "";
    geminiMeta.textContent =
      `현재 Gemini quota day에서 NOVA 추적 ${requests}회 · ${tokens} tokens` +
      ` · RPD 기준 리셋 ${reset}` +
      ` · NOVA 추적 시작 ${trackingStarted}` +
      (models ? ` · ${models}` : "") +
      " · 활성 한도/정확한 잔여량은 Google AI Studio에서 확인";
  }

  const codex = data?.codex || {};
  const codexValue = $("codexUsageValue");
  const codexMeta = $("codexUsageMeta");
  const codexBar = $("codexUsageBar");

  if (!codex.available || !codex.remaining_available) {
    if (codexValue) codexValue.textContent = "조회 불가";
    if (codexMeta) {
      codexMeta.textContent = codex.error || "Codex 사용량 정보를 가져오지 못했습니다.";
    }
    if (codexBar) codexBar.style.width = "0%";
    return;
  }

  const primary = codex.primary;
  if (!primary) {
    if (codexValue) codexValue.textContent = "한도 정보 없음";
    if (codexMeta) codexMeta.textContent = "Codex 계정은 연결됐지만 사용량 창 정보가 없습니다.";
    if (codexBar) codexBar.style.width = "0%";
    return;
  }

  const remaining = Math.max(0, Math.min(100, Number(primary.remaining_percent || 0)));
  const used = Math.max(0, Math.min(100, Number(primary.used_percent || 0)));
  const allowed = codex.ordinary_usage_allowed;
  if (codexValue) {
    codexValue.textContent = allowed === false
      ? `사용 제한 · 남음 ${remaining}%`
      : `남음 ${remaining}%`;
  }
  if (codexBar) codexBar.style.width = `${remaining}%`;

  if (codexMeta) {
    const plan = codex.plan_type === "free"
      ? "Free"
      : (codex.plan_type || "ChatGPT");
    const windowText = formatUsageWindow(primary.window_duration_minutes);
    const reset = formatUsageTime(primary.resets_at);
    const secondary = codex.secondary
      ? ` · 보조 한도 남음 ${codex.secondary.remaining_percent}%` +
        ` / 리셋 ${formatUsageTime(codex.secondary.resets_at)}`
      : "";
    codexMeta.textContent =
      `${plan} · 사용 ${used}%` +
      (windowText ? ` / ${windowText} 창` : "") +
      ` · 리셋 ${reset}${secondary}`;
  }
}

async function refreshLlmUsage(force = false) {
  try {
    const suffix = force ? "?force=true" : "";
    const data = await apiJson("/api/atlas/connections/llm-usage" + suffix);
    renderLlmUsage(data);
  } catch (error) {
    if ($("geminiUsageValue")) $("geminiUsageValue").textContent = "조회 실패";
    if ($("geminiUsageMeta")) {
      $("geminiUsageMeta").textContent = "사용량 조회 실패: " + error.message;
    }
    if ($("codexUsageValue")) $("codexUsageValue").textContent = "조회 실패";
    if ($("codexUsageMeta")) {
      $("codexUsageMeta").textContent = "사용량 조회 실패: " + error.message;
    }
    if ($("codexUsageBar")) $("codexUsageBar").style.width = "0%";
  }
}

function setAction(name, message, type = "") {
  const element = $(ACTION_IDS[name]);
  if (!element) return;

  element.textContent = message;
  element.classList.remove("valid", "error");
  if (type) element.classList.add(type);
}

async function refreshApiKeyStatus() {
  try {
    const [status, llmStatus] = await Promise.all([
      apiJson("/api/atlas/connections"),
      apiJson("/api/atlas/connections/llm-provider"),
    ]);
    renderApiKeyStatus(status);
    renderCodexStatus(llmStatus.providers?.codex || {});
    refreshLlmUsage();
  } catch (error) {
    for (const name of Object.keys(ACTION_IDS)) {
      setAction(name, "상태 확인 실패: " + error.message, "error");
    }
  }
}

function buildPayload(name) {
  switch (name) {
    case "weather":
      return {weather: $("weatherApiKey").value.trim() || null};
    case "air_quality":
      return {air_quality: $("airQualityApiKey").value.trim() || null};
    case "exchange_rate":
      return {exchange_rate: $("exchangeRateApiKey").value.trim() || null};
    case "naver":
      return {
        naver_client_id: $("naverClientId").value.trim() || null,
        naver_client_secret: $("naverClientSecret").value.trim() || null,
      };
    case "gemini":
      return {gemini_api_key: $("geminiApiKey").value.trim() || null};
    default:
      return {};
  }
}

function clearInputs(name) {
  const ids = {
    weather: ["weatherApiKey"],
    air_quality: ["airQualityApiKey"],
    exchange_rate: ["exchangeRateApiKey"],
    naver: ["naverClientId", "naverClientSecret"],
    gemini: ["geminiApiKey"],
  }[name] || [];

  for (const id of ids) {
    $(id).value = "";
  }
}

async function saveApiKey(name) {
  const body = buildPayload(name);

  if (!Object.values(body).some(Boolean)) {
    setAction(name, "저장할 API Key를 입력하십시오.", "error");
    return;
  }

  setAction(name, "저장 중...");

  try {
    const status = await apiJson(
      "/api/atlas/connections/config",
      jsonOptions("POST", body),
    );

    clearInputs(name);
    renderApiKeyStatus(status);
    setAction(name, LABELS[name] + " API Key 저장 완료", "valid");
  } catch (error) {
    setAction(name, "저장 실패: " + error.message, "error");
  }
}

async function clearApiKey(name) {
  if (!confirm(LABELS[name] + " API Key를 삭제할까요?")) {
    return;
  }

  setAction(name, "삭제 중...");

  try {
    const status = await apiJson(
      "/api/atlas/connections/" + name,
      {method: "DELETE"},
    );

    renderApiKeyStatus(status);
    setAction(name, LABELS[name] + " API Key 삭제 완료", "valid");
  } catch (error) {
    setAction(name, "삭제 실패: " + error.message, "error");
  }
}

async function testApiKey(name) {
  const statusElement = $(STATUS_IDS[name]);
  if (!statusElement) return;

  statusElement.textContent = "연결 확인 중...";
  statusElement.classList.remove("valid", "error");
  setAction(name, "연결 확인 중...");

  try {
    const result = await apiJson(
      "/api/atlas/connections/test/" + name,
      {method: "POST"},
    );

    statusElement.textContent = result.ok
      ? "정상 · " + result.message
      : "오류 · " + result.message;

    statusElement.classList.toggle("valid", Boolean(result.ok));
    statusElement.classList.toggle("error", !result.ok);

    setAction(
      name,
      result.ok ? "연결 테스트 성공" : "연결 테스트 실패",
      result.ok ? "valid" : "error",
    );
    if (name === "gemini" || name === "codex") {
      await refreshLlmUsage(true);
    }
  } catch (error) {
    statusElement.textContent = "오류 · " + error.message;
    statusElement.classList.add("error");
    setAction(name, "연결 테스트 실패: " + error.message, "error");
  }
}

function bindApiSettingsEvents() {
  document.querySelector('[data-tab="apiSettingsTab"]')?.addEventListener(
    "click",
    () => Promise.all([refreshApiKeyStatus(), refreshLlmProvider()]),
  );

  $("codexRefreshStatus")?.addEventListener("click", async () => {
    await Promise.all([
      refreshApiKeyStatus(),
      refreshLlmProvider(),
      refreshLlmUsage(true),
    ]);
  });

  for (const button of document.querySelectorAll("[data-save-api-key]")) {
    button.addEventListener("click", () => {
      saveApiKey(button.dataset.saveApiKey);
    });
  }

  for (const button of document.querySelectorAll("[data-test-api-key]")) {
    button.addEventListener("click", () => {
      testApiKey(button.dataset.testApiKey);
    });
  }

  for (const button of document.querySelectorAll("[data-clear-api-key]")) {
    button.addEventListener("click", () => {
      clearApiKey(button.dataset.clearApiKey);
    });
  }
}

bindApiSettingsEvents();
refreshApiKeyStatus();


const REASONING_LABELS = {
  auto: "모델 기본값",
  minimal: "최소",
  low: "낮음",
  medium: "중간",
  high: "높음",
  xhigh: "매우 높음",
  max: "최대",
  ultra: "울트라",
};

let lastLlmProviderData = null;

function replaceSelectOptions(select, options, selectedValue) {
  if (!select) return;
  select.textContent = "";
  for (const option of options) {
    const element = document.createElement("option");
    element.value = option.value;
    element.textContent = option.label;
    select.append(element);
  }
  if (options.some((option) => option.value === selectedValue)) {
    select.value = selectedValue;
  } else if (options.length) {
    select.value = options[0].value;
  }
}

function renderGeminiTuning(gemini) {
  const modelSelect = $("geminiModelSelect");
  const reasoningSelect = $("geminiReasoningSelect");
  const modelOptions = Array.isArray(gemini.model_options)
    ? gemini.model_options
    : [];

  replaceSelectOptions(
    modelSelect,
    modelOptions.map((item) => ({
      value: item.id,
      label: item.label || item.id,
    })),
    gemini.model,
  );

  const selectedModel = modelSelect?.value || gemini.model;
  const spec = modelOptions.find((item) => item.id === selectedModel);
  const levels = Array.isArray(spec?.reasoning_levels)
    ? spec.reasoning_levels
    : [];

  const selectedReasoning = levels.includes(gemini.reasoning)
    ? gemini.reasoning
    : (spec?.default_reasoning || levels[0]);

  replaceSelectOptions(
    reasoningSelect,
    levels.map((level) => ({
      value: level,
      label: REASONING_LABELS[level] || level,
    })),
    selectedReasoning,
  );
  if (reasoningSelect) reasoningSelect.disabled = !levels.length;
}

function renderCodexTuning(codex) {
  const modelSelect = $("codexModelSelect");
  const reasoningSelect = $("codexReasoningSelect");
  const modelOptions = Array.isArray(codex.model_options)
    ? codex.model_options
    : [];

  const options = [
    {value: "auto", label: "CLI 기본 모델 · 자동"},
    ...modelOptions.map((item) => ({
      value: item.id,
      label: item.label || item.id,
    })),
  ];
  replaceSelectOptions(modelSelect, options, codex.model || "auto");

  const selectedModel = modelSelect?.value || codex.model || "auto";
  const spec = modelOptions.find((item) => item.id === selectedModel);
  let levels = ["auto"];
  let selectable = true;

  if (selectedModel === "auto") {
    levels = ["auto", "low", "medium", "high", "xhigh", "max"];
  } else if (spec?.reasoning_selectable) {
    levels = ["auto", ...(spec.reasoning_levels || [])];
  } else {
    selectable = false;
  }

  const selectedReasoning = levels.includes(codex.reasoning)
    ? codex.reasoning
    : "auto";

  replaceSelectOptions(
    reasoningSelect,
    levels.map((level) => ({
      value: level,
      label: REASONING_LABELS[level] || level,
    })),
    selectedReasoning,
  );
  if (reasoningSelect) reasoningSelect.disabled = !selectable;
}

function refreshReasoningControlsFromModel() {
  const data = lastLlmProviderData;
  if (!data) return;

  const gemini = {...(data.providers?.gemini || {})};
  if ($("geminiModelSelect")) {
    gemini.model = $("geminiModelSelect").value;
    gemini.reasoning = $("geminiReasoningSelect")?.value || gemini.reasoning;
    renderGeminiTuning(gemini);
  }

  const codex = {...(data.providers?.codex || {})};
  if ($("codexModelSelect")) {
    codex.model = $("codexModelSelect").value;
    codex.reasoning = $("codexReasoningSelect")?.value || codex.reasoning;
    renderCodexTuning(codex);
  }
}

async function refreshLlmProvider() {
  const status = $("llmProviderStatus");
  if (!status) return;
  try {
    const data = await apiJson("/api/atlas/connections/llm-provider");
    lastLlmProviderData = data;
    $("llmProviderSelect").value = data.provider || "local";
    const gemini = data.providers?.gemini || {};
    const codex = data.providers?.codex || {};

    renderGeminiTuning(gemini);
    renderCodexTuning(codex);

    const geminiText = gemini.configured
      ? `Gemini: ${gemini.model} · ${REASONING_LABELS[gemini.reasoning] || gemini.reasoning}`
      : "Gemini API: 미설정";
    const codexModel = codex.model === "auto" ? "자동" : codex.model;
    const codexText = !codex.installed
      ? "Codex CLI: 미설치"
      : codex.authenticated
        ? `Codex: ${codexModel} · ${REASONING_LABELS[codex.reasoning] || codex.reasoning} · 로그인됨`
        : "Codex CLI: 로그인 필요";
    status.textContent =
      `현재 Provider: ${data.provider || "local"} · ${geminiText} · ${codexText}`;

    renderCodexStatus(codex);
  } catch (error) {
    status.textContent = "LLM Provider 상태 확인 실패: " + error.message;
  }
}

async function saveLlmProvider() {
  const provider = $("llmProviderSelect").value;
  const action = $("llmProviderAction");
  action.textContent = "저장 중...";
  action.classList.remove("valid", "error");
  try {
    const data = await apiJson(
      "/api/atlas/connections/llm-provider",
      jsonOptions("POST", {provider}),
    );
    action.textContent = `LLM Provider 저장 완료: ${data.provider}`;
    action.classList.add("valid");
    await refreshLlmProvider();
  } catch (error) {
    action.textContent = "저장 실패: " + error.message;
    action.classList.add("error");
  }
}

async function saveModelSettings(name) {
  const actionName = name === "gemini" ? "gemini" : "codex";
  setAction(actionName, "모델 설정 저장 중...");
  const body = name === "gemini"
    ? {
        gemini_model: $("geminiModelSelect").value,
        gemini_reasoning: $("geminiReasoningSelect").value,
      }
    : {
        codex_model: $("codexModelSelect").value,
        codex_reasoning: $("codexReasoningSelect").value,
      };

  try {
    await apiJson(
      "/api/atlas/connections/llm-provider",
      jsonOptions("POST", body),
    );
    setAction(actionName, "모델 · 추론 설정 저장 완료", "valid");
    await refreshLlmProvider();
  } catch (error) {
    setAction(actionName, "모델 설정 저장 실패: " + error.message, "error");
  }
}

const llmSaveButton = $("llmProviderSaveBtn");
if (llmSaveButton) llmSaveButton.addEventListener("click", saveLlmProvider);
const llmRefreshButton = $("llmProviderRefreshBtn");
if (llmRefreshButton) {
  llmRefreshButton.addEventListener("click", () => Promise.all([
    refreshLlmProvider(),
    refreshLlmUsage(true),
  ]));
}

$("geminiSettingsSave")?.addEventListener("click", () => saveModelSettings("gemini"));
$("codexSettingsSave")?.addEventListener("click", () => saveModelSettings("codex"));
$("geminiModelSelect")?.addEventListener("change", refreshReasoningControlsFromModel);
$("codexModelSelect")?.addEventListener("change", refreshReasoningControlsFromModel);

refreshLlmProvider();
