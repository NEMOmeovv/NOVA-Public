import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);

const PLATFORM_LABELS = {
  windows: "Windows",
  android: "Android",
  ios_ipados: "iPhone / iPad",
  macos: "macOS",
  other: "기타",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function shortFingerprint(value) {
  if (!value) return "-";
  return value.slice(0, 16) + "…" + value.slice(-8);
}

function formatDate(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ko-KR");
}

function formatBytes(value) {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes <= 0) return "";
  if (bytes < 1024 * 1024) return Math.round(bytes / 1024) + " KB";
  return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

function configureAppDownload(platform, data) {
  const status = $(platform === "android" ? "androidAppBuildStatus" : "iosAppBuildStatus");
  const link = $(platform === "android" ? "androidAppDownload" : "iosAppDownload");
  if (!status || !link) return;

  const label = platform === "android" ? "APK 다운로드" : "IPA 다운로드";

  if (data?.ready && data.download_url) {
    const updated = data.updated_at
      ? new Date(data.updated_at * 1000).toLocaleString("ko-KR")
      : "";
    const size = formatBytes(data.size);
    const version = data.version_name
      ? `v${data.version_name}${data.version_code ? ` (${data.version_code})` : ""}`
      : "";
    status.textContent = [version, size, updated].filter(Boolean).join(" · ");
    link.href = data.download_url;
    link.textContent = label;
    link.classList.remove("disabled");
    link.setAttribute("aria-disabled", "false");
    return;
  }

  status.textContent = platform === "ios"
    ? "Mac/Xcode에서 서명된 IPA 빌드가 필요합니다."
    : "현재 배포 가능한 빌드가 없습니다.";
  link.removeAttribute("href");
  link.textContent = platform === "ios" ? "IPA 준비 중" : "APK 준비 중";
  link.classList.add("disabled");
  link.setAttribute("aria-disabled", "true");
}

async function refreshAppBuilds() {
  try {
    const data = await apiJson("/api/app-builds");
    configureAppDownload("android", data.android);
    configureAppDownload("ios", data.ios);
  } catch (error) {
    const androidStatus = $("androidAppBuildStatus");
    const iosStatus = $("iosAppBuildStatus");
    if (androidStatus) androidStatus.textContent = "앱 빌드 상태 확인 실패";
    if (iosStatus) iosStatus.textContent = "앱 빌드 상태 확인 실패";
  }
}

function renderIssuedResult(data) {
  const box = $("deviceIssuedResult");
  if (!box) return;

  box.classList.remove("hidden");
  box.innerHTML =
    '<div class="device-issued-title">인증서 발급 완료</div>' +
    '<div><strong>' + escapeHtml(data.name) + '</strong></div>' +
    '<div class="device-issued-warning">아래 비밀번호는 이번 발급에서만 표시됩니다. 인증서 파일과 함께 안전하게 보관하십시오.</div>' +
    '<div class="device-issued-row"><span>파일</span><code>' + escapeHtml(data.filename) + '</code></div>' +
    '<div class="device-issued-row"><span>비밀번호</span><code>' + escapeHtml(data.password || "없음") + '</code></div>' +
    '<a class="device-download-button" href="' + escapeHtml(data.download_url) + '">인증서 다운로드</a>';
}

function renderDevices(devices) {
  const list = $("deviceList");
  if (!list) return;

  if (!devices.length) {
    list.innerHTML = '<div class="device-empty">등록된 기기가 없습니다.</div>';
    return;
  }

  list.innerHTML = devices.map((device) => {
    const active = device.status === "active";
    const statusText = active ? "허용됨" : "폐기됨";
    const statusClass = active ? "device-active" : "device-revoked";
    const actions = active
      ? '<button type="button" data-device-reissue="' + escapeHtml(device.id) + '">인증서 재발급</button>' +
        '<button type="button" class="danger-button" data-device-revoke="' + escapeHtml(device.id) + '">기기 폐기</button>'
      : '<button type="button" data-device-reissue="' + escapeHtml(device.id) + '">기기 재등록</button>';

    const runtimeMeta = [
      device.app_version_name
        ? '앱 v' + escapeHtml(device.app_version_name) +
          (device.app_version_code != null
            ? ' (' + escapeHtml(device.app_version_code) + ')'
            : '')
        : '',
      device.last_seen_at
        ? '최근 앱 접속 ' + escapeHtml(formatDate(device.last_seen_at))
        : '',
      device.expires_at
        ? '인증서 만료 ' + escapeHtml(formatDate(device.expires_at))
        : '',
    ].filter(Boolean);

    const runtimeMetaHtml = runtimeMeta.length
      ? '<div class="device-meta device-runtime-meta">' +
        runtimeMeta.map((value) => '<span>' + value + '</span>').join('') +
        '</div>'
      : '';

    return (
      '<article class="device-item">' +
        '<div class="device-item-main">' +
          '<div class="device-item-title"><strong>' + escapeHtml(device.name) + '</strong>' +
          '<span class="device-status ' + statusClass + '">' + statusText + '</span></div>' +
          '<div class="device-meta"><span>' +
          escapeHtml(device.platform || PLATFORM_LABELS[device.platform_id] || "기타") +
          '</span><span>등록 ' + escapeHtml(formatDate(device.created_at)) + '</span></div>' +
          '<div class="device-fingerprint">SHA-256 · <code>' +
          escapeHtml(shortFingerprint(device.fingerprint)) + '</code></div>' +
          (device.revoked_at
            ? '<div class="device-meta">폐기 ' + escapeHtml(formatDate(device.revoked_at)) + '</div>'
            : '') +
          runtimeMetaHtml +
        '</div>' +
        '<div class="device-item-actions">' + actions + '</div>' +
      '</article>'
    );
  }).join("");

  for (const button of document.querySelectorAll("[data-device-revoke]")) {
    button.addEventListener("click", () => revokeDevice(button.dataset.deviceRevoke));
  }

  for (const button of document.querySelectorAll("[data-device-reissue]")) {
    button.addEventListener("click", () => reissueDevice(button.dataset.deviceReissue));
  }
}

async function refreshDevices() {
  const list = $("deviceList");
  if (list) list.textContent = "기기 목록 불러오는 중...";

  try {
    const data = await apiJson("/api/devices");
    renderDevices(data.devices || []);
  } catch (error) {
    if (list) list.textContent = "기기 목록 확인 실패: " + error.message;
  }
}

async function registerDevice() {
  const name = $("deviceName").value.trim();
  const platform = $("devicePlatform").value;
  const action = $("deviceRegisterAction");

  if (!name) {
    action.textContent = "기기 이름을 입력하십시오.";
    action.className = "api-key-action error";
    return;
  }

  action.textContent = "인증서 생성 중...";
  action.className = "api-key-action";

  try {
    const data = await apiJson(
      "/api/devices",
      jsonOptions("POST", {name, platform}),
    );

    $("deviceName").value = "";
    renderIssuedResult(data);
    action.textContent = "기기 등록 완료";
    action.className = "api-key-action valid";
    await refreshDevices();
  } catch (error) {
    action.textContent = "등록 실패: " + error.message;
    action.className = "api-key-action error";
  }
}

async function revokeDevice(deviceId) {
  if (!confirm("이 기기를 폐기할까요?\\n폐기하면 해당 인증서는 NOVA 접근에 사용할 수 없습니다.")) {
    return;
  }

  try {
    await apiJson(
      "/api/devices/" + deviceId + "/revoke",
      {method: "POST"},
    );
    await refreshDevices();
  } catch (error) {
    alert("기기 폐기 실패: " + error.message);
  }
}

async function reissueDevice(deviceId) {
  if (!confirm("이 기기의 인증서를 새로 발급할까요?\\n기존 인증서는 즉시 폐기됩니다.")) {
    return;
  }

  const action = $("deviceRegisterAction");
  action.textContent = "인증서 재발급 중...";
  action.className = "api-key-action";

  try {
    const data = await apiJson(
      "/api/devices/" + deviceId + "/reissue",
      {method: "POST"},
    );
    renderIssuedResult(data);
    action.textContent = "인증서 재발급 완료";
    action.className = "api-key-action valid";
    await refreshDevices();
  } catch (error) {
    action.textContent = "재발급 실패: " + error.message;
    action.className = "api-key-action error";
  }
}

const registerButton = $("deviceRegisterBtn");
if (registerButton) {
  registerButton.addEventListener("click", registerDevice);
}

for (const button of document.querySelectorAll(".tab-button")) {
  button.addEventListener("click", () => {
    if (button.dataset.tab === "devicesTab") {
      refreshDevices();
      refreshAppBuilds();
    }
  });
}

refreshDevices();
refreshAppBuilds();
