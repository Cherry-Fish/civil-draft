/* 문서 편집기 화면의 동작.
   서버(editor/server.py)의 API를 부르고, 돌려받은 상태(state)로 화면을 다시 그린다.
   - 문서: 섹션마다 글 상자(textarea). 고치면 0.8초 뒤 서버에 저장한다.
   - 대화: 보내면 서버가 처리(사건 정리·초안·수정안·답변)하고 새 상태를 돌려준다.
   - 수정안: 도우미가 고친 글은 바뀐 줄을 표시해 보여 주고, 사용자가 [반영]/[취소]를 고른다.
   - 작성 도구는 한글 오피스를 따른다: 되돌리기·다시 실행, 글꼴·크기(pt)·줄 간격(%), 아래 상태 표시줄의 쪽 배율. */

const API = "/api/sessions";
const EXAMPLES = [
  ["돈을 빌려줬는데 안 갚아요", "친구한테 돈을 빌려줬는데 안 갚아요. 소송하고 싶어요."],
  ["예시 사건으로 바로 초안 만들기",
   "원고 이영희(1985. 4. 2.생, 서울특별시 종로구 가상로 12)는 2025. 1. 10. 피고 박민수에게 2,500만 원을 " +
   "변제기 2025. 7. 10.로 정하여 빌려주었습니다. 계좌로 이체했고 차용증은 쓰지 않았습니다. " +
   "피고는 2025. 6. 20. \"7월 10일까지 꼭 갚겠다\"는 문자메시지를 보냈지만 갚지 않고 있습니다. " +
   "이자 약정은 없고 둘 다 개인입니다. 피고의 주소와 생년월일은 모릅니다. 소장 초안 만들어 주세요."],
];
// 글꼴: 화면에 보이는 이름 → CSS 글꼴 목록(앞의 것이 없으면 뒤의 것을 쓴다). 모두 윈도우에 기본으로 있는 글꼴.
const FONT_FAMILIES = {
  "바탕": '"Batang", "바탕", "Noto Serif KR", serif',
  "돋움": '"Dotum", "돋움", sans-serif',
  "굴림": '"Gulim", "굴림", sans-serif',
  "맑은 고딕": '"Malgun Gothic", "맑은 고딕", sans-serif',
};
const FONT_SIZES = [10, 11, 12, 13, 14, 16];   // pt (한글 오피스처럼 포인트 단위)
const LINE_HEIGHTS = [130, 160, 180, 200];      // % (한글 오피스처럼 퍼센트 단위, 기본 160%)
const DEFAULT_STYLE = { family: "바탕", size: 12, line: 160 };

// 쪽 배율
const PAPER_PX = 793.7;           // A4 폭 210mm를 화면 픽셀로 바꾼 값(96dpi). '폭 맞춤' 배율 계산에 쓴다.
const ZOOM_MIN = 50, ZOOM_MAX = 200, ZOOM_STEP = 10;  // %

let sid = null;                // 세션 ID. 브라우저에 저장해 두면 새로고침해도 같은 대화를 이어 간다.
let busy = false;               // 도우미가 메시지를 처리하는 중인지
let sectionNames = [];          // 서버가 알려 준 섹션 순서
const sectionEls = {};          // 섹션 이름 → {wrap, text, proposal, sources}
const saveTimers = {};          // 섹션 이름 → 저장 예약(0.8초 뒤)
let lastFocused = null;         // 마지막으로 편집한 글 상자. 되돌리기·다시 실행 단추가 이 칸에 적용된다.

const $ = (id) => document.getElementById(id);

// --- 서버와 주고받기 ---------------------------------------------------------------------------
async function api(path, options = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

function sectionUrl(name, action = "") {
  return `${API}/${sid}/sections/${encodeURIComponent(name)}${action}`;
}

// 브라우저 저장소는 사생활 보호 모드 등에서 막힐 수 있어서, 실패해도 화면이 멈추지 않게 감싼다.
function storeGet(key) { try { return localStorage.getItem(key); } catch { return null; } }
function storeSet(key, value) { try { localStorage.setItem(key, value); } catch { /* 저장 못 해도 괜찮다 */ } }

// --- 작은 도구들 -------------------------------------------------------------------------------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// 도우미 답의 간단한 표시: **굵게**, '> '로 시작하는 줄(⚠ 경고), 줄바꿈.
// 먼저 HTML 특수문자를 바꿔 두므로 답에 <script> 같은 글이 있어도 실행되지 않는다.
function renderLite(text) {
  return escapeHtml(text)
    .split("\n")
    .map((line) => (line.startsWith("&gt; ") ? `<blockquote>${line.slice(5)}</blockquote>` : line))
    .join("<br>")
    .replace(/<\/blockquote><br>/g, "</blockquote>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

// 글 상자 높이를 내용에 맞춘다(문서처럼 보이게, 상자 안 스크롤 없이).
function autosize(t) {
  t.style.height = "auto";
  t.style.height = `${t.scrollHeight}px`;
}

// 줄 단위 비교: 지금 글(a)과 수정안(b)에서 같은 줄·지운 줄·더한 줄을 찾는다.
// 가장 긴 공통 부분(LCS)을 표로 계산한 뒤 앞에서부터 따라간다.
function diffLines(oldText, newText) {
  const a = oldText ? oldText.split("\n") : [];
  const b = newText.split("\n");
  const dp = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out = [];
  let i = 0, j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) { out.push(["same", a[i]]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push(["del", a[i++]]); }
    else { out.push(["add", b[j++]]); }
  }
  while (i < a.length) out.push(["del", a[i++]]);
  while (j < b.length) out.push(["add", b[j++]]);
  return out;
}

function setStatus(text) { $("save-status").textContent = text; }

// --- 문서(왼쪽) -------------------------------------------------------------------------------
function ensureSection(name) {
  if (sectionEls[name]) return sectionEls[name];
  const text = el("textarea", { class: "section-text", rows: "1", placeholder: `(${name} — 비어 있음)` });
  text.addEventListener("input", () => {
    autosize(text);
    scheduleSave(name);
    updateCount();
    // 직접 고치면 서버가 이 섹션의 검증 경고를 지운다(사용자가 확인하고 고쳤다고 본다). 화면에서도 바로 숨긴다.
    if (sectionEls[name]) sectionEls[name].warn.hidden = true;
  });
  // 상태 표시줄에 지금 편집 중인 섹션을 보여 주고, 되돌리기 단추가 쓸 칸을 기억한다.
  text.addEventListener("focus", () => {
    lastFocused = text;
    $("status-section").textContent = `편집 중: ${name}`;
  });
  const warn = el("div", { class: "section-warn" });   // 생성 후 검증에서 걸린 곳
  const proposal = el("div", { class: "proposal" });
  const sources = el("details", { class: "sources" });
  warn.hidden = true;
  proposal.hidden = true;
  sources.hidden = true;
  const wrap = el("div", { class: "section" },
    el("div", { class: "section-head" }, el("span", { class: "name" }, name)), text, warn, proposal, sources);
  $("sections").append(wrap);
  return (sectionEls[name] = { wrap, text, warn, proposal, sources });
}

// 검증 경고: "⚠ 확인 필요" 아래에 줄마다 한 항목. 문서에 바로 붙여 두어 어디가 문제인지 보이게 한다.
function renderWarnings(box, lines) {
  box.hidden = !lines || !lines.length;
  if (box.hidden) return;
  box.replaceChildren(el("div", { class: "warn-head" }, "⚠ 확인이 필요한 곳"), ...lines.map((line) => el("div", {}, `· ${line}`)));
}

// 고친 뒤 0.8초 동안 더 고치지 않으면 저장한다(한 글자마다 서버에 보내지 않도록).
function scheduleSave(name) {
  setStatus("저장 중…");
  clearTimeout(saveTimers[name]);
  saveTimers[name] = setTimeout(() => saveSection(name), 800);
}

async function saveSection(name) {
  clearTimeout(saveTimers[name]);
  delete saveTimers[name];
  try {
    await api(sectionUrl(name), { method: "PUT", body: JSON.stringify({ text: sectionEls[name].text.value }) });
    if (!Object.keys(saveTimers).length) setStatus("저장됨");
  } catch (e) {
    setStatus(`저장 실패: ${e.message}`);
  }
}

// 메시지를 보내기 전에 예약된 저장을 바로 끝낸다. 도우미가 사용자가 고친 최신 글을 보고 답하도록.
async function flushSaves() {
  await Promise.all(Object.keys(saveTimers).map(saveSection));
}

function renderSections(sections, force = false) {
  sectionNames = sections.map((s) => s.name);
  for (const sec of sections) {
    const els = ensureSection(sec.name);
    // 사용자가 입력 중인 칸은 덮어쓰지 않는다(커서가 튀거나 입력이 사라지지 않게).
    const typing = document.activeElement === els.text || saveTimers[sec.name];
    if ((force || !typing) && els.text.value !== sec.text) els.text.value = sec.text;
    autosize(els.text);
    renderWarnings(els.warn, sec.warnings);
    renderProposal(els.proposal, sec);
    renderSectionSources(els.sources, sec.sources);
  }
  const empty = sections.every((s) => !s.text && !s.proposal);
  $("empty-hint").hidden = !empty;
  updateCount();
}

function renderProposal(box, sec) {
  box.hidden = sec.proposal == null;
  if (box.hidden) return;
  const body = el("div", { class: "proposal-body" });
  for (const [type, line] of diffLines(sec.text, sec.proposal)) {
    body.append(type === "same" ? line : el("span", { class: `diff-${type}` }, line), "\n");
  }
  const accept = el("button", { class: "accept" }, "반영");
  const reject = el("button", {}, "취소");
  accept.addEventListener("click", () => decide(sec.name, "accept"));
  reject.addEventListener("click", () => decide(sec.name, "reject"));
  box.replaceChildren(
    el("div", { class: "proposal-head" }, "도우미 수정안 — 초록 줄: 더함, 빨간 줄: 지움"),
    body,
  );
  if (sec.proposal_warnings && sec.proposal_warnings.length) {  // 수정안에 걸린 검증 경고
    const warn = el("div", { class: "section-warn" });
    renderWarnings(warn, sec.proposal_warnings);
    box.append(warn);
  }
  box.append(el("div", { class: "proposal-actions" }, accept, reject));
}

async function decide(name, action) {
  try {
    await flushSaves();
    const state = await api(sectionUrl(name, `/${action}`), { method: "POST" });
    render(state, true);  // 반영한 글로 칸을 바꿔야 하므로 입력 중이어도 덮어쓴다.
  } catch (e) {
    setStatus(`오류: ${e.message}`);
  }
}

function sourcesList(sources) {
  // 점수가 없는 자료는 검색한 것이 아니라 청구 유형에 정해 둔 서식·조문이다(claims.py).
  return sources.map((s, i) => el("div", { class: "source" },
    `[자료 ${i + 1}] ${s.label} (${s.score === null ? "유형 지정" : s.score.toFixed(3)})`,
    el("div", { class: "source-text" }, s.text)));
}

function renderSectionSources(box, sources) {
  box.hidden = !sources.length;
  if (box.hidden) return;
  box.replaceChildren(el("summary", {}, `근거 자료 ${sources.length}개`), ...sourcesList(sources));
}

// --- 대화(오른쪽) -----------------------------------------------------------------------------
function renderMessages(messages) {
  const box = $("messages");
  box.replaceChildren();
  for (const m of messages) {
    const div = el("div", { class: `msg ${m.role}` });
    if (m.role === "user") {
      div.textContent = m.content;
    } else {
      div.innerHTML = renderLite(m.content);
      if (m.sources.length) {
        div.append(el("details", { class: "sources" },
          el("summary", {}, `근거 자료 ${m.sources.length}개`), ...sourcesList(m.sources)));
      }
    }
    box.append(div);
  }
  box.scrollTop = box.scrollHeight;
}

function renderExamples(messageCount) {
  const box = $("examples");
  box.replaceChildren();
  if (messageCount !== 1) return;  // 인사말만 있을 때(처음)만 예시를 보여 준다.
  for (const [label, text] of EXAMPLES) {
    const b = el("button", { type: "button" }, label);
    b.addEventListener("click", () => send(text));
    box.append(b);
  }
}

// --- 청구 유형 (claims.py) ----------------------------------------------------------------------
// '자동'이면 초안을 만들 때 도우미가 사건 내용을 보고 고르고, 고른 유형을 '자동 (불법행위 손해배상)'처럼 보여 준다.
// 사용자가 직접 고르면 그 뒤로는 도우미가 바꾸지 않는다. 이미 만든 문서는 '초안 다시 만들어 줘'라고 해야 바뀐다.
function renderClaim(claim, types) {
  const select = $("claim-type");
  const auto = claim.key && !claim.by_user ? `자동 (${claim.name})` : "자동";
  select.replaceChildren(
    el("option", { value: "" }, auto),
    ...types.map((t) => el("option", { value: t.key }, t.name)));
  select.value = claim.by_user ? claim.key : "";
  $("claim-reason").textContent = claim.key && !claim.by_user ? claim.reason : "";
}

async function changeClaim() {
  const key = $("claim-type").value || null;
  try {
    const state = await api(`${API}/${sid}/claim_type`, { method: "PUT", body: JSON.stringify({ key }) });
    render(state);
  } catch (e) {
    setStatus(`오류: ${e.message}`);
  }
}

function render(state, force = false) {
  renderSections(state.sections, force);
  renderMessages(state.messages);
  renderExamples(state.messages.length);
  renderClaim(state.claim, state.claim_types);
  $("summary").textContent = state.case_summary || "아직 없습니다.";
}

function setBusy(on) {
  busy = on;
  $("send").disabled = on;
  $("claim-type").disabled = on;  // 초안을 만드는 도중에 유형이 바뀌면 섹션마다 유형이 달라질 수 있다.
  $("chat-input").readOnly = on;
  // 처리하는 동안 문서를 고치면 도우미의 결과와 엇갈릴 수 있어서 잠시 잠근다.
  for (const name of sectionNames) sectionEls[name].text.readOnly = on;
}

async function send(text) {
  text = text.trim();
  if (!text || busy) return;
  setBusy(true);
  await flushSaves();
  // 서버의 답을 기다리는 동안 내 메시지와 '생각 중'을 먼저 보여 준다.
  const pending = el("div", { class: "msg assistant pending" }, "생각 중… (초안 만들기는 10초쯤 걸립니다)");
  $("messages").append(el("div", { class: "msg user" }, text), pending);
  $("messages").scrollTop = $("messages").scrollHeight;
  $("examples").replaceChildren();
  try {
    const state = await api(`${API}/${sid}/messages`, { method: "POST", body: JSON.stringify({ text }) });
    $("chat-input").value = "";
    render(state);
  } catch (e) {
    pending.textContent = `오류: ${e.message}`;
  } finally {
    setBusy(false);
  }
}

// --- 서식 도구 모음 ----------------------------------------------------------------------------
function documentText() {
  // 파이썬 complaint.assemble()과 같은 모양: 제목, 그리고 섹션 이름 + 본문
  const parts = ["소    장", ""];
  for (const name of sectionNames) parts.push(name, sectionEls[name].text.value, "");
  return parts.join("\n").trimEnd() + "\n";
}

// 글꼴·크기·줄 간격: 저장해 둔 값을 읽어(목록에 없는 값이면 기본값) 문서에 적용한다.
function docStyle() {
  const family = storeGet("docFamily");
  const size = Number(storeGet("docSizePt"));
  const line = Number(storeGet("docLinePct"));
  return {
    family: family in FONT_FAMILIES ? family : DEFAULT_STYLE.family,
    size: FONT_SIZES.includes(size) ? size : DEFAULT_STYLE.size,
    line: LINE_HEIGHTS.includes(line) ? line : DEFAULT_STYLE.line,
  };
}

function applyDocStyle() {
  const s = docStyle();
  const root = document.documentElement.style;
  root.setProperty("--doc-font-family", FONT_FAMILIES[s.family]);
  root.setProperty("--doc-font", `${s.size}pt`);
  root.setProperty("--doc-line", `${s.line}%`);
  $("font-family").value = s.family;
  $("font-size").value = String(s.size);
  $("line-height").value = String(s.line);
  autosizeAll();  // 글자 크기·줄 간격이 바뀌면 글 상자에 필요한 높이도 바뀐다.
}

function setupDocStyle() {
  const fill = (select, values, label) => {
    for (const v of values) select.append(el("option", { value: String(v) }, label(v)));
  };
  fill($("font-family"), Object.keys(FONT_FAMILIES), (v) => v);
  fill($("font-size"), FONT_SIZES, (v) => `${v}pt`);
  fill($("line-height"), LINE_HEIGHTS, (v) => `줄 간격 ${v}%`);
  $("font-family").addEventListener("change", (e) => { storeSet("docFamily", e.target.value); applyDocStyle(); });
  $("font-size").addEventListener("change", (e) => { storeSet("docSizePt", e.target.value); applyDocStyle(); });
  $("line-height").addEventListener("change", (e) => { storeSet("docLinePct", e.target.value); applyDocStyle(); });
}

// 되돌리기·다시 실행: 마지막으로 편집한 글 상자의 기록을 쓴다(Ctrl+Z / Ctrl+Y와 같다).
function setupUndo() {
  for (const [id, command] of [["undo", "undo"], ["redo", "redo"]]) {
    const button = $(id);
    // 단추를 눌러도 글 상자의 커서(초점)를 빼앗지 않게 한다.
    button.addEventListener("mousedown", (e) => e.preventDefault());
    button.addEventListener("click", () => {
      if (!lastFocused || lastFocused.readOnly) return;
      lastFocused.focus();
      // execCommand는 오래된 방식이지만, 브라우저가 글 상자마다 쌓아 둔 되돌리기 기록을 쓰는 유일한 방법이다.
      document.execCommand(command);
    });
  }
}

function updateCount() {
  const count = sectionNames.reduce((sum, name) => sum + sectionEls[name].text.value.length, 0);
  $("status-count").textContent = `글자 수 ${count.toLocaleString("ko-KR")}`;
}

// --- 쪽 배율 (상태 표시줄) ---------------------------------------------------------------------
// 저장 값: "fit"(폭 맞춤) 또는 숫자(%). 폭 맞춤이면 문서 칸 폭이 바뀔 때마다(막대를 끌거나 창 크기를 바꿀 때) 다시 계산한다.
function zoomSetting() {
  const saved = storeGet("paperZoom");
  if (!saved || saved === "fit") return "fit";
  const pct = Number(saved);
  return pct >= ZOOM_MIN && pct <= ZOOM_MAX ? pct : "fit";
}

function fitZoom() {
  const scroll = $("doc-scroll");
  const style = getComputedStyle(scroll);
  const available = scroll.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
  return Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.floor((available / PAPER_PX) * 100)));
}

function applyZoom() {
  const setting = zoomSetting();
  const pct = setting === "fit" ? fitZoom() : setting;
  // CSS zoom: 쪽 전체를 확대·축소한다. 글이 줄바꿈되는 위치는 그대로라 글 상자 높이를 다시 잴 필요가 없다.
  document.documentElement.style.setProperty("--paper-zoom", String(pct / 100));
  $("zoom-range").value = String(Math.round(pct / ZOOM_STEP) * ZOOM_STEP);
  $("zoom-label").textContent = `${pct}%`;
  $("zoom-fit").setAttribute("aria-pressed", String(setting === "fit"));
}

function setZoom(pct) {
  const clamped = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Math.round(pct)));
  storeSet("paperZoom", String(clamped));
  applyZoom();
}

function stepZoom(direction) {
  // 폭 맞춤 상태에서 −/+를 누르면, 지금 보이는 배율에서 한 단계씩 움직인다.
  const now = Number($("zoom-label").textContent.replace("%", ""));
  setZoom((Math.round(now / ZOOM_STEP) + direction) * ZOOM_STEP);
}

function setupZoom() {
  $("zoom-out").addEventListener("click", () => stepZoom(-1));
  $("zoom-in").addEventListener("click", () => stepZoom(1));
  $("zoom-range").addEventListener("input", (e) => setZoom(Number(e.target.value)));
  $("zoom-fit").addEventListener("click", () => { storeSet("paperZoom", "fit"); applyZoom(); });
  // Ctrl + 마우스 휠: 한글 오피스처럼 쪽 배율을 바꾼다. 브라우저 전체 확대가 대신 일어나지 않게 막는다.
  $("doc-scroll").addEventListener("wheel", (e) => {
    if (!e.ctrlKey) return;
    e.preventDefault();
    stepZoom(e.deltaY < 0 ? 1 : -1);
  }, { passive: false });
}

// --- 화면 모드 (밝게/어둡게) ---------------------------------------------------------------------
// <html data-theme="light|dark">로 정하고, 색은 style.css의 변수가 바꾼다. '자동'이면 속성을 지워 윈도우 설정을 따른다.
// 페이지를 열 때의 첫 적용은 index.html 머리의 작은 스크립트가 한다(흰 화면이 번쩍이지 않게).
const THEMES = [["auto", "자동"], ["light", "밝게"], ["dark", "어둡게"]];

function applyTheme(theme) {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function setupTheme() {
  const select = $("theme");
  for (const [value, label] of THEMES) select.append(el("option", { value }, label));
  const saved = storeGet("theme");
  select.value = saved === "light" || saved === "dark" ? saved : "auto";
  select.addEventListener("change", () => {
    storeSet("theme", select.value);
    applyTheme(select.value);
  });
}

function setupToolbar() {
  setupDocStyle();
  setupUndo();
  setupZoom();
  setupTheme();
  $("print").addEventListener("click", () => {
    $("print-view").textContent = documentText();
    window.print();
  });
  $("download").addEventListener("click", () => {
    const blob = new Blob([documentText()], { type: "text/plain;charset=utf-8" });
    const a = el("a", { href: URL.createObjectURL(blob), download: "소장_초안.txt" });
    a.click();
    URL.revokeObjectURL(a.href);
  });
  $("new-case").addEventListener("click", async () => {
    if (busy || !confirm("지금 문서와 대화를 지우고 새 사건을 시작할까요?")) return;
    const state = await api(API, { method: "POST" });
    sid = state.session_id;
    storeSet("sid", sid);
    render(state, true);
  });
  $("chat-form").addEventListener("submit", (e) => { e.preventDefault(); send($("chat-input").value); });
  $("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {  // isComposing: 한글 조합 중 Enter는 무시
      e.preventDefault();
      send($("chat-input").value);
    }
  });
}

// --- 문서 | 대화 너비 조절 막대 ----------------------------------------------------------------
// 대화 칸의 너비(px)를 CSS 변수 --chat-width로 정하고, 문서 칸은 남는 폭을 쓴다(style.css의 .layout).
const MIN_CHAT = 280;   // 대화 칸 최소 너비. 이보다 좁으면 입력창과 버튼이 깨진다.
const MIN_DOC = 360;    // 문서 칸 최소 너비. 이보다 좁으면 종이가 읽기 어렵다.
const KEY_STEP = 24;    // 키보드 ←/→ 한 번에 바뀌는 폭

function autosizeAll() {
  for (const name of sectionNames) autosize(sectionEls[name].text);
}

function setupSplitter() {
  const layout = document.querySelector(".layout");
  const chat = document.querySelector(".chat-pane");
  const splitter = $("splitter");

  // 원하는 대화 너비를 화면 폭 안의 허용 범위로 맞춰 적용한다.
  function applyChatWidth(px) {
    const max = layout.clientWidth - MIN_DOC - splitter.offsetWidth;
    const width = Math.round(Math.min(Math.max(px, MIN_CHAT), Math.max(MIN_CHAT, max)));
    layout.style.setProperty("--chat-width", `${width}px`);
    splitter.setAttribute("aria-valuenow", String(Math.round((width / layout.clientWidth) * 100)));
  }

  // 문서 칸 폭이 바뀌면 '폭 맞춤' 배율을 다시 계산한다. 그리기 한 번에 한 번만.
  let frame = 0;
  function refit() {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(() => { applyZoom(); autosizeAll(); });
  }

  function saveWidth() { storeSet("chatWidth", String(chat.offsetWidth)); }

  const saved = Number(storeGet("chatWidth"));
  if (saved) applyChatWidth(saved);

  // 마우스(또는 터치펜)로 끌기. pointer capture: 막대 밖으로 빠르게 움직여도 끄는 동작이 끊기지 않게 한다.
  splitter.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    splitter.setPointerCapture(e.pointerId);
    document.body.classList.add("resizing");
    const onMove = (ev) => {
      // 대화 칸 너비 = 화면 오른쪽 끝 - 마우스 위치
      applyChatWidth(layout.getBoundingClientRect().right - ev.clientX - splitter.offsetWidth / 2);
      refit();
    };
    const onUp = () => {
      splitter.removeEventListener("pointermove", onMove);
      document.body.classList.remove("resizing");
      saveWidth();
      refit();
    };
    splitter.addEventListener("pointermove", onMove);
    splitter.addEventListener("pointerup", onUp, { once: true });
    splitter.addEventListener("pointercancel", onUp, { once: true });
  });

  // 키보드: 막대에 초점을 두고 ← 누르면 대화가 넓어지고, → 누르면 좁아진다.
  splitter.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    applyChatWidth(chat.offsetWidth + (e.key === "ArrowLeft" ? KEY_STEP : -KEY_STEP));
    saveWidth();
    refit();
  });

  // 두 번 누르면 기본 비율(style.css의 38%)로 되돌린다.
  splitter.addEventListener("dblclick", () => {
    layout.style.removeProperty("--chat-width");
    storeSet("chatWidth", "");
    refit();
  });

  // 브라우저 창 크기가 바뀌면 저장한 너비를 새 폭에 맞게 다시 맞춘다.
  window.addEventListener("resize", () => {
    const width = Number(storeGet("chatWidth"));
    if (width) applyChatWidth(width);
    refit();
  });
}

// --- 시작 ------------------------------------------------------------------------------------
async function start() {
  setupToolbar();
  setupSplitter();
  $("claim-type").addEventListener("change", changeClaim);
  let state = null;
  sid = storeGet("sid");
  if (sid) {
    try { state = await api(`${API}/${sid}`); } catch { state = null; }  // 서버를 다시 켜면 이전 대화는 없다.
  }
  if (!state) {
    state = await api(API, { method: "POST" });
    sid = state.session_id;
    storeSet("sid", sid);
  }
  render(state, true);
  applyDocStyle();
  applyZoom();
}

start().catch((e) => setStatus(`서버에 연결하지 못했습니다: ${e.message}`));
