/* 문서 편집기 화면의 동작.
   서버(editor/server.py)의 API를 부르고, 돌려받은 상태(state)로 화면을 다시 그린다.
   - 문서: 섹션마다 글 상자(textarea). 고치면 0.8초 뒤 서버에 저장한다.
   - 대화: 보내면 서버가 처리(사건 정리·초안·수정안·답변)하고 새 상태를 돌려준다.
   - 수정안: 도우미가 고친 글은 바뀐 줄을 표시해 보여 주고, 사용자가 [반영]/[취소]를 고른다. */

const API = "/api/sessions";
const EXAMPLES = [
  ["돈을 빌려줬는데 안 갚아요", "친구한테 돈을 빌려줬는데 안 갚아요. 소송하고 싶어요."],
  ["예시 사건으로 바로 초안 만들기",
   "원고 이영희(1985. 4. 2.생, 서울특별시 종로구 가상로 12)는 2025. 1. 10. 피고 박민수에게 2,500만 원을 " +
   "변제기 2025. 7. 10.로 정하여 빌려주었습니다. 계좌로 이체했고 차용증은 쓰지 않았습니다. " +
   "피고는 2025. 6. 20. \"7월 10일까지 꼭 갚겠다\"는 문자메시지를 보냈지만 갚지 않고 있습니다. " +
   "이자 약정은 없고 둘 다 개인입니다. 피고의 주소와 생년월일은 모릅니다. 소장 초안 만들어 주세요."],
];
const LINE_HEIGHTS = [1.6, 1.8, 2.0];

let sid = null;                 // 세션 ID. 브라우저에 저장해 두면 새로고침해도 같은 대화를 이어 간다.
let busy = false;               // 도우미가 메시지를 처리하는 중인지
let sectionNames = [];          // 서버가 알려 준 섹션 순서
const sectionEls = {};          // 섹션 이름 → {wrap, text, proposal, sources}
const saveTimers = {};          // 섹션 이름 → 저장 예약(0.8초 뒤)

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
  text.addEventListener("input", () => { autosize(text); scheduleSave(name); });
  const proposal = el("div", { class: "proposal" });
  const sources = el("details", { class: "sources" });
  proposal.hidden = true;
  sources.hidden = true;
  const wrap = el("div", { class: "section" },
    el("div", { class: "section-head" }, el("span", { class: "name" }, name)), text, proposal, sources);
  $("sections").append(wrap);
  return (sectionEls[name] = { wrap, text, proposal, sources });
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
    renderProposal(els.proposal, sec);
    renderSectionSources(els.sources, sec.sources);
  }
  const empty = sections.every((s) => !s.text && !s.proposal);
  $("empty-hint").hidden = !empty;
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
    el("div", { class: "proposal-actions" }, accept, reject),
  );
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
  return sources.map((s, i) => el("div", { class: "source" },
    `[자료 ${i + 1}] ${s.label} (${s.score.toFixed(3)})`,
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

function render(state, force = false) {
  renderSections(state.sections, force);
  renderMessages(state.messages);
  renderExamples(state.messages.length);
  $("summary").textContent = state.case_summary || "아직 없습니다.";
}

function setBusy(on) {
  busy = on;
  $("send").disabled = on;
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

// --- 툴바 ------------------------------------------------------------------------------------
function documentText() {
  // 파이썬 complaint.assemble()과 같은 모양: 제목, 그리고 섹션 이름 + 본문
  const parts = ["소    장", ""];
  for (const name of sectionNames) parts.push(name, sectionEls[name].text.value, "");
  return parts.join("\n").trimEnd() + "\n";
}

function applyDocStyle() {
  const font = Number(storeGet("docFont") || 15);
  const line = Number(storeGet("docLine") || 1.8);
  document.documentElement.style.setProperty("--doc-font", `${font}px`);
  document.documentElement.style.setProperty("--doc-line", String(line));
  $("line-height").textContent = `줄 간격 ${line}`;
  for (const name of sectionNames) autosize(sectionEls[name].text);
}

function changeFont(delta) {
  const font = Math.min(20, Math.max(12, Number(storeGet("docFont") || 15) + delta));
  storeSet("docFont", String(font));
  applyDocStyle();
}

function setupToolbar() {
  $("font-down").addEventListener("click", () => changeFont(-1));
  $("font-up").addEventListener("click", () => changeFont(1));
  $("line-height").addEventListener("click", () => {
    const now = Number(storeGet("docLine") || 1.8);
    const next = LINE_HEIGHTS[(LINE_HEIGHTS.indexOf(now) + 1) % LINE_HEIGHTS.length];
    storeSet("docLine", String(next));
    applyDocStyle();
  });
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

// --- 시작 ------------------------------------------------------------------------------------
async function start() {
  setupToolbar();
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
}

start().catch((e) => setStatus(`서버에 연결하지 못했습니다: ${e.message}`));
