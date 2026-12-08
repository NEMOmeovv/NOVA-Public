/**
 * NOVA Dashboard Controller (browser side)
 *
 * HTML은 구조, CSS는 표현, 이 파일은 사용자 상호작용만 담당합니다.
 * 기능별 코드를 섹션으로 분리했으므로 수정할 부분을 찾기 쉽습니다.
 */

import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);

const chatHistory = [];
let scheduleEditId = null;
let scheduleItems = [];
let scheduleWorkflowSteps = [];
let reasoningSavePromise = Promise.resolve();
let agentTraceGeneration = 0;

let SLASH_COMMANDS = [
  {
    command: "/skill",
    description: "Skill Agent 실행 · Max Reasoning · 실행/예약",
    usage: "/skill <실행할 내용>",
    badge: "AGENT",
  },
];
let slashCommandResults = [];
let slashCommandIndex = 0;

function createClientId(prefix = "") {
  if (globalThis.crypto?.randomUUID) {
    return prefix + globalThis.crypto.randomUUID();
  }
  return (
    prefix + Date.now().toString(36) + "-" +
    Math.random().toString(36).slice(2, 12)
  );
}

const chatSessionId = (() => {
  const key = "nova-chat-session-id";
  let value = sessionStorage.getItem(key);
  if (!value) {
    value = createClientId("chat-");
    sessionStorage.setItem(key, value);
  }
  return value;
})();


/* -------------------------------------------------------------------------- */
/* 공통 DOM helpers                                                           */
/* -------------------------------------------------------------------------- */

function addMessage(role, text) {
  const element = document.createElement("div");
  element.className = `msg ${role}`;
  element.textContent = text;
  $("chatLog").appendChild(element);
  $("chatLog").scrollTop = $("chatLog").scrollHeight;
  return element;
}

function setText(id, text) {
  $(id).textContent = text;
}

const NOVA_UI_STATES = new Set([
  "idle",
  "listening",
  "thinking",
  "speaking",
  "alert",
]);
let novaStateResetTimer = null;

const REASONING_OPTIONS = [
  {mode: "fast", label: "빠름"},
  {mode: "balanced", label: "균형"},
  {mode: "deep", label: "깊게"},
  {mode: "max", label: "최대"},
];

function reasoningOptionFromIndex(value) {
  const index = Math.max(
    0,
    Math.min(Number.parseInt(value, 10) || 0, REASONING_OPTIONS.length - 1),
  );
  return REASONING_OPTIONS[index];
}

function reasoningIndexFromMode(mode) {
  const index = REASONING_OPTIONS.findIndex((item) => item.mode === mode);
  return index >= 0 ? index : 1;
}

function currentReasoningMode() {
  const slider = $("reasoningSlider");
  return reasoningOptionFromIndex(slider?.value ?? 1).mode;
}

function updateReasoningControl() {
  const slider = $("reasoningSlider");
  const value = $("reasoningValue");
  if (!slider || !value) return;

  const option = reasoningOptionFromIndex(slider.value);
  value.textContent = option.label;
}

async function initializeReasoningControl() {
  const slider = $("reasoningSlider");
  if (!slider) return;

  try {
    const data = await apiJson("/api/reasoning");
    slider.value = String(reasoningIndexFromMode(data.mode || "balanced"));
  } catch (error) {
    console.warn("전역 Reasoning 상태 확인 실패:", error);
    slider.value = String(reasoningIndexFromMode("balanced"));
  }
  updateReasoningControl();
}

async function saveGlobalReasoningControl() {
  const mode = currentReasoningMode();
  const slider = $("reasoningSlider");
  if (slider) slider.disabled = true;

  try {
    const data = await apiJson(
      "/api/reasoning",
      jsonOptions("POST", {mode}),
    );
    if (slider) {
      slider.value = String(reasoningIndexFromMode(data.mode || mode));
    }
    updateReasoningControl();
  } catch (error) {
    console.warn("전역 Reasoning 저장 실패:", error);
    await initializeReasoningControl();
  } finally {
    if (slider) slider.disabled = false;
  }
}

function setNovaUiState(state, autoResetMs = 0) {
  const normalized = NOVA_UI_STATES.has(state) ? state : "idle";
  const label = normalized.charAt(0).toUpperCase() + normalized.slice(1);

  if (novaStateResetTimer) {
    clearTimeout(novaStateResetTimer);
    novaStateResetTimer = null;
  }

  const stage = $("novaAvatarStage");
  const avatarStatus = $("novaAvatarStatus");
  const stageStatus = $("novaAvatarStageStatus");
  const indicators = $("novaStateIndicators");

  if (stage) {
    stage.dataset.novaState = normalized;
  }
  if (avatarStatus) {
    avatarStatus.textContent = label;
  }
  if (stageStatus) {
    stageStatus.textContent = `AVATAR LINK · ${label.toUpperCase()}`;
  }
  if (indicators) {
    for (const indicator of indicators.querySelectorAll("[data-nova-state]")) {
      indicator.classList.toggle(
        "active",
        indicator.dataset.novaState === normalized,
      );
    }
  }

  if (autoResetMs > 0 && normalized !== "idle") {
    novaStateResetTimer = setTimeout(() => {
      setNovaUiState("idle");
    }, autoResetMs);
  }
}


/* -------------------------------------------------------------------------- */
/* 서버 / Raspberry Pi / PC 상태                                              */
/* -------------------------------------------------------------------------- */

function setPcQuickButtonState(kind, disabled) {
  const ids = kind === "wake"
    ? ["wakeBtn", "topWakeBtn"]
    : ["shutdownBtn", "topShutdownBtn"];
  for (const id of ids) {
    const button = $(id);
    if (button) button.disabled = Boolean(disabled);
  }
}

async function refreshStatus() {
  const [systemResult, memoryResult, pcResult] = await Promise.allSettled([
    apiJson("/api/system"),
    apiJson("/api/memory/status"),
    apiJson("/api/pc/status"),
  ]);

  if (systemResult.status === "fulfilled") {
    const system = systemResult.value;
    const cpuUsed = system.cpu_used_percent == null
      ? "측정 중"
      : `${system.cpu_used_percent}%`;
    const load1m = Array.isArray(system.load_average)
      ? system.load_average[0]
      : "-";
    $("system").innerHTML =
      `<div class="metric">CPU 사용률<br><b>${cpuUsed}</b></div>` +
      `<div class="metric">온도<br><b>${system.temperature_c} °C</b></div>` +
      `<div class="metric">메모리<br><b>${system.memory_used_gb} / ${system.memory_total_gb} GB</b></div>` +
      `<div class="metric">디스크<br><b>${system.disk_used_percent}%</b></div>` +
      `<div class="metric">Load · 1분<br><b>${load1m}</b></div>` +
      `<div class="metric">업타임<br><b>${system.uptime_hours}시간</b></div>`;
  } else {
    $("system").textContent = "상태를 불러오지 못했습니다.";
  }

  if (memoryResult.status === "fulfilled") {
    const memory = memoryResult.value;
    $("memoryStatus").innerHTML =
      `<div class="metric">장기 기억<br><b>${memory.memories}개</b></div>` +
      `<div class="metric">에피소드 요약<br><b>${memory.episodes}개</b></div>` +
      `<div class="metric">압축 대기<br><b>${memory.staging}개</b></div>`;
  } else {
    $("memoryStatus").textContent = "기억 상태를 불러오지 못했습니다.";
  }

  if (pcResult.status === "fulfilled") {
    const pc = pcResult.value;
    $("pcStatus").innerHTML =
      `<div class="metric">PC<br><b>${pc.pc_reachable ? "온라인" : "오프라인/감지불가"}</b></div>` +
      `<div class="metric">Apollo<br><b>${pc.apollo_online ? "실행 중" : "응답 없음"}</b></div>` +
      `<div class="metric">Bridge<br><b>${pc.bridge_online ? "연결됨" : "연결 안됨"}</b></div>`;
    setPcQuickButtonState("shutdown", !pc.bridge_online);
  } else {
    $("pcStatus").textContent = "PC 상태를 불러오지 못했습니다.";
    setPcQuickButtonState("shutdown", true);
  }
}

async function refreshAvatarEngine() {
  const target = $("novaEngineStatus");
  if (!target) return;

  try {
    const data = await apiJson("/api/api-keys/llm-provider");
    const provider = data.provider || "local";

    if (provider === "gemini") {
      const ready = Boolean(data.providers?.gemini?.configured);
      target.textContent = ready ? "Gemini" : "Gemini · 설정 필요";
      return;
    }

    if (provider === "codex") {
      const codex = data.providers?.codex || {};
      const ready = Boolean(codex.installed && codex.authenticated);
      target.textContent = ready ? "Codex" : "Codex · 연결 필요";
      return;
    }

    target.textContent = "Local LLM";
  } catch (_) {
    target.textContent = "확인 실패";
  }
}

async function wakePc() {
  setPcQuickButtonState("wake", true);
  setText("pcAction", "WoL 패킷 전송 중...");

  try {
    await apiJson("/api/pc/wake", {method: "POST"});
    setText("pcAction", "전원 켜기 신호 전송 완료");
  } catch (error) {
    setText("pcAction", `전송 실패: ${error.message}`);
  } finally {
    setTimeout(() => {
      setPcQuickButtonState("wake", false);
    }, 1000);
  }
}

async function shutdownPc() {
  const message =
    "Windows PC를 종료할까요? 저장되지 않은 작업이 있으면 " +
    "Windows에서 종료가 대기될 수 있습니다.";
  if (!confirm(message)) return;

  setPcQuickButtonState("shutdown", true);
  setText("pcAction", "종료 명령 전송 중...");

  try {
    await apiJson("/api/pc/shutdown", {method: "POST"});
    setText("pcAction", "종료 명령 전송 완료");
  } catch (error) {
    setText("pcAction", `종료 실패: ${error.message}`);
    setPcQuickButtonState("shutdown", false);
  }
}

function apolloCredentials() {
  return {
    username: $("apolloUsername").value.trim(),
    password: $("apolloPassword").value,
  };
}

async function runApolloRecovery(path, successPrefix) {
  const body = apolloCredentials();
  if (!body.username || !body.password) {
    setText("apolloRecoveryAction", "Apollo ID와 비밀번호를 입력하십시오.");
    return;
  }

  setText("apolloRecoveryAction", "처리 중...");
  try {
    const data = await apiJson(path, jsonOptions("POST", body));
    setText(
      "apolloRecoveryAction",
      data.message || `${successPrefix} · 앱 ${data.app_count ?? "-"}개`,
    );
  } catch (error) {
    setText("apolloRecoveryAction", `실패: ${error.message}`);
  }
}


/* -------------------------------------------------------------------------- */
/* Memory                                                                     */
/* -------------------------------------------------------------------------- */

function renderMemoryList(containerId, items, type) {
  const container = $(containerId);
  container.replaceChildren();

  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "memory-item";
    empty.textContent = "저장된 내용이 없습니다.";
    container.appendChild(empty);
    return;
  }

  for (const item of items) {
    const row = document.createElement("div");
    row.className = "memory-item";

    const meta = document.createElement("div");
    meta.className = "memory-meta";
    meta.textContent = type === "memory"
      ? `[${item.kind}] ${item.memory_key} · 중요도 ${item.importance}/5`
      : `Episode #${item.id} · ${new Date(item.created_at).toLocaleString()}`;

    const content = document.createElement("div");
    content.className = "memory-content";
    content.textContent = type === "memory" ? item.content : item.summary;

    row.append(meta, content);
    container.appendChild(row);
  }
}

async function refreshMemoryDetails() {
  try {
    const [memories, episodes] = await Promise.all([
      apiJson("/api/memory/items?limit=50"),
      apiJson("/api/memory/episodes?limit=30"),
    ]);

    renderMemoryList(
      "memoryItems",
      memories.items || [],
      "memory",
    );
    renderMemoryList(
      "episodeItems",
      episodes.items || [],
      "episode",
    );
  } catch (_) {
    setText("memoryItems", "기억 목록을 불러오지 못했습니다.");
    setText("episodeItems", "요약 목록을 불러오지 못했습니다.");
  }
}


/* -------------------------------------------------------------------------- */
/* Discord                                                                    */
/* -------------------------------------------------------------------------- */

async function refreshDiscord() {
  try {
    const data = await apiJson("/api/discord/status");

    $("discordStatus").innerHTML =
      `<div class="metric">Bot Token<br><b>${data.bot_token ? "설정됨" : "미설정"}</b></div>` +
      `<div class="metric">Owner ID<br><b>${data.owner_id ? "설정됨" : "미설정"}</b></div>` +
      `<div class="metric">Bot<br><b>${data.running ? "실행 중" : "중지"}</b></div>` +
      `<div class="metric">알림<br><b>${data.notify ? "사용 가능" : "미설정"}</b></div>`;

    if (data.owner_value && !$("discordOwner").value) {
      $("discordOwner").value = data.owner_value;
    }
    if (data.guild_value && !$("discordGuild").value) {
      $("discordGuild").value = data.guild_value;
    }
  } catch (_) {
    setText("discordStatus", "상태 확인 실패");
  }
}

async function saveDiscord() {
  setText("discordAction", "저장 중...");

  const body = {
    bot_token: $("discordToken").value.trim() || null,
    owner_id: $("discordOwner").value.trim(),
    guild_id: $("discordGuild").value.trim() || null,
  };

  try {
    await apiJson(
      "/api/discord/config",
      jsonOptions("POST", body),
    );
    $("discordToken").value = "";
    setText("discordAction", "설정 저장 완료");
    await refreshDiscord();
  } catch (error) {
    setText("discordAction", `저장 실패: ${error.message}`);
  }
}

async function runDiscordAction(path, successText) {
  setText("discordAction", "처리 중...");

  try {
    await apiJson(path, {method: "POST"});
    setText("discordAction", successText);
    setTimeout(refreshDiscord, 800);
  } catch (error) {
    setText("discordAction", `오류: ${error.message}`);
  }
}


/* -------------------------------------------------------------------------- */
/* Scheduler                                                                  */
/* -------------------------------------------------------------------------- */

function cloneWorkflowSteps(steps) {
  return (Array.isArray(steps) ? steps : []).map((step) => ({
    action: String(step.action || "pc_wake"),
    args: {...(step.args || {})},
  }));
}

const WORKFLOW_ACTION_LABELS = {
  pc_wake: "PC 켜기",
  pc_shutdown: "PC 종료",
  pc_restart: "PC 재시작",
  pc_lock: "PC 잠금",
  wait_pc_online: "PC 온라인 확인",
  wait_pc_offline: "PC 종료 확인",
  discord_notify: "Discord 전송",
};

function workflowStepText(step) {
  const label = WORKFLOW_ACTION_LABELS[step.action] || step.action || "Workflow";
  if (step.action === "discord_notify") {
    const message = String(step.args?.message || "").trim();
    return message ? `${label} — "${message}"` : label;
  }
  if (step.action === "wait_pc_online" || step.action === "wait_pc_offline") {
    const timeout = Number(step.args?.timeout_seconds || 180);
    return `${label} — 최대 ${timeout}초`;
  }
  return label;
}

function renderScheduleWorkflowEditor() {
  const container = $("scheduleWorkflowSteps");
  container.replaceChildren();

  if (!scheduleWorkflowSteps.length) {
    const empty = document.createElement("div");
    empty.className = "schedule-workflow-empty";
    empty.textContent = "Workflow 없음 · 일반 예약 작업으로 실행됩니다.";
    container.appendChild(empty);
    return;
  }

  scheduleWorkflowSteps.forEach((step, index) => {
    const row = document.createElement("div");
    row.className = "schedule-workflow-step";

    const number = document.createElement("span");
    number.className = "schedule-workflow-index";
    number.textContent = String(index + 1);

    const action = document.createElement("select");
    for (const [value, label] of Object.entries(WORKFLOW_ACTION_LABELS)) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      action.appendChild(option);
    }
    action.value = step.action;
    action.addEventListener("change", () => {
      step.action = action.value;
      if (step.action === "discord_notify") {
        step.args = {message: String(step.args?.message || "")};
      } else if (step.action === "wait_pc_online" || step.action === "wait_pc_offline") {
        step.args = {timeout_seconds: Number(step.args?.timeout_seconds || 180)};
      } else {
        step.args = {};
      }
      renderScheduleWorkflowEditor();
    });

    const detail = document.createElement("input");
    detail.type = "text";
    if (step.action === "discord_notify") {
      detail.placeholder = "Discord로 보낼 메시지";
      detail.value = String(step.args?.message || "");
      detail.addEventListener("input", () => {
        step.args.message = detail.value;
      });
    } else if (step.action === "wait_pc_online" || step.action === "wait_pc_offline") {
      detail.type = "number";
      detail.min = "5";
      detail.max = "600";
      detail.step = "5";
      detail.value = String(step.args?.timeout_seconds || 180);
      detail.title = "상태 확인 최대 대기시간(초)";
      detail.addEventListener("input", () => {
        step.args.timeout_seconds = Number(detail.value || 180);
      });
    } else {
      const descriptions = {
        pc_wake: "Wake-on-LAN",
        pc_shutdown: "Windows 종료",
        pc_restart: "Windows 재시작",
        pc_lock: "Windows 잠금",
      };
      detail.value = descriptions[step.action] || "NOVA Skill";
      detail.disabled = true;
    }

    const controls = document.createElement("div");
    controls.className = "schedule-workflow-step-actions";
    for (const [label, delta] of [["↑", -1], ["↓", 1]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.disabled = index + delta < 0 || index + delta >= scheduleWorkflowSteps.length;
      button.addEventListener("click", () => {
        const target = index + delta;
        [scheduleWorkflowSteps[index], scheduleWorkflowSteps[target]] =
          [scheduleWorkflowSteps[target], scheduleWorkflowSteps[index]];
        renderScheduleWorkflowEditor();
      });
      controls.appendChild(button);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "삭제";
    remove.addEventListener("click", () => {
      scheduleWorkflowSteps.splice(index, 1);
      renderScheduleWorkflowEditor();
    });
    controls.appendChild(remove);

    row.append(number, action, detail, controls);
    container.appendChild(row);
  });
}

function addScheduleWorkflowStep() {
  if (scheduleWorkflowSteps.length >= 8) {
    setText("scheduleAction", "Workflow Step은 최대 8개입니다.");
    return;
  }
  scheduleWorkflowSteps.push({action: "pc_wake", args: {}});
  renderScheduleWorkflowEditor();
}

function updateScheduleFormVisibility() {
  const isOnce = $("scheduleType").value === "once";
  $("scheduleDate").classList.toggle("hidden", !isOnce);
}

function resetScheduleForm() {
  scheduleEditId = null;
  $("scheduleTitle").value = "";
  $("schedulePrompt").value = "";
  $("scheduleType").value = "once";
  $("scheduleDate").value = "";
  $("scheduleTime").value = "";
  $("scheduleDiscord").checked = true;
  scheduleWorkflowSteps = [];
  renderScheduleWorkflowEditor();
  $("scheduleSaveBtn").textContent = "예약 추가";
  $("scheduleCancelBtn").classList.add("hidden");
  setText("scheduleAction", "");
  updateScheduleFormVisibility();
}

function scheduleLabel(item) {
  if (item.schedule_type === "daily") {
    return `매일 ${item.time_of_day}`;
  }
  if (item.schedule_type === "weekdays") {
    return `평일 ${item.time_of_day}`;
  }
  return new Date(item.next_run_at).toLocaleString();
}

function renderSchedules(items) {
  const container = $("scheduleList");
  container.replaceChildren();

  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "schedule-item";
    empty.textContent = "등록된 예약 작업이 없습니다.";
    container.appendChild(empty);
    return;
  }

  for (const item of items) {
    const row = document.createElement("div");
    row.className = `schedule-item${item.enabled ? "" : " off"}`;

    const title = document.createElement("b");
    title.textContent = `#${item.display_number} ${item.title}`;

    const workflowHasDiscord = Array.isArray(item.workflow_steps) &&
      item.workflow_steps.some((step) => step.action === "discord_notify");
    const delivery = item.notify_discord
      ? "완료 결과 Discord DM"
      : workflowHasDiscord
        ? "Workflow Discord 포함"
        : "웹 기록만";
    const lastRun = item.last_run_at
      ? ` · 최근 실행 ${new Date(item.last_run_at).toLocaleString()}`
      : "";

    const meta = document.createElement("div");
    meta.className = "memory-meta";
    meta.textContent =
      `${scheduleLabel(item)} · ${item.enabled ? "켜짐" : "꺼짐"} · ${delivery}${lastRun}`;

    const prompt = document.createElement("div");
    prompt.className = "memory-content";
    prompt.textContent = item.prompt;

    const workflowSteps = Array.isArray(item.workflow_steps)
      ? item.workflow_steps
      : [];
    let workflowPreview = null;
    if (workflowSteps.length) {
      workflowPreview = document.createElement("div");
      workflowPreview.className = "schedule-workflow-preview";
      const heading = document.createElement("strong");
      heading.textContent = "실행 Workflow";
      const list = document.createElement("ol");
      workflowSteps.forEach((step) => {
        const line = document.createElement("li");
        line.textContent = workflowStepText(step);
        list.appendChild(line);
      });
      workflowPreview.append(heading, list);
    }

    const actions = document.createElement("div");
    actions.className = "schedule-actions";

    const editButton = document.createElement("button");
    editButton.textContent = "수정";
    editButton.addEventListener("click", () => editSchedule(item.id));

    const toggleButton = document.createElement("button");
    toggleButton.textContent = item.enabled ? "끄기" : "켜기";
    toggleButton.addEventListener(
      "click",
      () => toggleSchedule(item.id, !item.enabled),
    );

    const deleteButton = document.createElement("button");
    deleteButton.textContent = "삭제";
    deleteButton.addEventListener("click", () => deleteSchedule(item.id));

    actions.append(editButton, toggleButton, deleteButton);
    row.append(title, meta, prompt);
    if (workflowPreview) row.appendChild(workflowPreview);
    row.appendChild(actions);

    if (item.last_result) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "최근 실행 결과";

      const result = document.createElement("div");
      result.className = "memory-content";
      result.textContent = item.last_result;

      details.append(summary, result);
      row.appendChild(details);
    }

    if (item.last_error) {
      const error = document.createElement("small");
      error.textContent = `최근 오류: ${item.last_error}`;
      row.appendChild(error);
    }

    container.appendChild(row);
  }
}

async function refreshSchedules() {
  try {
    const data = await apiJson("/api/schedules");
    scheduleItems = data.items || [];
    renderSchedules(scheduleItems);
  } catch (_) {
    setText("scheduleList", "예약 목록을 불러오지 못했습니다.");
  }
}

function editSchedule(id) {
  const item = scheduleItems.find((value) => value.id === id);
  if (!item) return;

  scheduleEditId = id;
  $("scheduleTitle").value = item.title;
  $("schedulePrompt").value = item.prompt;
  $("scheduleType").value = item.schedule_type;
  $("scheduleTime").value = item.time_of_day || "";
  $("scheduleDiscord").checked = Boolean(item.notify_discord);
  scheduleWorkflowSteps = cloneWorkflowSteps(item.workflow_steps);
  renderScheduleWorkflowEditor();

  if (item.schedule_type === "once") {
    const date = new Date(item.next_run_at);
    const local = new Date(
      date.getTime() - date.getTimezoneOffset() * 60000,
    );
    $("scheduleDate").value = local.toISOString().slice(0, 10);
    $("scheduleTime").value = local.toISOString().slice(11, 16);
  }

  $("scheduleSaveBtn").textContent = "수정 저장";
  $("scheduleCancelBtn").classList.remove("hidden");
  updateScheduleFormVisibility();
}

async function saveSchedule() {
  const type = $("scheduleType").value;
  const date = $("scheduleDate").value;
  const time = $("scheduleTime").value;

  if (!time) {
    setText("scheduleAction", "시간을 입력하십시오.");
    return;
  }
  if (type === "once" && !date) {
    setText("scheduleAction", "날짜를 입력하십시오.");
    return;
  }

  const body = {
    title: $("scheduleTitle").value.trim() || "예약 작업",
    prompt: $("schedulePrompt").value.trim(),
    schedule_type: type,
    run_at: type === "once" ? `${date}T${time}:00` : null,
    time_of_day: time,
    notify_discord: $("scheduleDiscord").checked,
    workflow_steps: cloneWorkflowSteps(scheduleWorkflowSteps),
  };

  if (!body.prompt && !body.workflow_steps.length) {
    setText("scheduleAction", "실행할 작업 또는 Workflow Step을 입력하십시오.");
    return;
  }

  setText("scheduleAction", "저장 중...");

  const path = scheduleEditId
    ? `/api/schedules/${scheduleEditId}`
    : "/api/schedules";
  const method = scheduleEditId ? "PUT" : "POST";

  try {
    await apiJson(path, jsonOptions(method, body));
    resetScheduleForm();
    setText("scheduleAction", "저장 완료");
    await refreshSchedules();
  } catch (error) {
    setText("scheduleAction", `저장 실패: ${error.message}`);
  }
}

async function toggleSchedule(id, enabled) {
  try {
    await apiJson(
      `/api/schedules/${id}/enabled`,
      jsonOptions("POST", {enabled}),
    );
    await refreshSchedules();
  } catch (error) {
    setText("scheduleAction", `변경 실패: ${error.message}`);
  }
}

async function deleteSchedule(id) {
  const item = scheduleItems.find((value) => value.id === id);
  const displayNumber = item?.display_number ?? "?";
  if (!confirm(`#${displayNumber} 예약 작업을 삭제할까요?`)) return;

  try {
    await apiJson(
      `/api/schedules/${id}`,
      {method: "DELETE"},
    );

    if (scheduleEditId === id) {
      resetScheduleForm();
    }
    await refreshSchedules();
  } catch (error) {
    setText("scheduleAction", `삭제 실패: ${error.message}`);
  }
}


/* -------------------------------------------------------------------------- */
/* Web Chat                                                                   */
/* -------------------------------------------------------------------------- */

function slashCommandQuery(value) {
  const raw = String(value || "");
  if (!raw.startsWith("/") || raw.includes("\n")) return null;

  const lowered = raw.toLowerCase();
  const exact = SLASH_COMMANDS.some(
    (item) => item.command.toLowerCase() === lowered.trimEnd(),
  );
  if (exact && /\s$/.test(raw)) {
    return null;
  }
  return raw.slice(1).toLowerCase();
}

async function loadSlashCommands() {
  try {
    const data = await apiJson("/api/chat/commands");
    const commands = Array.isArray(data?.commands) ? data.commands : [];
    if (commands.length) {
      SLASH_COMMANDS = commands
        .filter((item) => item?.command)
        .map((item) => ({
          command: String(item.command),
          description: String(item.description || ""),
          usage: String(item.usage || item.command),
          badge: String(item.badge || ""),
        }));
    }
  } catch (error) {
    console.warn("슬래시 명령어 목록 동기화 실패:", error);
  }
}

function closeSlashCommandMenu() {
  const menu = $("slashCommandMenu");
  if (!menu) return;
  menu.classList.add("hidden");
  menu.replaceChildren();
  slashCommandResults = [];
  slashCommandIndex = 0;
}

function updateSlashCommandActiveItem() {
  const menu = $("slashCommandMenu");
  if (!menu) return;
  const items = [...menu.querySelectorAll(".slash-command-item")];
  items.forEach((item, index) => {
    const active = index === slashCommandIndex;
    item.classList.toggle("active", active);
    item.setAttribute("aria-selected", active ? "true" : "false");
  });
  items[slashCommandIndex]?.scrollIntoView({block: "nearest"});
}

function selectSlashCommand(index = slashCommandIndex) {
  const command = slashCommandResults[index];
  const input = $("chatInput");
  if (!command || !input) return;

  input.value = command.command + " ";
  closeSlashCommandMenu();
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

function updateSlashCommandMenu() {
  const input = $("chatInput");
  const menu = $("slashCommandMenu");
  if (!input || !menu) return;

  const query = slashCommandQuery(input.value);
  if (query === null) {
    closeSlashCommandMenu();
    return;
  }

  slashCommandResults = SLASH_COMMANDS.filter((item) => {
    const command = item.command.slice(1).toLowerCase();
    return (
      !query ||
      command.startsWith(query) ||
      item.description.toLowerCase().includes(query)
    );
  });
  slashCommandIndex = 0;
  menu.replaceChildren();
  menu.classList.remove("hidden");

  if (!slashCommandResults.length) {
    const empty = document.createElement("div");
    empty.className = "slash-command-empty";
    empty.textContent = "일치하는 명령어가 없습니다.";
    menu.appendChild(empty);
    return;
  }

  slashCommandResults.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "slash-command-item";
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", index === 0 ? "true" : "false");

    const main = document.createElement("span");
    main.className = "slash-command-main";

    const name = document.createElement("span");
    name.className = "slash-command-name";
    name.textContent = item.command;

    const description = document.createElement("span");
    description.className = "slash-command-description";
    description.textContent = item.description;

    const badge = document.createElement("span");
    badge.className = "slash-command-badge";
    badge.textContent = item.badge || "";

    main.append(name, description);
    button.append(main, badge);
    button.addEventListener("mousedown", (event) => {
      event.preventDefault();
    });
    button.addEventListener("click", () => {
      selectSlashCommand(index);
    });
    menu.appendChild(button);
  });

  updateSlashCommandActiveItem();
}

function handleSlashCommandKeydown(event) {
  const menu = $("slashCommandMenu");
  const open = (
    menu &&
    !menu.classList.contains("hidden") &&
    slashCommandResults.length > 0
  );
  if (!open) return false;

  if (event.key === "ArrowDown") {
    event.preventDefault();
    slashCommandIndex = (
      slashCommandIndex + 1
    ) % slashCommandResults.length;
    updateSlashCommandActiveItem();
    return true;
  }

  if (event.key === "ArrowUp") {
    event.preventDefault();
    slashCommandIndex = (
      slashCommandIndex - 1 + slashCommandResults.length
    ) % slashCommandResults.length;
    updateSlashCommandActiveItem();
    return true;
  }

  if (event.key === "Enter" || event.key === "Tab") {
    event.preventDefault();
    selectSlashCommand();
    return true;
  }

  if (event.key === "Escape") {
    event.preventDefault();
    closeSlashCommandMenu();
    return true;
  }

  return false;
}

function setAgentProcessStatus(label, state = "") {
  const element = $("agentProcessStatus");
  if (!element) return;
  element.textContent = label;
  element.className = "agent-process-status";
  if (state) element.classList.add(state);
}

function agentProcessPresentation(event) {
  const type = String(event?.event || "");
  const skills = Array.isArray(event?.skills)
    ? event.skills.filter(Boolean)
    : (Array.isArray(event?.candidates) ? event.candidates.filter(Boolean) : []);
  const duration = Number.isFinite(Number(event?.duration_ms))
    ? String(Number(event.duration_ms)) + "ms"
    : "";

  if (type === "approval.requested") {
    return {
      title: "> 사용자 승인이 필요합니다.",
      detail: [
        event.skill ? "Skill: " + event.skill : "",
        event.summary || "",
        event.approval_id ? "ID: " + event.approval_id : "",
      ].filter(Boolean).join("\n"),
      state: "running",
    };
  }
  if (type === "approval.completed") {
    return {
      title: "> 승인된 작업 실행을 완료했습니다.",
      detail: event.skill || "",
      state: "success",
    };
  }
  if (type === "approval.rejected") {
    return {
      title: "> 사용자가 작업 실행을 거절했습니다.",
      detail: event.skill || "",
      state: "failure",
    };
  }
  if (type === "approval.failed") {
    return {
      title: "> 승인된 작업 실행에 실패했습니다.",
      detail: [event.skill, event.error].filter(Boolean).join("\n"),
      state: "failure",
    };
  }
  if (type === "workflow.approval_required") {
    return {
      title: "> Workflow를 일시 중지하고 승인을 기다립니다.",
      detail: [
        event.action || "",
        event.approval_id ? "ID: " + event.approval_id : "",
      ].filter(Boolean).join("\n"),
      state: "running",
    };
  }
  if (type === "command.start") {
    return {
      title: "> 공통 명령을 실행합니다. " + (event.command || ""),
      detail: "웹 · Discord 공통 Command Registry",
      state: "running",
    };
  }
  if (type === "command.finish") {
    return {
      title: "> 명령 실행을 완료했습니다. " + (event.command || ""),
      detail: "",
      state: event.ok === false ? "failure" : "success",
    };
  }
  if (type === "chat.commentary") {
    return {
      title: "> " + (event.text || "사용자 요청을 해석합니다."),
      detail: event.mode ? "reasoning=" + event.mode : "",
      state: "running",
    };
  }
  if (type === "chat.context_start") {
    return {
      title: "> " + (event.text || "대화 맥락을 확인합니다."),
      detail: "",
      state: "running",
    };
  }
  if (type === "chat.context_ready") {
    return {
      title: "> " + (event.text || "관련 맥락 확인을 마쳤습니다."),
      detail: "",
      state: "success",
    };
  }
  if (type === "chat.generate_start") {
    return {
      title: "> " + (event.text || "답변을 생성합니다."),
      detail: event.reasoning === "unrestricted"
        ? "Max"
        : (event.mode ? "reasoning=" + event.mode : ""),
      state: "running",
    };
  }
  if (type === "chat.finish") {
    return {
      title: "> " + (event.text || "답변 생성을 완료했습니다."),
      detail: duration,
      state: "success",
    };
  }
  if (type === "chat.fast_reply") {
    return {
      title: "> " + (event.text || "빠른 응답 경로를 사용했습니다."),
      detail: duration,
      state: "success",
    };
  }
  if (type === "agent.commentary") {
    return {
      title: "> " + (event.text || "Skill 요청을 확인합니다."),
      detail: "",
      state: "running",
    };
  }
  if (type === "agent.retrieval") {
    return {
      title: "> 사용할 수 있는 Skill 후보를 확인했습니다.",
      detail: skills.length ? skills.join(" · ") : "관련 Skill 없음",
      state: "success",
    };
  }
  if (type === "agent.plan_start") {
    return {
      title: "> 요청의 의미와 실행 순서를 정리하고 있습니다.",
      detail: event.reasoning === "unrestricted"
        ? "Max"
        : ("budget " + (event.reasoning || "")),
      state: "running",
    };
  }
  if (type === "agent.plan") {
    const detail = [
      event.summary ? "요청 해석: " + event.summary : "",
      event.schedule_kind ? "시간 조건: " + event.schedule_kind : "",
      skills.length ? "실행 순서: " + skills.join(" → ") : "",
      duration,
    ].filter(Boolean).join("\n");
    return {
      title: "> 실행 계획을 결정했습니다.",
      detail,
      state: "success",
    };
  }
  if (type === "agent.plan_failed") {
    return {
      title: "Agent 계획 생성 실패",
      detail: [event.error, duration].filter(Boolean).join(" · "),
      state: "failure",
    };
  }
  if (type === "agent.route") {
    const execute = event.decision === "execute";
    return {
      title: execute
        ? "실행 결정 · " + (event.skill || "workflow")
        : "실행하지 않음 · 일반 응답",
      detail: !execute && Array.isArray(event.candidates)
        ? event.candidates.join(" · ")
        : "",
      state: "success",
    };
  }
  if (type === "agent.scheduled") {
    return {
      title: "Workflow 예약 저장",
      detail: [
        event.schedule_type,
        event.task_id != null ? "task=" + event.task_id : "",
        skills.length ? skills.join(" → ") : "",
      ].filter(Boolean).join(" · "),
      state: "success",
    };
  }
  if (type === "workflow.start") {
    return {
      title: "Workflow 시작",
      detail: skills.join(" → "),
      state: "running",
    };
  }
  if (type === "workflow.step_start") {
    return {
      title: "Step " + (event.seq ?? "?") + " 시작 · " + (event.action || "skill"),
      detail: "",
      state: "running",
    };
  }
  if (type === "workflow.step_result") {
    const ok = Boolean(event.ok);
    return {
      title: "Step " + (event.seq ?? "?") + " " + (ok ? "성공" : "실패") + " · " + (event.action || "skill"),
      detail: [duration, event.error].filter(Boolean).join(" · "),
      state: ok ? "success" : "failure",
    };
  }
  if (type === "workflow.step_failed") {
    return {
      title: "Step " + (event.seq ?? "?") + " 실패 · " + (event.action || "skill"),
      detail: [event.error, duration].filter(Boolean).join(" · "),
      state: "failure",
    };
  }
  if (type === "workflow.finish") {
    return {
      title: "Workflow 완료",
      detail: [
        String(event.step_count ?? 0) + " steps",
        duration,
      ].filter(Boolean).join(" · "),
      state: event.ok === false ? "failure" : "success",
    };
  }

  return {
    title: type || "Agent event",
    detail: "",
    state: "running",
  };
}

function renderAgentProcess(events) {
  const log = $("agentProcessLog");
  if (!log) return;
  log.replaceChildren();

  if (!Array.isArray(events) || !events.length) {
    const empty = document.createElement("div");
    empty.className = "agent-process-item running";

    const title = document.createElement("span");
    title.className = "agent-process-title";
    title.textContent = "Reasoning 활동 대기";

    const detail = document.createElement("span");
    detail.className = "agent-process-detail";
    detail.textContent = "요청을 전송했고 의미와 대화 맥락을 확인하고 있습니다.";

    empty.append(title, detail);
    log.appendChild(empty);
    return;
  }

  for (const event of events) {
    const item = agentProcessPresentation(event);
    const row = document.createElement("div");
    row.className = ("agent-process-item " + (item.state || "")).trim();

    const title = document.createElement("span");
    title.className = "agent-process-title";
    title.textContent = item.title;
    row.appendChild(title);

    if (item.detail) {
      const detail = document.createElement("span");
      detail.className = "agent-process-detail";
      detail.textContent = item.detail;
      row.appendChild(detail);
    }
    log.appendChild(row);
  }

  log.scrollTop = log.scrollHeight;
}

async function refreshAgentProcess(requestId, generation) {
  if (generation !== agentTraceGeneration) return [];
  try {
    const data = await apiJson(
      "/api/chat/trace/" + encodeURIComponent(requestId),
    );
    if (generation !== agentTraceGeneration) return [];
    const events = Array.isArray(data.events) ? data.events : [];
    if (events.length) {
      renderAgentProcess(events);
    }
    return events;
  } catch (error) {
    console.warn("Agent trace 조회 실패:", error);
    return [];
  }
}

function startAgentProcessPolling(requestId) {
  const generation = ++agentTraceGeneration;
  setAgentProcessStatus("분석 중", "active");
  renderAgentProcess([]);

  const poll = async () => {
    if (generation !== agentTraceGeneration) return;
    await refreshAgentProcess(requestId, generation);
    if (generation !== agentTraceGeneration) return;
    setTimeout(poll, 500);
  };
  poll();
  return generation;
}

async function stopAgentProcessPolling(requestId, generation, failed = false) {
  if (generation !== agentTraceGeneration) return;
  const events = await refreshAgentProcess(requestId, generation);
  if (generation !== agentTraceGeneration) return;

  agentTraceGeneration += 1;

  if (!events.length) {
    const log = $("agentProcessLog");
    if (log) {
      log.innerHTML =
        '<div class="agent-process-empty">이 요청의 Reasoning 활동 로그가 없습니다.</div>';
    }
  }
  setAgentProcessStatus(failed ? "오류" : "완료", failed ? "error" : "done");
}

function approvalFromPayload(payload) {
  if (!payload || typeof payload !== "object") return null;

  const direct = payload.approval;
  if (direct && direct.approval_id) {
    return direct;
  }

  const continuation = payload.continuation;
  if (
    continuation &&
    continuation.approval_required &&
    continuation.approval?.approval_id
  ) {
    return continuation.approval;
  }

  return null;
}

async function handleApprovalFlow(initialSkillData) {
  let approval = approvalFromPayload(initialSkillData);

  while (approval?.approval_id) {
    const approvalId = String(approval.approval_id);
    const summary = String(
      approval.summary || "Windows PC 변경 작업",
    );
    const expires = Number(approval.expires_in_seconds || 0);
    const prompt = [
      "NOVA가 Windows PC에서 다음 작업을 실행하려고 합니다.",
      "",
      summary,
      "",
      expires > 0 ? "승인 유효시간: 약 " + expires + "초" : "",
      "",
      "실행을 승인하시겠습니까?",
    ].filter(Boolean).join("\n");

    if (!window.confirm(prompt)) {
      await apiJson(
        "/api/approvals/" + encodeURIComponent(approvalId) + "/reject",
        jsonOptions("POST", {}),
      );
      const reply = "주인님, Windows PC 작업 실행을 취소했습니다.";
      chatHistory.push({role: "assistant", content: reply});
      addMessage("assistant", reply);
      return;
    }

    const executed = await apiJson(
      "/api/approvals/" + encodeURIComponent(approvalId) + "/approve",
      jsonOptions("POST", {}),
    );

    const resultReply = String(
      executed?.result?.reply ||
      "주인님, 승인된 Windows PC 작업을 실행했습니다.",
    );
    chatHistory.push({
      role: "assistant",
      content: resultReply,
      skill: executed?.result?.skill || "",
    });
    addMessage("assistant", resultReply);

    approval = approvalFromPayload(executed);
  }
}

async function sendChat() {
  const text = $("chatInput").value.trim();
  if (!text || $("sendBtn").disabled) return;

  closeSlashCommandMenu();
  await reasoningSavePromise;

  chatHistory.push({role: "user", content: text});
  addMessage("user", text);
  $("chatInput").value = "";
  $("sendBtn").disabled = true;
  setNovaUiState("thinking");

  const pending = addMessage("assistant", "생각 중...");
  const requestId = createClientId("turn-");
  const traceGeneration = startAgentProcessPolling(requestId);
  let requestFailed = false;

  try {
    const firstUser = chatHistory.find(
      (item) => item.role === "user" && item.content?.trim(),
    );
    const data = await apiJson(
      "/api/chat",
      jsonOptions("POST", {
        messages: chatHistory,
        session_id: chatSessionId,
        session_title: firstUser?.content?.trim().slice(0, 100) || "",
        request_id: requestId,
      }),
    );

    pending.remove();
    const assistantTurn = {
      role: "assistant",
      content: data.reply,
    };
    if (data.skill) {
      assistantTurn.skill = data.skill;
      assistantTurn.tool_args = data.skill_args || {};
      assistantTurn.skill_context = data.skill_context || {};
    }
    chatHistory.push(assistantTurn);
    addMessage("assistant", data.reply);

    if (data.skill_data?.approval_required) {
      setNovaUiState("thinking");
      await handleApprovalFlow(data.skill_data);
    }

    setNovaUiState("idle");

    if (data.lucid_archive && !data.lucid_archive.ok) {
      console.warn(
        "LUCID conversation archive skipped",
        data.lucid_archive,
      );
    }
  } catch (error) {
    requestFailed = true;
    pending.textContent = `오류: ${error.message}`;
    setNovaUiState("alert", 5000);
  } finally {
    await stopAgentProcessPolling(requestId, traceGeneration, requestFailed);
    $("sendBtn").disabled = false;
    $("chatInput").focus();
  }
}


/* -------------------------------------------------------------------------- */
/* Event binding / 초기화                                                     */
/* -------------------------------------------------------------------------- */

function bindEvents() {
  $("logoutBtn").addEventListener("click", async () => {
    await apiJson("/auth/logout", {method: "POST"});
    location.href = "/";
  });

  $("sendBtn").addEventListener("click", sendChat);
  $("reasoningSlider").addEventListener("input", () => {
    updateReasoningControl();
  });
  $("reasoningSlider").addEventListener("change", () => {
    reasoningSavePromise = saveGlobalReasoningControl();
  });
  $("wakeBtn").addEventListener("click", wakePc);
  $("shutdownBtn").addEventListener("click", shutdownPc);
  $("topWakeBtn").addEventListener("click", wakePc);
  $("topShutdownBtn").addEventListener("click", shutdownPc);
  $("apolloTestBtn").addEventListener(
    "click",
    () => runApolloRecovery("/api/pc/apollo/test", "Apollo 연결 정상"),
  );
  $("moonlightPairBtn").addEventListener(
    "click",
    () => runApolloRecovery(
      "/api/pc/apollo/pair-moonlight",
      "Moonlight 페어링 완료",
    ),
  );
  $("tailscaleRecoverBtn").addEventListener(
    "click",
    () => runApolloRecovery(
      "/api/pc/apollo/recover-tailscale",
      "Tailscale 복구 명령 전송 완료",
    ),
  );
  $("discordSaveBtn").addEventListener("click", saveDiscord);

  $("discordStartBtn").addEventListener(
    "click",
    () => runDiscordAction(
      "/api/discord/start",
      "Bot 시작 요청 완료",
    ),
  );
  $("discordStopBtn").addEventListener(
    "click",
    () => runDiscordAction(
      "/api/discord/stop",
      "Bot 중지 요청 완료",
    ),
  );
  $("discordTestBtn").addEventListener(
    "click",
    () => runDiscordAction(
      "/api/discord/test",
      "Discord DM 테스트 전송 완료",
    ),
  );

  $("scheduleType").addEventListener(
    "change",
    updateScheduleFormVisibility,
  );
  $("scheduleSaveBtn").addEventListener(
    "click",
    saveSchedule,
  );
  $("scheduleAddStepBtn").addEventListener(
    "click",
    addScheduleWorkflowStep,
  );
  $("scheduleCancelBtn").addEventListener(
    "click",
    resetScheduleForm,
  );

  $("chatInput").addEventListener("input", () => {
    updateSlashCommandMenu();
  });
  $("chatInput").addEventListener("focus", () => {
    updateSlashCommandMenu();
  });
  $("chatInput").addEventListener("blur", () => {
    setTimeout(() => closeSlashCommandMenu(), 120);
  });
  $("chatInput").addEventListener("keydown", (event) => {
    if (handleSlashCommandKeydown(event)) {
      return;
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendChat();
    }
  });
}

function startPolling() {
  // 상태성 데이터만 주기적으로 갱신합니다.
  setInterval(refreshStatus, 2000);
  setInterval(refreshAvatarEngine, 10000);
  setInterval(refreshDiscord, 3000);
  setInterval(refreshMemoryDetails, 5000);
  setInterval(refreshSchedules, 5000);
}

async function initializeDashboard() {
  bindEvents();
  await initializeReasoningControl();
  setNovaUiState("idle");
  updateScheduleFormVisibility();
  renderScheduleWorkflowEditor();

  await Promise.allSettled([
    refreshStatus(),
    refreshAvatarEngine(),
    refreshDiscord(),
    refreshMemoryDetails(),
    refreshSchedules(),
    loadSlashCommands(),
  ]);

  startPolling();
}

window.addEventListener("pagehide", () => {
  try {
    fetch(
      "/api/chat/session/end",
      {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        credentials: "same-origin",
        body: JSON.stringify({session_id: chatSessionId}),
        keepalive: true,
      },
    ).catch(() => {});
  } catch (_) {
    // Page shutdown must never block navigation.
  }
});

initializeDashboard();
