"use strict";

const $ = (id) => document.getElementById(id);
const TOKEN_HEADER = "X-Operator-Token";
const TOKEN_KEY = "operatorToken";
/* localStorage 접근은 감싼다. 사생활 보호 모드나 "사이트 데이터 차단" 이면
   읽기 자체가 던지는데, 여기서 던지면 **이 파일이 통째로 안 실린다** — 아래
   테마 버튼까지 같이 죽어서 눌러도 아무 일이 없다 (브라우저로 재현했다). */
function tokenRead() {
  try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
}
function tokenWrite(value) {
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch (e) {
    /* 저장을 못 해도 이번 세션 동안은 쓸 수 있다 */
  }
}

let opToken = tokenRead();
let authEnabled = false;
let authConfigured = false;

function render() {
  const state = $("settings-state");
  const copy = $("settings-auth-copy");
  const btn = $("btn-auth-toggle");
  state.textContent = !authEnabled ? "인증 꺼짐" : authConfigured ? "인증 켜짐" : "서버 토큰 미설정";
  state.classList.toggle("locked", authEnabled && !authConfigured);
  copy.textContent = !authEnabled
    ? "현재 꺼져 있습니다. 제어 API를 토큰 없이 사용할 수 있습니다."
    : authConfigured
      ? "현재 켜져 있습니다. 모든 제어 요청에 운영자 토큰이 필요합니다."
      : "인증은 켜져 있지만 WEB_OPERATOR_TOKEN이 없어 제어 요청이 차단됩니다.";
  btn.textContent = authEnabled ? "끄기" : "켜기";
  btn.disabled = false;
}

async function refresh() {
  try {
    const response = await fetch("/api/operator-auth");
    const status = await response.json();
    authEnabled = !!status.enabled;
    authConfigured = !!status.configured;
    render();
  } catch (error) {
    $("settings-msg").textContent = "설정 상태를 읽지 못했습니다.";
  }
}

async function setAuthEnabled(next) {
  const btn = $("btn-auth-toggle");
  btn.disabled = true;
  $("settings-msg").textContent = "설정 반영 중…";
  try {
    const response = await fetch("/api/operator-auth", {
      method: "POST",
      headers: { "Content-Type": "application/json", [TOKEN_HEADER]: opToken },
      body: JSON.stringify({ enabled: next }),
    });
    const result = await response.json();
    if (result.auth === "required") {
      const entered = window.prompt(result.message + " — 운영자 토큰을 입력하세요", "");
      if (entered !== null) {
        opToken = entered.trim();
        tokenWrite(opToken);
        return setAuthEnabled(next);
      }
    }
    if (result.auth && typeof result.auth === "object") {
      authEnabled = !!result.auth.enabled;
      authConfigured = !!result.auth.configured;
    }
    render();
    $("settings-msg").textContent = result.message || (result.ok ? "설정을 반영했습니다." : "설정 변경에 실패했습니다.");
  } catch (error) {
    btn.disabled = false;
    $("settings-msg").textContent = "서버에 연결할 수 없습니다.";
  }
}

$("btn-auth-toggle").onclick = () => setAuthEnabled(!authEnabled);
refresh();

/* ── 화면 테마 ─────────────────────────────────────────────────────────
   적용·저장은 theme.js 가 한다 (<head> 에서 먼저 실행된다). 여기서는
   고른 것을 화면에 표시하고, 누르면 넘겨주기만 한다. */
const THEME_LABEL = { light: "라이트", dark: "다크", system: "시스템 동기화" };
const THEME_COPY = {
  light: "항상 밝게 표시합니다. 시스템이 다크여도 바뀌지 않습니다.",
  dark: "항상 어둡게 표시합니다. 시스템이 라이트여도 바뀌지 않습니다.",
  system: "이 기기의 설정을 따라갑니다. 시스템이 낮/밤을 바꾸면 같이 바뀝니다.",
};

function renderTheme() {
  const mode = window.Theme ? window.Theme.read() : "system";
  $("theme-state").textContent = THEME_LABEL[mode];
  // 저장이 막힌 브라우저(사생활 보호 모드 등)에서는 이번 세션에만 적용된다.
  // 그걸 안 적으면 새로고침 후 되돌아간 것을 고장으로 읽는다.
  const kept = !window.Theme || window.Theme.canPersist();
  $("theme-copy").textContent =
    THEME_COPY[mode] + (kept ? "" : " (이 브라우저는 저장을 막고 있어 새로고침하면 시스템 동기화로 돌아갑니다.)");
  document
    .querySelectorAll("[data-theme-set]")
    .forEach((btn) => btn.setAttribute("aria-pressed", String(btn.dataset.themeSet === mode)));
}

if (window.Theme) {
  document.querySelectorAll("[data-theme-set]").forEach((btn) => {
    btn.onclick = () => {
      window.Theme.set(btn.dataset.themeSet);
      renderTheme();
    };
  });
  renderTheme();
} else {
  // theme.js 가 안 실렸다 (캐시가 낡았거나 404). 버튼이 아무 일도 안 하는
  // 상태로 두면 눌러보고 고장인 줄 안다 — 잠그고 이유를 적는다.
  $("theme-state").textContent = "사용 불가";
  $("theme-copy").textContent = "theme.js 를 불러오지 못했습니다. 새로고침(Ctrl+Shift+R)을 해보세요.";
  document.querySelectorAll("[data-theme-set]").forEach((btn) => { btn.disabled = true; });
}
