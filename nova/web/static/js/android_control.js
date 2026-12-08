/**
 * NOVA web dashboard ↔ on-device Android control bridge.
 * Remote actions require explicit confirmation on the actual phone.
 * A website alone never grants Android accessibility permission.
 */
import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);
const nativePlugin = globalThis.Capacitor?.Plugins?.NovaAndroidControl ?? null;
let local = null;
let busy = false;
let selectedJob = null;
let refreshing = false;
let recentJobId = "";

function message(text) {
  const el = $("androidControlMessage");
  if (el) el.textContent = text;
}

function nativeOnlyUi() {
  const nativeBlock = $("androidNativeSettings");
  if (nativeBlock) nativeBlock.hidden = !nativePlugin;
}

async function refreshLocal() {
  if (!nativePlugin) return null;
  try {
    local = await nativePlugin.getStatus();
    $("androidLocalState").textContent =
      local.enabled ? (local.accessibility ? "활성화 · 권한 정상" : "활성화 요청됨 · 접근성 권한 필요") : "꺼짐";
    $("androidLocalToggle").checked = Boolean(local.enabled);
    $("androidLocalPermission").textContent = local.accessibility ? "접근성 권한 연결됨" : "Android 접근성 권한을 허용해야 합니다.";
    return local;
  } catch (error) {
    message("Android 네이티브 플러그인을 호출하지 못했습니다: " + error.message);
    return null;
  }
}

async function appHeartbeat() {
  const state = await refreshLocal();
  if (!state) return;
  await apiJson("/api/atlas/mobile/heartbeat", jsonOptions("POST", {
    device_id: state.deviceId,
    device_token: state.deviceToken,
    enabled: Boolean(state.enabled),
    accessibility: Boolean(state.accessibility),
  }));
}

async function pollDevice() {
  if (!nativePlugin || busy || document.visibilityState === "hidden") return;
  busy = true;
  try {
    await appHeartbeat();
    if (!local?.ready) return;
    const {job} = await apiJson("/api/atlas/mobile/poll", jsonOptions("POST", {
      device_id: local.deviceId, device_token: local.deviceToken,
    }));
    if (!job) return;
    const names = {home: "홈 화면 이동", back: "뒤로 가기"};
    const allowed = Object.hasOwn(names, job.action);
    const approved = allowed && confirm(
      "NOVA 웹에서 Android 제어 요청이 도착했습니다.\n" +
      names[job.action] + "\n\n휴대폰에서 이 동작을 실행할까요?"
    );
    let status = approved ? "completed" : "rejected";
    if (approved) {
      try {
        const result = await nativePlugin.performSafeAction({action: job.action});
        status = result.ok ? "completed" : "failed";
      } catch (_) {
        status = "failed";
      }
    }
    await apiJson("/api/atlas/mobile/jobs/" + encodeURIComponent(job.id) + "/result",
      jsonOptions("POST", {
        device_id: local.deviceId,
        device_token: local.deviceToken,
        status,
      }));
    message("최근 휴대폰 작업: " + names[job.action] + " · " + status);
  } catch (error) {
    message("휴대폰 제어 연결: " + error.message);
  } finally {
    busy = false;
  }
}

async function refreshDevices() {
  if (refreshing) return;
  refreshing = true;
  try {
    const data = await apiJson("/api/atlas/mobile/devices");
    const select = $("androidDeviceSelect");
    if (!select) return;
    const before = select.value;
    select.replaceChildren();
    const available = data.devices || [];
    for (const device of available) {
      const option = document.createElement("option");
      option.value = device.id;
      option.textContent = device.id.slice(0, 8) + " · " +
        (device.ready ? "제어 가능" : device.online ? "비활성화 / 접근성 권한 없음" : "오프라인");
      select.append(option);
    }
    if (available.some((x) => x.id === before)) select.value = before;
    $("androidRemoteStatus").textContent = available.length
      ? "등록된 모바일 제어 기기 " + available.length + "대. 앱 실행 및 ON 상태를 확인하세요."
      : "연결된 Android 제어 앱이 없습니다.";
    $("androidSendAction").disabled = !available.some(
      (x) => x.id === select.value && x.ready
    );
  } catch (error) {
    message("기기 목록 조회 실패: " + error.message);
  } finally {
    refreshing = false;
  }
}

async function sendRemote() {
  const device_id = $("androidDeviceSelect").value;
  const action = $("androidActionSelect").value;
  if (!device_id || !["back", "home"].includes(action)) return;
  if (!confirm("휴대폰에 동작 요청을 보낼까요? 실제 실행 전에 휴대폰에서도 확인합니다.")) return;
  try {
    const job = await apiJson("/api/atlas/mobile/jobs", jsonOptions("POST", {device_id, action}));
    recentJobId = job.id;
    message("작업 요청 접수 · 휴대폰에서 승인이 필요합니다.");
    await checkJob();
  } catch (error) {
    message("전송 실패: " + error.message);
  }
}

async function checkJob() {
  if (!recentJobId) return;
  try {
    const job = await apiJson("/api/atlas/mobile/jobs/" + encodeURIComponent(recentJobId));
    message("최근 작업: " + job.action + " · " + job.status);
    if (["completed", "failed", "rejected", "cancelled", "expired"].includes(job.status)) recentJobId = "";
  } catch (_) {
    recentJobId = "";
  }
}

async function toggleLocal() {
  if (!nativePlugin) return;
  const enabled = Boolean($("androidLocalToggle").checked);
  try {
    await nativePlugin.setEnabled({enabled});
    await appHeartbeat();
    if (enabled && !local?.accessibility) {
      message("먼저 Android 설정 > 접근성에서 NOVA Android Control을 허용해야 합니다.");
    } else {
      message(enabled ? "휴대폰 제어 스위치 켜짐" : "휴대폰 제어 중지됨");
    }
  } catch (error) {
    $("androidLocalToggle").checked = !enabled;
    message("설정 실패: " + error.message);
  }
}

nativeOnlyUi();
$("androidLocalToggle")?.addEventListener("change", toggleLocal);
$("androidAccessibilitySettings")?.addEventListener("click", async () => {
  try {
    await nativePlugin.openAccessibilitySettings();
  } catch (error) {
    message("설정 화면을 열 수 없습니다: " + error.message);
  }
});
$("androidSendAction")?.addEventListener("click", sendRemote);
$("androidRefreshDevices")?.addEventListener("click", refreshDevices);
for (const button of document.querySelectorAll(".tab-button")) {
  button.addEventListener("click", () => {
    if (button.dataset.tab === "androidControlTab") refreshDevices();
  });
}
refreshDevices();
if (nativePlugin) {
  pollDevice();
  setInterval(pollDevice, 3500);
}
setInterval(() => {
  if (document.visibilityState !== "hidden") {
    refreshDevices();
    checkJob();
  }
}, 7000);
