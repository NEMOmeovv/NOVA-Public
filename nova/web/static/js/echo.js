/** NOVA-authenticated ECHO workspace and one-time device certificate issuance. */
const $ = (id) => document.getElementById(id);
const navigation = document.querySelectorAll("[data-echo-tab]");

function showSection(section) {
  const browser = section !== "connection";
  $("echoBrowserPanel").classList.toggle("hidden", !browser);
  $("echoConnectionPanel").classList.toggle("hidden", browser);
  for (const node of navigation) {
    node.classList.toggle("active", node.dataset.echoTab === (browser ? "browser" : "connection"));
  }
  if (!browser) void refreshConnectionStatus();
  if (browser) void loadSharedTabs();
}
for (const node of navigation) {
  node.addEventListener("click", () => showSection(node.dataset.echoTab));
}

async function requestJson(path, options = {}) {
  const response = await fetch(path, {cache: "no-store", credentials: "same-origin", ...options});
  if (response.status === 401) {
    window.location.assign("/");
    throw new Error("NOVA 로그인이 필요합니다.");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "요청 실패 (" + response.status + ")");
  return data;
}

async function refreshWorkspaceStatus() {
  const badge = $("echoStatus");
  try {
    const data = await requestJson("/echo/workspace/health");
    badge.textContent = data.ok ? "ECHO 연결됨" : "ECHO 점검 필요";
    badge.dataset.ok = String(Boolean(data.ok));
  } catch (error) {
    badge.textContent = "연결 오류";
    badge.dataset.ok = "false";
  }
}
async function refreshConnectionStatus() {
  const box=$("echoSyncState");
  try {
    const health=await requestJson("/api/echo-profiles/health");
    const data=await requestJson("/api/echo-profiles/profiles");
    const select=$("echoProfileSelect");
    select.replaceChildren();
    const initial=document.createElement("option");
    initial.value="";
    initial.textContent=data.profiles.length?"NOVA Chromium에 연결할 프로필 선택":"연결된 ECHO 프로필이 없습니다";
    select.append(initial);
    for(const p of data.profiles) {
      const option=document.createElement("option");
      option.value=p.profile_key;
      option.textContent=p.label;
      option.selected=p.profile_key===data.active_profile_key;
      select.append(option);
    }
    const selected=data.profiles.find(p=>p.profile_key===data.active_profile_key);
    box.textContent=selected
      ? "NOVA 브라우저 탭 연결됨: "+selected.label+" · Google 로그인 불필요"
      : "동기화 서버 연결됨 · ECHO 앱에서 이메일 이름 프로필을 추가하고 기기를 승인하십시오.";
  }catch(error) {
    box.textContent="동기화 서버 확인 실패: "+error.message;
  }
}

$("echoPairForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const code=$("echoPairCode").value.trim().toUpperCase();
  if(!/^[A-HJ-NP-Z2-9]{8}$/.test(code)){
    $("echoPairFeedback").textContent="8자리 연결 코드를 확인하십시오.";
    return;
  }
  if(!confirm("이 ECHO 기기가 NOVA의 프로필별 탭을 동기화하도록 승인할까요?"))return;
  try {
    await requestJson("/api/echo-profiles/pair/approve",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({code}),
    });
    $("echoPairFeedback").textContent="승인 완료. Android ECHO에서 연결 상태를 확인합니다.";
    $("echoPairCode").value="";
    await refreshConnectionStatus();
  }catch(error){$("echoPairFeedback").textContent="승인 실패: "+error.message;}
});

$("echoProfileBindForm").addEventListener("submit",async e=>{
  e.preventDefault();
  const key=$("echoProfileSelect").value;
  if(!/^[0-9a-f]{64}$/.test(key))return;
  if(!confirm("현재 NOVA Chromium 탭을 선택한 프로필에 연결하시겠습니까?"))return;
  try {
    await requestJson("/api/echo-profiles/browser-binding",{
      method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({profile_key:key}),
    });
    $("echoProfileFeedback").textContent="해당 프로필에 NOVA Chromium이 연결됐습니다.";
    await refreshConnectionStatus();
    await loadSharedTabs();
  }catch(error){$("echoProfileFeedback").textContent="프로필 연결 실패: "+error.message;}
});
$("echoProfileUnbindBtn").addEventListener("click",async()=>{
  if(!confirm("NOVA Chromium의 프로필 연결을 해제할까요?"))return;
  try{
    await requestJson("/api/echo-profiles/browser-binding",{method:"DELETE"});
    await refreshConnectionStatus();
    await loadSharedTabs();
  }catch(error){alert("연결 해제 실패: "+error.message);}
});

async function loadSharedTabs() {
  const status = $("echoSharedStatus");
  const list = $("echoSharedList");
  if (!status || !list) return;
  try {
    const response = await requestJson("/api/echo-profiles/browser-tabs");
    const all = Array.isArray(response.tabs) ? response.tabs : [];
    status.textContent = "현재 또는 최근 동기화한 탭 " + all.length + "개 · " +
      (response.browser_linked ? "선택한 ECHO 프로필의 탭" : "NOVA 브라우저 프로필 연결 전");
    list.replaceChildren();
    if (!all.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "선택한 ECHO 프로필의 탭이 아직 없습니다. Android ECHO에서 프로필을 만들고 NOVA 동기화를 연결하십시오.";
      list.append(empty);
      return;
    }
    for (const tab of all) {
      const row = document.createElement("div");
      row.className = "echo-synced-tab";
      const info = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = tab.title || "새 탭";
      const address = document.createElement("small");
      address.textContent = tab.url || "";
      const device = document.createElement("small");
      device.textContent = tab.device_id === "nova-browser"
        ? "NOVA 내부 브라우저"
        : "연결된 Android 기기 · " + String(tab.device_id || "").slice(0, 8);
      info.append(title, address, device);
      const open = document.createElement("button");
      open.type = "button";
      open.textContent = tab.device_id === "nova-browser" ? "NOVA에서 보기" : "NOVA에서 열기";
      open.addEventListener("click", async () => {
        open.disabled = true;
        try {
          if (tab.device_id === "nova-browser") {
            // Existing Chromium workspace's own controls select current tabs.
            document.querySelector('[data-echo-tab="browser"]')?.click();
            $("echoWorkspace").src = "/echo/workspace/?target=" +
              encodeURIComponent(tab.tab_id);
            $("echoWorkspace").scrollIntoView({behavior: "smooth"});
          } else {
            await requestJson("/echo/workspace/api/browser/open", {
              method: "POST",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({url: tab.url}),
            });
            $("echoWorkspace").src = "/echo/workspace/?refresh=" + Date.now();
            await loadSharedTabs();
          }
        } catch (error) {
          alert("NOVA 브라우저에서 탭 열기 실패: " + error.message);
        } finally {
          open.disabled = false;
        }
      });
      row.append(info, open);
      list.append(row);
    }
  } catch (error) {
    status.textContent = "NOVA 공유 탭 확인 실패: " + error.message;
  }
}

$("echoSharedRefresh").addEventListener("click", loadSharedTabs);
$("echoReloadBtn").addEventListener("click", () => {
  const frame = $("echoWorkspace");
  frame.src = "/echo/workspace/?reload=" + Date.now();
  void refreshWorkspaceStatus();
});
$("echoConnectionRefresh").addEventListener("click", refreshConnectionStatus);

$("echoDeviceForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = $("echoDeviceName").value.trim();
  const platform = $("echoDevicePlatform").value;
  if (!name) return;
  const button = $("echoDeviceIssueBtn");
  const info = $("echoDeviceFeedback");
  if (!window.confirm("NOVA 접근 권한을 부여하는 인증서를 새 기기에 발급하시겠습니까?")) return;
  button.disabled = true;
  info.textContent = "기기 인증서를 발급하는 중입니다.";
  $("echoIssued").classList.add("hidden");
  $("echoIssuedPassword").textContent = "";
  try {
    const result = await requestJson("/api/devices", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({name, platform}),
    });
    $("echoIssuedFile").textContent = result.filename || "인증서";
    $("echoIssuedPassword").textContent = result.password || "암호 없음";
    const address = new URL(result.download_url || "", location.origin);
    // The download link must remain an authenticated NOVA same-origin route.
    if (address.origin !== location.origin ||
        !/^\/api\/devices\/[a-f0-9]{32}\/download$/.test(address.pathname)) {
      throw new Error("예상하지 못한 인증서 다운로드 주소입니다.");
    }
    $("echoCertificateDownload").href = address.pathname;
    $("echoIssued").classList.remove("hidden");
    info.textContent = "발급이 완료되었습니다. 암호를 저장하고 인증서를 다운로드하십시오.";
    $("echoDeviceName").value = "";
  } catch (error) {
    info.textContent = "인증서 발급 실패: " + error.message;
    $("echoIssuedPassword").textContent = "";
  } finally {
    button.disabled = false;
  }
});
$("echoLogoutBtn").addEventListener("click", async () => {
  try { await requestJson("/auth/logout", {method: "POST"}); }
  finally { window.location.assign("/"); }
});
void refreshWorkspaceStatus();
void loadSharedTabs();
setInterval(() => {
  if (!$("echoBrowserPanel").classList.contains("hidden")) void loadSharedTabs();
}, 15000);
if (window.location.hash === "#connection") showSection("connection");
