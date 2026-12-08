import {apiJson, jsonOptions} from "./api.js";

const $ = (id) => document.getElementById(id);

let documentIndex = [];
let currentDocument = null;
let currentRawMode = false;
let graphData = null;
let compareData = null;
let hunkStates = new Map();
let aiFormats = [];
let aiGeneratedNote = null;

const STATUS_LABELS = {
  "local-new": "로컬에만 있음",
  "remote-new": "원격에만 있음",
  "local-newer": "로컬 변경",
  "remote-newer": "원격 변경",
  "local-deleted": "로컬에서 삭제",
  "remote-deleted": "원격에서 삭제",
  "conflict": "충돌",
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function setLucidView(name) {
  for (const button of document.querySelectorAll(".lucid-nav-btn")) {
    button.classList.toggle("active", button.dataset.lucidView === name);
  }
  $("lucidDocumentsView").classList.toggle("hidden", name !== "documents");
  $("lucidAiView").classList.toggle("hidden", name !== "ai");
  $("lucidGraphView").classList.toggle("hidden", name !== "graph");
  $("lucidSyncView").classList.toggle("hidden", name !== "sync");
  if (name === "ai" && !aiFormats.length) loadAiFormats();
  if (name === "graph" && !graphData) loadGraph();
  if (name === "sync") refreshLucidSyncStatus();
}

function renderLucidStatus(data) {
  const badge = $("lucidVaultBadge");
  badge.textContent = data.reachable
    ? "Vault 연결됨 · Markdown " + (data.markdown_files ?? 0) + "개"
    : "Vault 연결 안됨";
  badge.classList.toggle("ok", Boolean(data.reachable));
  badge.classList.toggle("error", !data.reachable);
  $("lucidConfiguredPath").textContent = data.vault_path
    ? "현재 경로: " + data.vault_path
    : "현재 경로: 미설정";
}

function renderLucidSyncStatus(data) {
  const token = data.token_configured ? "Token 연결됨" : "Token 미설정";
  const syncEngine = data.native_git ? "Native Git" : token;
  const last = data.last_sync_at || "수동 동기화 기록 없음";
  const auto = data.conversation_autocommit || {};
  const autoText = auto.enabled
    ? `대화 자동 커밋 ON · 대기 ${auto.pending ?? 0}개`
    : "대화 자동 커밋 OFF";
  const pull = auto.periodic_pull || {};
  const pullMinutes = Math.max(
    1,
    Math.round((pull.interval_seconds || 600) / 60),
  );
  const pullText = pull.enabled
    ? `NOVA 최신화 · Safe Pull ${pullMinutes}분 주기`
    : "NOVA 주기 Pull OFF";
  const badge = $("lucidSyncBadge");
  badge.textContent =
    "GitHub " + syncEngine + " · " + autoText + " · " + pullText;
  badge.classList.toggle(
    "ok",
    Boolean((data.native_git || data.token_configured) && auto.enabled),
  );
  $("lucidSyncStatus").textContent =
    data.owner + "/" + data.repo + " · " + data.branch +
    " · " + syncEngine +
    " · " + autoText +
    " · " + pullText +
    " · 전체 Vault Upload/병합은 수동" +
    " · 최근: " + last +
    (pull.last_pull_error ? " · Pull 오류: " + pull.last_pull_error : "");
  const syncDisabled = !(data.native_git || data.token_configured);
  $("lucidCompareBtn").disabled = syncDisabled;
  $("lucidPushBtn").disabled = syncDisabled;
  $("lucidPullBtn").disabled = syncDisabled;
  $("lucidGithubTokenTestBtn").disabled = !data.token_configured && !data.native_git;
  $("lucidGithubTokenClearBtn").disabled = !data.token_configured;
}

async function refreshLucidStatus() {
  try {
    renderLucidStatus(await apiJson("/api/lucid/status"));
  } catch (error) {
    $("lucidVaultBadge").textContent = "Vault 상태 확인 실패";
    $("lucidVaultBadge").classList.add("error");
  }
}

async function refreshLucidSyncStatus() {
  try {
    renderLucidSyncStatus(await apiJson("/api/lucid/sync/status"));
  } catch (error) {
    $("lucidSyncStatus").textContent = "GitHub 상태 확인 실패: " + error.message;
  }
}

async function testLucid() {
  $("lucidAction").textContent = "로컬 Vault 확인 중...";
  try {
    const data = await apiJson("/api/lucid/test", {method: "POST"});
    renderLucidStatus(data);
    $("lucidAction").textContent = data.message;
  } catch (error) {
    $("lucidAction").textContent = "로컬 Vault 확인 실패: " + error.message;
  }
}

async function saveGithubToken() {
  const token = $("lucidGithubToken").value.trim();
  if (!token) {
    $("lucidAction").textContent = "GitHub Token을 입력하십시오.";
    return;
  }
  $("lucidGithubTokenSaveBtn").disabled = true;
  try {
    const data = await apiJson("/api/lucid/sync/token", jsonOptions("POST", {token}));
    $("lucidGithubToken").value = "";
    renderLucidSyncStatus(data);
    $("lucidAction").textContent = "GitHub Token 저장 완료";
  } catch (error) {
    $("lucidAction").textContent = "Token 저장 실패: " + error.message;
  } finally {
    $("lucidGithubTokenSaveBtn").disabled = false;
  }
}

async function testGithub() {
  $("lucidAction").textContent = "GitHub 연결 확인 중...";
  try {
    const data = await apiJson("/api/lucid/sync/test", {method: "POST"});
    renderLucidSyncStatus(data);
    $("lucidAction").textContent = data.message;
  } catch (error) {
    $("lucidAction").textContent = "GitHub 연결 실패: " + error.message;
  }
}

async function clearGithubToken() {
  if (!confirm("NOVA에 저장된 LUCID GitHub Token을 삭제할까요?")) return;
  try {
    renderLucidSyncStatus(await apiJson("/api/lucid/sync/token", {method: "DELETE"}));
    $("lucidAction").textContent = "GitHub Token을 삭제했습니다.";
  } catch (error) {
    $("lucidAction").textContent = "Token 삭제 실패: " + error.message;
  }
}

function buildFileTree(files) {
  const root = {dirs: new Map(), files: []};
  for (const file of files) {
    const parts = file.path.split("/");
    let node = root;
    for (const part of parts.slice(0, -1)) {
      if (!node.dirs.has(part)) node.dirs.set(part, {dirs: new Map(), files: []});
      node = node.dirs.get(part);
    }
    node.files.push(file);
  }
  return root;
}

function fileIcon(file) {
  if (file.extension === ".md") return "◇";
  if (file.extension === ".canvas") return "▦";
  if (file.extension === ".base") return "▤";
  if (file.extension === ".svg") return "◫";
  if (file.extension === ".inklayer" || file.extension === ".lucid-drawing") return "✎";
  return "·";
}

function renderFileTreeNode(node, container, depth = 0) {
  const dirs = [...node.dirs.entries()].sort((a, b) => a[0].localeCompare(b[0], "ko"));
  for (const [name, child] of dirs) {
    const details = document.createElement("details");
    details.className = "tree-folder";
    details.open = depth < 1;
    const summary = document.createElement("summary");
    summary.textContent = name;
    details.appendChild(summary);
    const inner = document.createElement("div");
    inner.className = "tree-folder-children";
    renderFileTreeNode(child, inner, depth + 1);
    details.appendChild(inner);
    container.appendChild(details);
  }

  for (const file of node.files.sort((a, b) => a.name.localeCompare(b.name, "ko"))) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tree-file";
    button.dataset.path = file.path;
    const icon = document.createElement("span");
    icon.className = "tree-file-icon";
    icon.textContent = fileIcon(file);
    const label = document.createElement("span");
    label.textContent = file.name;
    button.append(icon, label);
    button.addEventListener("click", () => openDocument(file.path));
    container.appendChild(button);
  }
}

function renderDocumentTree(filter = "") {
  const target = $("lucidDocumentTree");
  target.replaceChildren();
  const query = filter.trim().toLocaleLowerCase("ko");
  const filtered = query
    ? documentIndex.filter((file) =>
        file.path.toLocaleLowerCase("ko").includes(query) ||
        file.title.toLocaleLowerCase("ko").includes(query))
    : documentIndex;
  if (!filtered.length) {
    target.textContent = "일치하는 문서가 없습니다.";
    return;
  }
  renderFileTreeNode(buildFileTree(filtered), target);
}

async function loadDocuments() {
  $("lucidDocumentTree").textContent = "문서 불러오는 중...";
  try {
    const data = await apiJson("/api/lucid/documents");
    documentIndex = data.files || [];
    renderDocumentTree($("lucidDocumentSearch").value);
  } catch (error) {
    $("lucidDocumentTree").textContent = "문서 목록 실패: " + error.message;
  }
}

function resolveWikiPath(target) {
  const cleaned = String(target || "").split("|", 1)[0].split("#", 1)[0].trim().replaceAll("\\\\", "/");
  if (!cleaned) return null;
  const direct = cleaned.toLocaleLowerCase("ko").endsWith(".md") ? cleaned : cleaned + ".md";
  let match = documentIndex.find(
    (file) => file.path.toLocaleLowerCase("ko") === direct.toLocaleLowerCase("ko"),
  );
  if (match) return match.path;
  const stem = cleaned.split("/").pop().replace(/\.md$/i, "").toLocaleLowerCase("ko");
  const matches = documentIndex.filter(
    (file) => file.extension === ".md" && file.title.toLocaleLowerCase("ko") === stem,
  );
  return matches.length === 1 ? matches[0].path : null;
}

function renderInlineMarkdown(text) {
  let html = escapeHtml(text);
  html = html.replace(
    /\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|([^\]]+))?\]\]/g,
    (_, target, alias) =>
      '<a href="#" class="wiki-link" data-wiki="' + escapeHtml(target) + '">' +
      escapeHtml(alias || target) + "</a>",
  );
  html = html.replace(
    /\[([^\]]+)\]\(([^)]+\.md(?:#[^)]+)?)\)/gi,
    (_, label, target) =>
      '<a href="#" class="wiki-link" data-wiki="' + escapeHtml(target) + '">' +
      escapeHtml(label) + "</a>",
  );
  html = html
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return html;
}

function renderMarkdown(text) {
  const lines = String(text || "").replaceAll("\r\n", "\n").split("\n");
  const out = [];
  let inList = false;
  let inFrontmatter = lines[0] && lines[0].trim() === "---";

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (inFrontmatter) {
      if (i > 0 && line.trim() === "---") inFrontmatter = false;
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      if (inList) {
        out.push("</ul>");
        inList = false;
      }
      const level = heading[1].length;
      out.push("<h" + level + ">" + renderInlineMarkdown(heading[2]) + "</h" + level + ">");
      continue;
    }

    const list = line.match(/^\s*[-*+]\s+(.+)$/);
    if (list) {
      if (!inList) {
        out.push("<ul>");
        inList = true;
      }
      out.push("<li>" + renderInlineMarkdown(list[1]) + "</li>");
      continue;
    }

    if (inList) {
      out.push("</ul>");
      inList = false;
    }

    if (/^\s*---+\s*$/.test(line)) out.push("<hr>");
    else if (/^>\s?/.test(line)) out.push("<blockquote>" + renderInlineMarkdown(line.replace(/^>\s?/, "")) + "</blockquote>");
    else if (!line.trim()) out.push("");
    else out.push("<p>" + renderInlineMarkdown(line) + "</p>");
  }

  if (inList) out.push("</ul>");
  return out.join("\n");
}

function selectedAiFormat() {
  return aiFormats.find((item) => item.id === $("lucidAiFormat").value) || null;
}

function updateAiFormatHelp() {
  const item = selectedAiFormat();
  $("lucidAiFormatHelp").textContent = item
    ? item.description + " · 저장 위치: " + item.folder
    : "";
}

async function loadAiFormats() {
  $("lucidAiFormat").replaceChildren();
  $("lucidAiAction").textContent = "생성 형식 불러오는 중...";
  try {
    const data = await apiJson("/api/lucid/ai/formats");
    aiFormats = data.formats || [];

    for (const item of aiFormats) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = item.label;
      $("lucidAiFormat").appendChild(option);
    }

    updateAiFormatHelp();
    $("lucidAiAction").textContent = "";
  } catch (error) {
    $("lucidAiAction").textContent =
      "생성 형식 로드 실패: " + error.message;
  }
}

function renderAiPreview() {
  const markdown = $("lucidAiMarkdown").value;
  const viewer = $("lucidAiRendered");
  if (!markdown.trim()) {
    viewer.classList.add("empty-view");
    viewer.textContent = "생성된 Markdown 미리보기가 여기에 표시됩니다.";
    $("lucidAiSaveBtn").disabled = true;
    return;
  }

  viewer.classList.remove("empty-view");
  viewer.innerHTML = renderMarkdown(markdown);
  $("lucidAiSaveBtn").disabled = !aiGeneratedNote;
}

async function generateAiNote() {
  const format = $("lucidAiFormat").value;
  const prompt = $("lucidAiPrompt").value.trim();
  if (!format) {
    $("lucidAiAction").textContent = "생성 형식을 선택하십시오.";
    return;
  }
  if (!prompt) {
    $("lucidAiAction").textContent = "정리할 내용을 입력하십시오.";
    $("lucidAiPrompt").focus();
    return;
  }

  $("lucidAiGenerateBtn").disabled = true;
  $("lucidAiSaveBtn").disabled = true;
  $("lucidAiAction").textContent =
    "LLM이 구조화 데이터를 생성하고 있습니다...";

  try {
    const data = await apiJson(
      "/api/lucid/ai/generate",
      jsonOptions("POST", {format, prompt}),
    );
    aiGeneratedNote = data;
    $("lucidAiMarkdown").value = data.markdown || "";
    $("lucidAiProvider").textContent =
      "Provider · " + (data.provider || "unknown");
    $("lucidAiTarget").textContent =
      (data.format_label || format) +
      " · " +
      (data.target_folder || "");
    $("lucidAiAction").textContent =
      "형식 검증 완료 · 저장 전에 Markdown을 수정할 수 있습니다.";
    renderAiPreview();
  } catch (error) {
    aiGeneratedNote = null;
    $("lucidAiAction").textContent =
      "생성 실패: " + error.message;
    $("lucidAiSaveBtn").disabled = true;
  } finally {
    $("lucidAiGenerateBtn").disabled = false;
  }
}

async function saveAiNote() {
  if (!aiGeneratedNote) {
    $("lucidAiAction").textContent = "먼저 문서를 생성하십시오.";
    return;
  }

  const markdown = $("lucidAiMarkdown").value.trim();
  if (!markdown) {
    $("lucidAiAction").textContent = "저장할 Markdown이 없습니다.";
    return;
  }

  $("lucidAiSaveBtn").disabled = true;
  $("lucidAiAction").textContent = "LUCID에 저장 중...";

  try {
    const title = aiGeneratedNote.data?.title || null;
    const result = await apiJson(
      "/api/lucid/ai/save",
      jsonOptions("POST", {
        format: aiGeneratedNote.format,
        markdown,
        title,
      }),
    );

    $("lucidAiAction").textContent =
      "저장 완료 · " + result.path;

    await Promise.all([
      loadDocuments(),
      loadGraph(),
      refreshLucidStatus(),
    ]);

    setLucidView("documents");
    await openDocument(result.path);
  } catch (error) {
    $("lucidAiAction").textContent =
      "저장 실패: " + error.message;
    $("lucidAiSaveBtn").disabled = false;
  }
}

function clearAiNote() {
  aiGeneratedNote = null;
  $("lucidAiPrompt").value = "";
  $("lucidAiMarkdown").value = "";
  $("lucidAiProvider").textContent = "";
  $("lucidAiTarget").textContent = "생성 전";
  $("lucidAiAction").textContent = "";
  renderAiPreview();
}

function attachWikiHandlers() {
  for (const link of $("lucidDocumentViewer").querySelectorAll(".wiki-link")) {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      const target = resolveWikiPath(link.dataset.wiki);
      if (target) openDocument(target);
    });
  }
}

function highlightSelectedFile(path) {
  for (const button of document.querySelectorAll(".tree-file")) {
    button.classList.toggle("active", button.dataset.path === path);
  }
}

function displayCurrentDocument() {
  if (!currentDocument) return;
  const viewer = $("lucidDocumentViewer");
  viewer.classList.remove("empty-view");
  $("lucidDocumentTitle").textContent = currentDocument.title;
  $("lucidDocumentPath").textContent = currentDocument.path;
  $("lucidRawToggleBtn").disabled = false;
  $("lucidRawToggleBtn").textContent = currentRawMode ? "미리보기" : "원문 보기";

  if (currentRawMode || currentDocument.kind !== "markdown") {
    viewer.innerHTML = '<pre class="raw-document">' + escapeHtml(currentDocument.content) + "</pre>";
  } else {
    viewer.innerHTML = renderMarkdown(currentDocument.content);
    attachWikiHandlers();
  }
  highlightSelectedFile(currentDocument.path);
}

async function openDocument(path) {
  $("lucidDocumentTitle").textContent = "불러오는 중...";
  $("lucidDocumentPath").textContent = path;
  try {
    currentDocument = await apiJson(
      "/api/lucid/documents/read",
      jsonOptions("POST", {path, max_chars: 160000}),
    );
    currentRawMode = false;
    displayCurrentDocument();
  } catch (error) {
    $("lucidDocumentTitle").textContent = "문서를 열 수 없습니다";
    $("lucidDocumentViewer").textContent = error.message;
  }
}

function computeGraphLayout(nodes, edges, width, height) {
  const placed = nodes.map((node, index) => {
    const angle = (Math.PI * 2 * index) / Math.max(nodes.length, 1);
    const radius = Math.min(width, height) * 0.32;
    return {
      ...node,
      x: width / 2 + Math.cos(angle) * radius,
      y: height / 2 + Math.sin(angle) * radius,
      vx: 0,
      vy: 0,
    };
  });

  const map = new Map(placed.map((node) => [node.id, node]));
  const links = edges
    .map((edge) => ({a: map.get(edge.source), b: map.get(edge.target)}))
    .filter((edge) => edge.a && edge.b);

  for (let step = 0; step < 180; step++) {
    for (let i = 0; i < placed.length; i++) {
      for (let j = i + 1; j < placed.length; j++) {
        const a = placed[i];
        const b = placed[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        const d2 = Math.max(dx * dx + dy * dy, 80);
        const d = Math.sqrt(d2);
        const force = 9000 / d2;
        dx /= d;
        dy /= d;
        a.vx -= dx * force;
        a.vy -= dy * force;
        b.vx += dx * force;
        b.vy += dy * force;
      }
    }

    for (const link of links) {
      const dx = link.b.x - link.a.x;
      const dy = link.b.y - link.a.y;
      const d = Math.max(Math.sqrt(dx * dx + dy * dy), 1);
      const force = (d - 145) * 0.012;
      const ux = dx / d;
      const uy = dy / d;
      link.a.vx += ux * force;
      link.a.vy += uy * force;
      link.b.vx -= ux * force;
      link.b.vy -= uy * force;
    }

    for (const node of placed) {
      node.vx += (width / 2 - node.x) * 0.0009;
      node.vy += (height / 2 - node.y) * 0.0009;
      node.vx *= 0.82;
      node.vy *= 0.82;
      node.x = Math.max(45, Math.min(width - 45, node.x + node.vx));
      node.y = Math.max(45, Math.min(height - 45, node.y + node.vy));
    }
  }

  return {nodes: placed, map};
}

function renderGraph(filter = "") {
  const svg = $("lucidGraphSvg");
  svg.replaceChildren();
  if (!graphData || !graphData.nodes || !graphData.nodes.length) return;

  const ns = "http://www.w3.org/2000/svg";
  const width = 1000;
  const height = 680;
  const layout = computeGraphLayout(graphData.nodes, graphData.edges, width, height);
  const query = filter.trim().toLocaleLowerCase("ko");

  for (const edge of graphData.edges) {
    const a = layout.map.get(edge.source);
    const b = layout.map.get(edge.target);
    if (!a || !b) continue;
    const line = document.createElementNS(ns, "line");
    line.setAttribute("x1", a.x);
    line.setAttribute("y1", a.y);
    line.setAttribute("x2", b.x);
    line.setAttribute("y2", b.y);
    line.classList.add("graph-edge");
    svg.appendChild(line);
  }

  for (const node of layout.nodes) {
    const group = document.createElementNS(ns, "g");
    group.classList.add("graph-node");
    if (query && !node.title.toLocaleLowerCase("ko").includes(query)) {
      group.classList.add("dimmed");
    }

    const circle = document.createElementNS(ns, "circle");
    const radius = Math.max(7, Math.min(18, 8 + (node.degree || 0) * 1.8));
    circle.setAttribute("cx", node.x);
    circle.setAttribute("cy", node.y);
    circle.setAttribute("r", radius);

    const label = document.createElementNS(ns, "text");
    label.setAttribute("x", node.x);
    label.setAttribute("y", node.y + radius + 15);
    label.setAttribute("text-anchor", "middle");
    label.textContent = node.title;

    const title = document.createElementNS(ns, "title");
    title.textContent = node.title + "\n연결 " + (node.degree || 0) + "개";

    group.append(circle, label, title);
    group.addEventListener("click", () => {
      setLucidView("documents");
      openDocument(node.id);
    });
    svg.appendChild(group);
  }
}

async function loadGraph() {
  $("lucidGraphStats").textContent = "그래프 불러오는 중...";
  try {
    graphData = await apiJson("/api/lucid/graph");
    $("lucidGraphStats").textContent =
      "노트 " + graphData.node_count + "개 · 연결 " + graphData.edge_count + "개";
    renderGraph($("lucidGraphSearch").value);
  } catch (error) {
    $("lucidGraphStats").textContent = "그래프 실패: " + error.message;
  }
}

function createVersionPane(label, side) {
  const pane = document.createElement("div");
  pane.className = "version-pane";
  const heading = document.createElement("strong");
  heading.textContent = label + (side.exists ? " · " + side.size + " bytes" : " · 없음");
  const pre = document.createElement("pre");
  pre.textContent = side.exists
    ? (side.preview !== null ? side.preview : "[미리보기를 제공할 수 없는 파일]")
    : "[파일 없음]";
  pane.append(heading, pre);
  return pane;
}


function buildLineDiffSegments(localText, remoteText) {
  const localLines = String(localText ?? "").replaceAll("\r\n", "\n").split("\n");
  const remoteLines = String(remoteText ?? "").replaceAll("\r\n", "\n").split("\n");
  const n = localLines.length;
  const m = remoteLines.length;

  if (n * m > 1200000) {
    return [{
      type: "change",
      localLines,
      remoteLines,
      localStart: 1,
      remoteStart: 1,
      choice: null,
    }];
  }

  const dp = Array.from({length: n + 1}, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = localLines[i] === remoteLines[j]
        ? dp[i + 1][j + 1] + 1
        : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const segments = [];
  let localLine = 1;
  let remoteLine = 1;

  function ensureSegment(type) {
    let segment = segments[segments.length - 1];
    if (!segment || segment.type !== type) {
      segment = type === "common"
        ? {type: "common", lines: []}
        : {
            type: "change",
            localLines: [],
            remoteLines: [],
            localStart: localLine,
            remoteStart: remoteLine,
            choice: null,
          };
      segments.push(segment);
    }
    return segment;
  }

  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (localLines[i] === remoteLines[j]) {
      ensureSegment("common").lines.push(localLines[i]);
      i++;
      j++;
      localLine++;
      remoteLine++;
      continue;
    }

    if (dp[i + 1][j] >= dp[i][j + 1]) {
      ensureSegment("change").localLines.push(localLines[i]);
      i++;
      localLine++;
    } else {
      ensureSegment("change").remoteLines.push(remoteLines[j]);
      j++;
      remoteLine++;
    }
  }

  while (i < n) {
    ensureSegment("change").localLines.push(localLines[i++]);
    localLine++;
  }
  while (j < m) {
    ensureSegment("change").remoteLines.push(remoteLines[j++]);
    remoteLine++;
  }

  return segments;
}

function composeHunkResult(state, includeMarkers = true) {
  const lines = [];
  let number = 0;

  for (const segment of state.segments) {
    if (segment.type === "common") {
      lines.push(...segment.lines);
      continue;
    }

    number++;
    if (segment.choice === "local") {
      lines.push(...segment.localLines);
    } else if (segment.choice === "remote") {
      lines.push(...segment.remoteLines);
    } else if (segment.choice === "both") {
      lines.push(...segment.localLines, ...segment.remoteLines);
    } else if (includeMarkers) {
      lines.push(
        "<<<<<<< 선택 필요 · 블록 " + number,
        ...segment.localLines,
        "=======",
        ...segment.remoteLines,
        ">>>>>>> GitHub",
      );
    }
  }

  return lines.join("\n");
}

function updateHunkResult(state) {
  const unresolved = state.segments.filter(
    (segment) => segment.type === "change" && !segment.choice,
  ).length;
  state.counter.textContent = unresolved
    ? "미해결 블록 " + unresolved + "개"
    : "모든 블록 선택 완료";
  state.counter.classList.toggle("resolved", unresolved === 0);
  state.result.value = composeHunkResult(state, true);
}

function setAllHunkChoices(state, choice) {
  for (const segment of state.segments) {
    if (segment.type === "change") segment.choice = choice;
  }
  for (const hunk of state.container.querySelectorAll(".diff-hunk")) {
    for (const button of hunk.querySelectorAll(".hunk-choice-btn")) {
      button.classList.toggle("active", button.dataset.choice === choice);
    }
  }
  updateHunkResult(state);
}

function renderHunkMerge(change, container) {
  const segments = buildLineDiffSegments(change.local.preview, change.remote.preview);
  const initialChoice = ["local", "remote"].includes(change.default_choice)
    ? change.default_choice
    : null;

  for (const segment of segments) {
    if (segment.type === "change") segment.choice = initialChoice;
  }

  container.replaceChildren();

  const toolbar = document.createElement("div");
  toolbar.className = "hunk-toolbar";

  const toolbarLabel = document.createElement("strong");
  toolbarLabel.textContent = "블록별 병합";

  const controls = document.createElement("div");
  controls.className = "hunk-toolbar-controls";

  const allLocal = document.createElement("button");
  allLocal.type = "button";
  allLocal.textContent = "모두 로컬";

  const allRemote = document.createElement("button");
  allRemote.type = "button";
  allRemote.textContent = "모두 GitHub";

  const counter = document.createElement("span");
  counter.className = "hunk-counter";

  controls.append(allLocal, allRemote, counter);
  toolbar.append(toolbarLabel, controls);
  container.appendChild(toolbar);

  const hunkList = document.createElement("div");
  hunkList.className = "hunk-list";
  container.appendChild(hunkList);

  let hunkNumber = 0;
  for (const segment of segments) {
    if (segment.type !== "change") continue;
    hunkNumber++;

    const hunk = document.createElement("section");
    hunk.className = "diff-hunk";

    const header = document.createElement("div");
    header.className = "diff-hunk-header";

    const title = document.createElement("strong");
    const localEnd = segment.localStart + Math.max(segment.localLines.length - 1, 0);
    const remoteEnd = segment.remoteStart + Math.max(segment.remoteLines.length - 1, 0);
    title.textContent =
      "변경 블록 " + hunkNumber +
      " · 로컬 " + segment.localStart + "-" + localEnd +
      " / GitHub " + segment.remoteStart + "-" + remoteEnd;

    const actions = document.createElement("div");
    actions.className = "hunk-actions";
    for (const pair of [
      ["local", "로컬 수락"],
      ["remote", "GitHub 수락"],
      ["both", "둘 다"],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "hunk-choice-btn";
      button.dataset.choice = pair[0];
      button.textContent = pair[1];
      if (segment.choice === pair[0]) button.classList.add("active");
      button.addEventListener("click", () => {
        segment.choice = pair[0];
        for (const sibling of actions.querySelectorAll(".hunk-choice-btn")) {
          sibling.classList.toggle("active", sibling === button);
        }
        updateHunkResult(state);
      });
      actions.appendChild(button);
    }

    header.append(title, actions);

    const body = document.createElement("div");
    body.className = "hunk-columns";

    const localPane = document.createElement("div");
    localPane.className = "hunk-side hunk-local";
    const localLabel = document.createElement("span");
    localLabel.textContent = "로컬";
    const localPre = document.createElement("pre");
    localPre.textContent = segment.localLines.length
      ? segment.localLines.join("\n")
      : "[삭제됨]";
    localPane.append(localLabel, localPre);

    const remotePane = document.createElement("div");
    remotePane.className = "hunk-side hunk-remote";
    const remoteLabel = document.createElement("span");
    remoteLabel.textContent = "GitHub";
    const remotePre = document.createElement("pre");
    remotePre.textContent = segment.remoteLines.length
      ? segment.remoteLines.join("\n")
      : "[삭제됨]";
    remotePane.append(remoteLabel, remotePre);

    body.append(localPane, remotePane);
    hunk.append(header, body);
    hunkList.appendChild(hunk);
  }

  const resultBox = document.createElement("div");
  resultBox.className = "hunk-result-box";
  const resultLabel = document.createElement("strong");
  resultLabel.textContent = "최종 병합 결과";
  const resultHelp = document.createElement("small");
  resultHelp.textContent = "블록 선택 후 필요하면 여기서 마지막으로 직접 수정할 수 있습니다.";
  const result = document.createElement("textarea");
  result.className = "merge-text hunk-result";
  resultBox.append(resultLabel, resultHelp, result);
  container.appendChild(resultBox);

  const state = {
    path: change.path,
    segments,
    container,
    result,
    counter,
  };
  hunkStates.set(change.path, state);

  allLocal.addEventListener("click", () => setAllHunkChoices(state, "local"));
  allRemote.addEventListener("click", () => setAllHunkChoices(state, "remote"));

  updateHunkResult(state);
}

function renderComparison(data) {
  compareData = data;
  hunkStates = new Map();
  const panel = $("lucidComparePanel");
  const list = $("lucidCompareList");
  panel.classList.remove("hidden");
  list.replaceChildren();

  $("lucidCompareSummary").textContent = data.changed_count
    ? data.changed_count + "개 차이 · 원격 " + String(data.remote_head).slice(0, 8)
    : "로컬과 GitHub가 동일합니다.";

  $("lucidApplySyncBtn").disabled = !data.changed_count;

  if (!data.changed_count) {
    const empty = document.createElement("div");
    empty.className = "compare-empty";
    empty.textContent = "변경 사항이 없습니다.";
    list.appendChild(empty);
    return;
  }

  for (const change of data.changes) {
    const item = document.createElement("article");
    item.className = "compare-item";
    item.dataset.path = change.path;

    const heading = document.createElement("div");
    heading.className = "compare-heading";

    const pathBox = document.createElement("div");
    const path = document.createElement("strong");
    path.textContent = change.path;
    const badge = document.createElement("span");
    badge.className = "compare-status status-" + change.status;
    badge.textContent = STATUS_LABELS[change.status] || change.status;
    pathBox.append(path, badge);

    const select = document.createElement("select");
    select.className = "compare-choice";
    select.dataset.path = change.path;

    const choices = [
      ["", "선택 필요"],
      ["local", "로컬 유지"],
      ["remote", "원격 유지"],
    ];
    const canTextMerge =
      change.local.preview !== null && change.remote.preview !== null;
    if (canTextMerge) {
      choices.push(["hunks", "블록별 병합"]);
      choices.push(["merged", "직접 편집"]);
    }

    const initialSelection =
      change.status === "conflict" && canTextMerge
        ? "hunks"
        : (change.default_choice || "");

    for (const pair of choices) {
      const option = document.createElement("option");
      option.value = pair[0];
      option.textContent = pair[1];
      if (pair[0] === initialSelection) option.selected = true;
      select.appendChild(option);
    }

    heading.append(pathBox, select);

    const versions = document.createElement("div");
    versions.className = "version-grid";
    versions.append(
      createVersionPane("로컬", change.local),
      createVersionPane("GitHub", change.remote),
    );

    const hunkBox = document.createElement("div");
    hunkBox.className = "hunk-merge-box hidden";

    const mergeBox = document.createElement("div");
    mergeBox.className = "merge-box hidden";
    const mergeLabel = document.createElement("strong");
    mergeLabel.textContent = "직접 편집한 병합 결과";
    const textarea = document.createElement("textarea");
    textarea.className = "merge-text";
    textarea.value = change.local.preview !== null
      ? change.local.preview
      : (change.remote.preview || "");
    mergeBox.append(mergeLabel, textarea);

    select.addEventListener("change", () => {
      const isHunks = select.value === "hunks";
      const isManual = select.value === "merged";
      hunkBox.classList.toggle("hidden", !isHunks);
      mergeBox.classList.toggle("hidden", !isManual);
      if (isHunks && !hunkStates.has(change.path)) {
        renderHunkMerge(change, hunkBox);
      }
    });

    if (select.value === "hunks") {
      hunkBox.classList.remove("hidden");
      renderHunkMerge(change, hunkBox);
    } else if (select.value === "merged") {
      mergeBox.classList.remove("hidden");
    }

    item.append(heading, versions, hunkBox, mergeBox);
    list.appendChild(item);
  }
}

async function compareSync() {
  $("lucidCompareBtn").disabled = true;
  $("lucidSyncAction").textContent = "로컬과 GitHub를 비교하는 중...";
  try {
    const data = await apiJson("/api/lucid/sync/compare", {method: "POST"});
    renderComparison(data);
    $("lucidSyncAction").textContent = data.message;
  } catch (error) {
    $("lucidSyncAction").textContent = "비교 실패: " + error.message;
  } finally {
    $("lucidCompareBtn").disabled = false;
  }
}

async function applySync() {
  if (!compareData) return;

  const resolutions = [];
  const unresolvedHunks = [];

  for (const item of $("lucidCompareList").querySelectorAll(".compare-item")) {
    const select = item.querySelector(".compare-choice");
    const choice = select.value;
    if (!choice) continue;

    const resolution = {
      path: item.dataset.path,
      choice: choice === "hunks" ? "merged" : choice,
      content: null,
    };

    if (choice === "hunks") {
      const state = hunkStates.get(item.dataset.path);
      if (!state) {
        unresolvedHunks.push(item.dataset.path);
        continue;
      }
      const unresolved = state.segments.some(
        (segment) => segment.type === "change" && !segment.choice,
      );
      if (unresolved) {
        unresolvedHunks.push(item.dataset.path);
        continue;
      }
      resolution.content = state.result.value;
    } else if (choice === "merged") {
      resolution.content = item.querySelector(".merge-box .merge-text").value;
    }

    resolutions.push(resolution);
  }

  if (unresolvedHunks.length) {
    $("lucidSyncAction").textContent =
      "블록 선택이 끝나지 않은 파일이 있습니다: " + unresolvedHunks.join(", ");
    return;
  }

  if (!resolutions.length) {
    $("lucidSyncAction").textContent = "적용할 변경을 하나 이상 선택하십시오.";
    return;
  }

  $("lucidApplySyncBtn").disabled = true;
  $("lucidSyncAction").textContent = "선택한 변경을 적용하는 중...";
  try {
    const data = await apiJson(
      "/api/lucid/sync/apply",
      jsonOptions("POST", {
        expected_head: compareData.remote_head,
        resolutions,
      }),
    );
    $("lucidSyncAction").textContent = data.message;
    await Promise.all([
      loadDocuments(),
      loadGraph(),
      refreshLucidStatus(),
      refreshLucidSyncStatus(),
    ]);
    await compareSync();
  } catch (error) {
    $("lucidSyncAction").textContent = "동기화 적용 실패: " + error.message;
  } finally {
    $("lucidApplySyncBtn").disabled = false;
  }
}

async function pushAll() {
  const ok = confirm(
    "현재 Raspberry Pi의 LUCID Vault 상태를 GitHub에 그대로 반영합니다.\n" +
    "원격에만 있는 동기화 대상 파일은 삭제될 수 있습니다. 계속할까요?"
  );
  if (!ok) return;

  $("lucidPushBtn").disabled = true;
  $("lucidSyncAction").textContent = "현재 Vault를 GitHub에 업로드하는 중...";
  try {
    const data = await apiJson(
      "/api/lucid/sync/push",
      jsonOptions("POST", {
        message: "LUCID Upload: full Vault from NOVA web",
      }),
    );
    $("lucidSyncAction").textContent =
      data.message + (data.commit ? " · commit " + data.commit.slice(0, 8) : "");
    $("lucidComparePanel").classList.add("hidden");
    compareData = null;
    await refreshLucidSyncStatus();
  } catch (error) {
    $("lucidSyncAction").textContent = "전체 업로드 실패: " + error.message;
  } finally {
    $("lucidPushBtn").disabled = false;
  }
}

async function pullAll() {
  const ok = confirm(
    "GitHub 상태를 이 기기에 강제로 적용합니다.\n" +
    "GitHub에 없는 로컬 파일과 로컬 전용 수정은 삭제됩니다. 정말 가져올까요?"
  );
  if (!ok) return;

  $("lucidPullBtn").disabled = true;
  $("lucidSyncAction").textContent = "GitHub 최신 Vault를 강제로 가져오는 중...";
  try {
    const data = await apiJson("/api/lucid/sync/pull", {method: "POST"});
    $("lucidSyncAction").textContent = data.message;
    $("lucidComparePanel").classList.add("hidden");
    compareData = null;
    currentDocument = null;
    await Promise.all([
      loadDocuments(),
      loadGraph(),
      refreshLucidStatus(),
      refreshLucidSyncStatus(),
    ]);
  } catch (error) {
    $("lucidSyncAction").textContent = "전체 가져오기 실패: " + error.message;
  } finally {
    $("lucidPullBtn").disabled = false;
  }
}

function enableWheelScroll(source, target = source) {
  if (!source || !target) return;

  source.addEventListener(
    "wheel",
    (event) => {
      if (event.ctrlKey || event.metaKey) return;
      if (Math.abs(event.deltaY) < Math.abs(event.deltaX)) return;

      const maxScroll = Math.max(
        0,
        target.scrollHeight - target.clientHeight,
      );
      if (maxScroll <= 0) return;

      let deltaY = event.deltaY;
      if (event.deltaMode === WheelEvent.DOM_DELTA_LINE) {
        deltaY *= 36;
      } else if (event.deltaMode === WheelEvent.DOM_DELTA_PAGE) {
        deltaY *= Math.max(target.clientHeight, 1);
      }

      const before = target.scrollTop;
      target.scrollTop = Math.max(
        0,
        Math.min(maxScroll, before + deltaY),
      );

      if (target.scrollTop !== before) {
        event.preventDefault();
        event.stopPropagation();
      }
    },
    {passive: false},
  );
}

enableWheelScroll(
  document.querySelector(".lucid-explorer"),
  $("lucidDocumentTree"),
);
enableWheelScroll($("lucidDocumentViewer"));

for (const button of document.querySelectorAll(".lucid-nav-btn")) {
  button.addEventListener("click", () => setLucidView(button.dataset.lucidView));
}

const lucidDocumentSearch = $("lucidDocumentSearch");
if (lucidDocumentSearch) {
  // Password managers sometimes mistake this filter for a login/username field.
  // Keep it readonly until first focus, then clear any injected account value.
  lucidDocumentSearch.value = "";
  const activateDocumentSearch = () => {
    if (lucidDocumentSearch.readOnly) {
      lucidDocumentSearch.value = "";
      lucidDocumentSearch.readOnly = false;
    }
  };
  lucidDocumentSearch.addEventListener("focus", activateDocumentSearch, {once: true});
  lucidDocumentSearch.addEventListener("pointerdown", activateDocumentSearch, {once: true});
  lucidDocumentSearch.addEventListener("input", (event) => {
    renderDocumentTree(event.target.value);
  });
}
$("lucidDocumentsRefreshBtn")?.addEventListener("click", loadDocuments);
$("lucidRawToggleBtn")?.addEventListener("click", () => {
  currentRawMode = !currentRawMode;
  displayCurrentDocument();
});
$("lucidGraphRefreshBtn")?.addEventListener("click", loadGraph);
$("lucidGraphSearch")?.addEventListener("input", (event) => {
  renderGraph(event.target.value);
});

$("lucidAiFormat")?.addEventListener("change", updateAiFormatHelp);
$("lucidAiGenerateBtn")?.addEventListener("click", generateAiNote);
$("lucidAiSaveBtn")?.addEventListener("click", saveAiNote);
$("lucidAiClearBtn")?.addEventListener("click", clearAiNote);
$("lucidAiMarkdown")?.addEventListener("input", renderAiPreview);

$("lucidCompareBtn")?.addEventListener("click", compareSync);
$("lucidApplySyncBtn")?.addEventListener("click", applySync);
$("lucidPushBtn")?.addEventListener("click", pushAll);
$("lucidPullBtn")?.addEventListener("click", pullAll);

$("lucidTestBtn")?.addEventListener("click", testLucid);
$("lucidGithubTokenSaveBtn")?.addEventListener("click", saveGithubToken);
$("lucidGithubTokenTestBtn")?.addEventListener("click", testGithub);
$("lucidGithubTokenClearBtn")?.addEventListener("click", clearGithubToken);

$("logoutBtn")?.addEventListener("click", async () => {
  try {
    await apiJson("/auth/logout", {method: "POST"});
  } finally {
    window.location.href = "/login";
  }
});

await Promise.all([
  refreshLucidStatus(),
  refreshLucidSyncStatus(),
  loadDocuments(),
]);
