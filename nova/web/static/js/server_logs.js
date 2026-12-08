import {apiJson} from "./api.js";

const $ = (id) => document.getElementById(id);

async function loadServerLogs() {
  const output = $("serverLogsOutput");
  output.textContent = "로그 불러오는 중...";

  try {
    const data = await apiJson("/api/server-logs?lines=200");
    const sections = data.sections || [];

    if (!sections.length) {
      output.textContent = "표시할 서버 로그가 없습니다.";
      return;
    }

    const blocks = sections.map((section) => {
      const header = "===== " + section.source + " =====";
      return header + "\n" + section.lines.join("\n");
    });

    output.textContent = blocks.join("\n\n");
    output.scrollTop = output.scrollHeight;
  } catch (error) {
    output.textContent = "로그 조회 실패: " + error.message;
  }
}

function bindServerLogEvents() {
  const refreshButton = $("serverLogsRefreshBtn");
  refreshButton.addEventListener("click", loadServerLogs);

  for (const button of document.querySelectorAll(".tab-button")) {
    button.addEventListener("click", () => {
      if (button.dataset.tab === "serverLogsTab") {
        loadServerLogs();
      }
    });
  }
}

bindServerLogEvents();
