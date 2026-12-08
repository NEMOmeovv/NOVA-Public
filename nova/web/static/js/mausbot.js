import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);
const notice = (message) => { $("mausbotStatus").textContent = message; };
let current = null;

async function refresh() {
  try {
    current = await apiJson("/api/atlas/mausbot");
    $("mausbotEndpoint").value = current.endpoint;
    $("mausbotEnabled").checked = current.enabled;
    notice((current.configured ? "페어링 설정 저장됨" : "미설정") + " · " +
      (current.enabled ? "진단 허용" : "연결 꺼짐") + " · MCP 실행은 비활성화");
  } catch (error) { notice("조회 실패: " + error.message); }
}

async function save(enabled, forget = false) {
  const field = $("mausbotToken");
  const body = {endpoint: $("mausbotEndpoint").value, enabled};
  if (forget) body.token = "";
  else if (field.value) body.token = field.value;
  try {
    current = await apiJson("/api/atlas/mausbot", jsonOptions("POST", body));
    field.value = "";
    $("mausbotEnabled").checked = current.enabled;
    notice("설정 저장됨 · " + (current.enabled ? "진단 허용" : "연결 꺼짐"));
  } catch (error) {
    field.value = "";
    $("mausbotEnabled").checked = Boolean(current?.enabled);
    notice("설정 실패: " + error.message);
  }
}
$("mausbotSave").addEventListener("click", () => save($("mausbotEnabled").checked));
$("mausbotDisable").addEventListener("click", () => save(false));
$("mausbotForget").addEventListener("click", () => {
  if (confirm("MausBot 페어링 정보를 삭제할까요?")) save(false, true);
});
$("mausbotProbe").addEventListener("click", async () => {
  notice("로컬 서버 확인 중...");
  try {
    const result = await apiJson("/api/atlas/mausbot/probe", {method: "POST"});
    notice(result.message);
  } catch (error) { notice("확인 실패: " + error.message); }
});
refresh();
