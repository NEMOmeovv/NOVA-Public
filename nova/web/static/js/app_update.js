function getAndroidAppVersion() {
  const match = navigator.userAgent.match(
    /NOVA-Android\/([0-9]+(?:\.[0-9]+){0,3})-vc(\d+)/,
  );
  if (!match) return null;

  return {
    platform: "android",
    versionName: match[1],
    versionCode: Number(match[2]),
  };
}

async function sendAppHeartbeat(current) {
  try {
    await fetch("/api/devices/app-heartbeat", {
      method: "POST",
      credentials: "same-origin",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        platform: current.platform,
        version_name: current.versionName,
        version_code: current.versionCode,
      }),
    });
  } catch (_) {
    // 관리용 heartbeat 실패는 앱 사용을 방해하지 않습니다.
  }
}

function makeUpdateBanner(current, latest) {
  const banner = document.createElement("aside");
  banner.id = "novaAppUpdateBanner";
  banner.className = "app-update-banner";

  const copy = document.createElement("div");
  copy.className = "app-update-copy";

  const title = document.createElement("strong");
  title.textContent = `NOVA ${latest.version_name || "새 버전"} 업데이트`;

  const detail = document.createElement("small");
  detail.textContent =
    `현재 ${current.versionName} · 최신 ${latest.version_name || latest.version_code}`;

  copy.append(title, detail);

  const link = document.createElement("a");
  link.className = "app-update-action";
  link.href = latest.download_url;
  link.textContent = "업데이트";
  link.setAttribute("download", latest.filename || "NOVA-Android.apk");

  banner.append(copy, link);
  return banner;
}

async function checkAppUpdate() {
  const current = getAndroidAppVersion();
  if (!current) return;

  await sendAppHeartbeat(current);

  try {
    const response = await fetch("/api/app-builds", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!response.ok) return;

    const data = await response.json();
    const latest = data?.android;
    if (!latest?.ready || !latest.download_url) return;

    const latestCode = Number(latest.version_code);
    if (!Number.isFinite(latestCode) || latestCode <= current.versionCode) {
      return;
    }

    if (document.getElementById("novaAppUpdateBanner")) return;

    const banner = makeUpdateBanner(current, latest);
    const tabs = document.querySelector(".tabs");
    if (tabs) {
      tabs.insertAdjacentElement("afterend", banner);
    } else {
      document.querySelector("main")?.prepend(banner);
    }
  } catch (_) {
    // 업데이트 확인 실패는 본 기능 사용을 방해하지 않습니다.
  }
}

const currentApp = getAndroidAppVersion();
checkAppUpdate();
if (currentApp) {
  setInterval(() => sendAppHeartbeat(currentApp), 5 * 60 * 1000);
}
