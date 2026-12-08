/** ATLAS standalone dashboard: read-only catalog and connection status. */
import {apiJson} from "./api.js";

const $ = (id) => document.getElementById(id);
const STAGE = {
  configured: "인증키 설정됨",
  needs_key: "인증키 미설정",
  integration: "개발 · 검증 중",
  planned: "미구현",
  research: "기술 조사",
};

function renderOverview(data) {
  const entries = [
    ["독립 ATLAS 서버", data.independent_runtime?.connected ? "정상 연결" : "오프라인"],
    ["Windows Worker", data.worker?.online ? "연결됨" : "연결 안 됨"],
    ["API 연결 키", `${data.connections?.configured ?? 0} / ${data.connections?.available ?? 0}`],
    ["Android 앱", `${data.android?.online ?? 0}대 온라인`],
    ["Android 제어 가능", `${data.android?.ready ?? 0}대`],
  ];
  const parent = $("atlasOverviewStats");
  parent.replaceChildren();
  for (const [name, value] of entries) {
    const card = document.createElement("div");
    card.className = "atlas-metric";
    const label = document.createElement("span");
    label.textContent = name;
    const result = document.createElement("strong");
    result.textContent = value;
    card.append(label, result);
    parent.append(card);
  }
}

function renderCatalog(data) {
  const tools = data.tools || [];
  for (const id of ["atlasToolCatalog", "atlasCatalogPreview"]) {
    const container = $(id);
    if (!container) continue;
    container.replaceChildren();
    for (const tool of tools) {
      const item = document.createElement("article");
      item.className = "atlas-tool";
      const title = document.createElement("strong");
      title.textContent = tool.name;
      const meta = document.createElement("small");
      meta.textContent = `${tool.group} · ${STAGE[tool.stage] || "상태 미확인"}`;
      const description = document.createElement("p");
      description.textContent = tool.description;
      item.append(title, meta, description);
      container.append(item);
    }
  }
}

async function refreshAtlas() {
  try {
    const [overview, catalog] = await Promise.all([
      apiJson("/api/atlas/overview"),
      apiJson("/api/atlas/catalog"),
    ]);
    renderOverview(overview);
    renderCatalog(catalog);
    $("atlasOverviewMessage").textContent =
      "API 인증 정보 원문은 화면으로 전송하지 않습니다. 실제 비밀 저장소 이전은 후속 단계입니다.";
  } catch (error) {
    $("atlasOverviewMessage").textContent = "ATLAS 조회 실패: " + error.message;
  }
}

async function probeWorker() {
  const target = $("atlasOverviewMessage");
  const button = $("atlasProbeBtn");
  button.disabled = true;
  target.textContent = "Windows ATLAS Worker 진단 요청 중...";
  try {
    const task = await apiJson("/api/atlas/diagnose", {method: "POST"});
    target.textContent = "진단 작업 등록: " + task.command_id.slice(0, 14) + "…";
    for (let tries = 0; tries < 7; tries++) {
      await new Promise(resolve => setTimeout(resolve, 1500));
      const response = await apiJson("/api/atlas/jobs/" + encodeURIComponent(task.command_id));
      if (response.status !== "pending") {
        target.textContent = response.status === "completed"
          ? "Windows Worker 진단 완료 · 장치 연결과 실행 상태를 확인했습니다."
          : "Windows Worker 진단 결과: " + (response.status || "확인 실패");
        await refreshAtlas();
        return;
      }
    }
    target.textContent = "Worker 응답 대기 중 · 연결 상태를 확인하십시오.";
  } catch (error) {
    target.textContent = "Worker 진단 요청 실패: " + error.message;
  } finally {
    button.disabled = false;
  }
}

$("atlasRefreshBtn")?.addEventListener("click", refreshAtlas);
$("atlasProbeBtn")?.addEventListener("click", probeWorker);
$("logoutBtn")?.addEventListener("click", async () => {
  try {
    await apiJson("/auth/logout", {method: "POST"});
    location.href = "/";
  } catch (error) {
    $("atlasOverviewMessage").textContent = "로그아웃 실패: " + error.message;
  }
});
refreshAtlas();
