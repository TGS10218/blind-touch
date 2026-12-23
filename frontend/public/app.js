/* 힘–변위 곡선 실시간 표시.
 *
 * 외부 라이브러리를 쓰지 않는다. 실습실이 오프라인일 수 있고
 * node_modules 는 레포에 넣지 않기로 되어 있다. Canvas 로 충분하다.
 */
"use strict";

const $ = (id) => document.getElementById(id);

/* 이 파일 한 벌을 **두 화면이 같이 쓴다** — 검사(/)와 로봇 조작(/control).
 * 화면을 나눈 뒤로 각 화면에 있는 조각이 다르다.
 *
 * 스크립트를 화면별로 쪼개지 않은 이유: 조작·판정 로직이 두 벌이 되면
 * 화면마다 다른 소리를 하게 된다 (CLAUDE.md §2 — 실제로 판정에서 한 번
 * 겪었다). 대신 **없는 조각에는 손을 대지 않는다.**
 *
 * 없는 요소에 `.onclick` 을 걸면 그 줄에서 스크립트가 통째로 죽고, 그
 * 아래 전부(스트림·텔레메트리·긴급 정지)가 같이 안 실린다. */
function bind(id, ev, fn) { const e = $(id); if (e) e[ev] = fn; return e; }
//: 이 화면에 그 묶음이 있나. 없으면 그 묶음의 폴링·그리기를 통째로 건너뛴다.
const has = (id) => !!$(id);
//: 운전 패널이 안 펼쳐졌나. **없는 화면(검사)에서도 참**이다.
//: 지금 쓰는 곳은 키보드 조그 하나뿐이고, 그게 이 함수의 존재 이유다 —
//: 검사 화면에서 화살표·Z·X 키가 로봇을 움직이면 안 된다. 로봇 상태 표시는
//: 이걸 안 본다 (읽기만 하므로 두 화면에 다 있다).
const opsHidden = () => { const o = $("ops"); return !o || o.hidden; };

const cv = $("plot"), ctx = cv ? cv.getContext("2d") : null;

let pts = [];                 // [disp_mm, force_n]
let limits = null;
let reviewing = null;         // 저장된 검사를 보는 중이면 run id. null 이면 실시간
let contact = null;           // 이번 곡선의 변위 원점 (접촉 감지 결과)
const MAX_PTS = 5000;

/* 최신 TCP 포즈·관절. 티칭 복사(아래)와 텔레옵 나침반(팔 방향)이 같이 쓴다.
   **선언이 여기 있어야 한다** — 나침반은 스크립트를 읽어 내려가는 도중
   tpDraw() 에서 이 값을 보는데, 아래쪽에 두면 TDZ 로 스크립트가 통째로 죽는다. */
let posLatest = { x: null, j: null };

const css = (n) => getComputedStyle(document.body).getPropertyValue(n).trim();

/* ── 축 범위: 데이터에 맞춰 늘리되 줄어들지 않게 (곡선이 튀지 않도록) ── */
let bounds = { x: 5, y: 10 };
function updateBounds() {
  for (const [x, y] of pts) {
    if (x > bounds.x) bounds.x = x;
    if (y > bounds.y) bounds.y = y;
  }
}

function draw() {
  if (!ctx) return;              // 곡선이 없는 화면(/control) — 그릴 것이 없다
  const W = cv.width, H = cv.height;
  const L = 52, R = 14, T = 14, B = 34;
  ctx.clearRect(0, 0, W, H);

  const xMax = Math.ceil(bounds.x / 5) * 5;
  const yMax = Math.ceil(bounds.y / 5) * 5;
  const px = (v) => L + (v / xMax) * (W - L - R);
  const py = (v) => H - B - (v / yMax) * (H - T - B);

  /* 격자 + 눈금 */
  ctx.strokeStyle = css("--grid"); ctx.lineWidth = 1;
  ctx.fillStyle = css("--muted");
  ctx.font = "11px ui-monospace, monospace";
  ctx.textAlign = "right"; ctx.textBaseline = "middle";
  for (let i = 0; i <= 5; i++) {
    const v = (yMax / 5) * i, y = Math.round(py(v)) + 0.5;
    ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(W - R, y); ctx.stroke();
    ctx.fillText(v.toFixed(0), L - 8, y);
  }
  ctx.textAlign = "center"; ctx.textBaseline = "top";
  for (let i = 0; i <= 5; i++) {
    const v = (xMax / 5) * i, x = Math.round(px(v)) + 0.5;
    ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, H - B); ctx.stroke();
    ctx.fillText(v.toFixed(0), x, H - B + 8);
  }

  /* 판정 기준 — glide 평균 밴드.
     예전에는 정상 샘플 기준선의 평균 ± kσ 였고, 지금은
     judgment_node.DEFAULT_LIMITS 의 고정 스펙 리밋이다 (limits.source="spec").
     **판정에 실제로 쓰이는 값과 같아야** 한다 — 다르면 조작자가 밴드 안인데
     NG 가 뜨는 걸 보게 된다. 서버가 /api/status 로 내려준다. */
  if (limits && limits.glide_mean_n) {
    const g = limits.glide_mean_n;
    ctx.fillStyle = css("--accent") + "18";
    ctx.fillRect(L, py(g.hi), W - L - R, Math.max(1, py(g.lo) - py(g.hi)));
    ctx.strokeStyle = css("--accent") + "55";
    ctx.setLineDash([4, 4]);
    for (const v of [g.lo, g.hi]) {
      const y = Math.round(py(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(W - R, y); ctx.stroke();
    }
    ctx.setLineDash([]);
  }

  /* 곡선 */
  if (pts.length > 1) {
    ctx.strokeStyle = css("--accent"); ctx.lineWidth = 2;
    ctx.lineJoin = "round"; ctx.beginPath();
    pts.forEach(([x, y], i) => (i ? ctx.lineTo(px(x), py(y)) : ctx.moveTo(px(x), py(y))));
    ctx.stroke();

    /* 진행 지점 강조 */
    const [lx, ly] = pts[pts.length - 1];
    ctx.fillStyle = css("--accent");
    ctx.beginPath(); ctx.arc(px(lx), py(ly), 3.5, 0, Math.PI * 2); ctx.fill();
  }

  /* 변위 원점 = 접촉 지점. 어느 높이에서 잰 곡선인지 그림 안에 남긴다. */
  if (contact != null) {
    const x = Math.round(px(0)) + 0.5;
    ctx.strokeStyle = css("--ok"); ctx.lineWidth = 1.5;
    ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, H - B); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = css("--ok");
    ctx.font = "11px ui-monospace, monospace";
    ctx.textAlign = "left"; ctx.textBaseline = "top";
    ctx.fillText(`접촉 Z ${contact.toFixed(2)} mm`, x + 5, T + 2);
  }
  requestAnimationFrame(draw);
}
requestAnimationFrame(draw);

/* ── 접촉 탐색 게이지 ──────────────────────────────────────── */
const zfmt = (v) => (v == null ? "–" : Number(v).toFixed(2) + " mm");

/* 게이지 눈금(임계치).
 *
 * 값의 출처가 셋이다 — 스트림에 실려 오는 threshold_n(가장 믿을 만함),
 * /api/config 의 기본값, 그리고 아무것도 없을 때의 가정값.
 *
 * 노드마다 임계치가 다르다는 게 함정이다. inspection_node 는 1.5 N 에서
 * 멈추고 force_publisher_logger 는 30 N 에서 멈추는데, 후자는
 * /inspection/contact 를 내지 않아 웹이 그 값을 알 길이 없다. 낮은 쪽을
 * 가정해두면 하강 내내 막대가 100% 에 붙어 거짓말을 한다.
 *
 * 그래서 확정된 값이 없는 동안에는 눈금을 실측에 맞춰 키운다. 막대가
 * 꽉 찬 채 멈춰 있는 것보다 눈금이 자라는 쪽이 정직하다. */
let threshold = 30;
let thresholdKnown = false;

/* ── 검사 노드 어휘 ────────────────────────────────────────────────
   검사 노드가 두 벌이라 상태 이름과 판정 라벨이 다르다 (backend/app/
   node_contract.py). **여기에 목록을 베껴두지 않는다** — 사본을 만들면
   노드가 늘거나 이름이 바뀔 때 화면만 조용히 옛날 어휘로 남는다.
   /api/config 가 합집합을 내려주고, 오기 전까지는 구 노드 기준으로 둔다. */
let CURVE_START = ["pressing"];        // 곡선 버퍼를 비울 상태
let DESCENT_START = ["searching"];     // 하강 게이지를 비울 상태

/* 검사 중이면 서버가 수동 조작을 거부한다 (main.py 의 _busy). 그런데 화면이
   그걸 말해주지 않아서, 조작자는 눌러보고 나서야 안다 — "패널엔 정지됨이라고
   써 있는데 조그가 왜 안 먹지" 가 된다. 상태 칩에 같이 적는다. */
let BUSY_STATES = ["picking", "inserting", "searching", "pressing",
                   "judging", "sorting"];

/* ── 원격 관찰용 ─────────────────────────────────────────────────
   실기 테스트를 한 사람이 돌리고 나머지가 각자 PC 에서 지켜본다. 그때
   지켜보는 쪽에 꼭 필요한 두 가지다.

   ① 지금 몇 번째인가 — 신 검사 노드는 트레이 16슬롯을 도는 동안
      slot_idx·total_slots·phase 를 상태에 실어 보낸다. 안 쓰면 관찰자는
      "돌고는 있는데 얼마나 남았지" 를 알 수 없다.

   ② 살아 있는가 — WebSocket 이 붙어 있어도 노드가 죽으면 마지막 상태가
      화면에 그대로 굳는다. 끊긴 것은 onclose 로 알 수 있지만 **조용히 멎은
      것**은 알 방법이 없다. 원격 관찰에서 제일 위험한 실패 모드다. */
let lastStreamAt = 0;          // 마지막으로 무엇이든 받은 시각
let lastStateText = "-";       // 정체 표시를 덧붙이기 전의 본문

function markStream() { lastStreamAt = Date.now(); }

function renderStateChip() {
  const el = $("state");
  if (!el) return;
  const quiet = lastStreamAt ? Math.round((Date.now() - lastStreamAt) / 1000) : 0;
  // 슬롯 사이 이동 구간에는 몇 초씩 조용한 것이 정상이다. 15초를 넘기면
  // 그때부터 몇 초째인지 밝힌다 — 판단은 보는 사람이 한다.
  const stale = lastStreamAt && quiet >= 15;
  el.textContent = lastStateText + (stale ? ` · ${quiet}초째 수신 없음` : "");
  el.classList.toggle("stale", !!stale);
}
setInterval(renderStateChip, 1000);
let VERDICT_SEV = { ok: "ok", margin: "margin", ng: "ng" };

/** 판정 라벨 → 화면 등급. 모르면 ng — 안전한 쪽으로 틀린다.
    값을 세 가지로 가두는 이유: 이 결과가 classList.add() 로 들어간다.
    서버가 주는 표라도 화면이 그대로 클래스 이름으로 쓰지는 않는다. */
const SEVS = ["ok", "margin", "ng"];
const sev = (verdict) =>
  SEVS.includes(VERDICT_SEV[verdict]) ? VERDICT_SEV[verdict] : "ng";

/** 판정 라벨의 표시 문구. 구 3단계는 한글로, 신 5대 코드는 이름 그대로. */
const VERDICT_KO = { ok: "OK", margin: "경계", ng: "NG" };

function showForce(f) {
  if (f.threshold_n) { threshold = f.threshold_n; thresholdKnown = true; }
  const d0 = Math.max(0, f.delta_fz_n || 0);
  // 아직 확정된 임계치가 없는데 실측이 그걸 넘었다 — 가정이 틀린 것이다.
  // 5N 단위로 올리되 **반드시 실측보다 크게** — 딱 맞게 올리면 그 순간 100%
  // 가 되어, 눈금이 자라는 중인데도 "임계치 도달" 처럼 보인다.
  if (!thresholdKnown && d0 >= threshold) threshold = Math.floor(d0 / 5) * 5 + 5;
  if (!has("descent")) return;   // 접촉 게이지가 없는 화면(/control)
  const thr = threshold;
  const d = Math.max(0, f.delta_fz_n || 0);
  const pct = Math.min(100, (d / thr) * 100);
  $("dz-val").textContent = `${d.toFixed(1)} / ${thr.toFixed(0)} N`;
  $("dz-fill").style.width = pct + "%";
  const el = $("descent");
  el.classList.remove("idle", "miss");
  el.classList.toggle("near", pct >= 70 && pct < 100);
  el.classList.toggle("hit", pct >= 100);
}

function showContact(c) {
  if (c.threshold_n) { threshold = c.threshold_n; thresholdKnown = true; }
  if (!has("m4")) return;        // 판정 요약이 없는 화면(/control)
  // posx 를 못 읽으면 노드가 z_mm 을 비워 보낸다. 그래도 접촉 사실은 알려야 한다.
  contact = c.z_mm == null ? null : Number(c.z_mm);
  $("m4").textContent = zfmt(c.z_mm);
  const z = contact == null ? "Z 측정 실패" : `Z ${contact.toFixed(2)} mm`;
  const el = $("contact-z");
  el.classList.toggle("hit", !!c.stopped_by_force);
  el.classList.toggle("miss", !c.stopped_by_force);
  el.textContent = c.stopped_by_force
    ? `접촉 감지 · ${z} · |ΔFz| ${Number(c.delta_fz_n || 0).toFixed(1)} N`
    : `접촉 없이 목표 깊이 도달 · ${z} — 지그가 비었는지 확인하세요`;
  const g = $("descent");
  g.classList.remove("idle", "near");
  g.classList.toggle("hit", !!c.stopped_by_force);
  g.classList.toggle("miss", !c.stopped_by_force);
  // 접촉 못 잡고 끝난 경우에도 막대를 끝까지 채운다 — "하강은 끝났다"는 뜻이다.
  $("dz-fill").style.width = "100%";
}

function resetDescent(msg) {
  contact = null;
  if (!has("descent")) return;   // 접촉 게이지가 없는 화면(/control)
  $("m4").textContent = "–";
  $("dz-val").textContent = "–";
  $("dz-fill").style.width = "0%";
  const el = $("descent");
  el.classList.remove("near", "hit", "miss");
  el.classList.toggle("idle", msg !== "탐색 중");
  const cz = $("contact-z");
  cz.classList.remove("hit", "miss");
  cz.textContent = msg;
}

/* ── 화면 갱신 ─────────────────────────────────────────────── */
/** 숫자면 "12.34 N", 아니면 "–". 노드마다 안 보내는 지표가 있다. */
const nfmt = (x) => (typeof x === "number" && isFinite(x)) ? x.toFixed(2) + " N" : "–";

function showResult(r) {
  if (r.limits) limits = r.limits;
  const v = $("verdict");
  if (!v) return;                // 판정 요약이 없는 화면(/control)
  // 색은 등급(ok/margin/ng)으로 칠하고, 글자는 노드가 준 판정 그대로 보여준다.
  // 신 노드의 recycle_coating 같은 값을 ok/margin/ng 로 뭉개면 조작자가
  // "왜 재활용인지" 를 화면에서 잃는다.
  v.className = "verdict " + sev(r.verdict);
  v.textContent = VERDICT_KO[r.verdict] || r.verdict || "–";
  $("m1").textContent = nfmt(r.break_loose_n);
  $("m2").textContent = nfmt(r.glide_mean_n);
  $("m3").textContent = nfmt(r.ripple_pp_n);
  $("reasons").textContent = (r.reasons || []).join("\n");
  if (r.contact_z_mm != null) {
    contact = Number(r.contact_z_mm);
    $("m4").textContent = zfmt(r.contact_z_mm);
  } else if (r.stop_z != null) {
    // 이 노드는 접촉 지점을 따로 내지 않는다. 최종 정지 Z 는 접촉 Z 와
    // 다른 값이라 contact 로 쓰지 않고, 빈 칸 대신 그대로 밝혀서 보여준다.
    $("m4").textContent = zfmt(r.stop_z);
    // 백엔드 사정("이 노드는 …을 보내지 않습니다")을 작업자 화면에 그대로
    // 쓰지 않는다. 보이는 값이 무엇인지만 말한다.
    $("contact-z").textContent =
      `가압을 마친 높이 Z ${Number(r.stop_z).toFixed(2)} mm (접촉 지점은 기록되지 않음)`;
  }
}

/* ── 이력 ──────────────────────────────────────────────────── */

/** <span class="cls">text</span>. text 는 항상 textContent 로 들어간다. */
function span(cls, text) {
  const e = document.createElement("span");
  if (cls) e.className = cls;
  e.textContent = text;
  return e;
}

async function loadHistory() {
  if (!has("history")) return;   // 최근 판정 목록이 없는 화면(/control)
  try {
    const { runs } = await (await fetch("/api/runs?limit=40")).json();
    const ol = $("history");
    ol.replaceChildren(...runs.map((r) => {
      const li = document.createElement("li");
      const t = new Date(r.ts * 1000).toLocaleTimeString("ko-KR", { hour12: false });

      // label 은 검사 노드가 넘겨 DB 에 그대로 저장된 값이다. 예전에는 이
      // 줄을 innerHTML 로 조립해서, label 에 태그가 섞이면 그대로 실행됐다.
      // 여기서는 텍스트 노드로만 붙는다.
      const left = span("", r.label || "#" + r.index);
      left.append(" ", span("t", t));
      if (r.contact_z_mm != null) {
        left.append(" ", span("t", `Z ${Number(r.contact_z_mm).toFixed(1)}`));
      }

      // DB 에는 노드가 준 판정 문자열이 그대로 들어 있다. 색은 등급으로.
      const verdict = String(r.verdict ?? "");
      const right = span("v", verdict.toUpperCase());
      right.classList.add(sev(verdict));

      li.append(left, right);
      if (r.id === reviewing) li.classList.add("sel");
      li.onclick = () => review(r.id);
      return li;
    }));
  } catch (e) { /* 이력이 꺼져 있으면 조용히 넘어간다 */ }
}

/* ── 로봇 움직임 기록 ────────────────────────────────────────────
   웹이 시킨 것만이 아니라 펜던트·SSH 로 움직인 것도 들어온다. 지켜보는
   사람에게는 "지금 누가 뭘 하고 있나" 가 이 목록으로 보인다. */
const MOTION_SOURCE = {
  web:      { text: "웹",   cls: "ok" },
  node:     { text: "노드", cls: "margin" },
  external: { text: "외부", cls: "ng" },
};

function motionRow(e) {
  const li = document.createElement("li");
  const src = MOTION_SOURCE[e.source] || { text: e.source || "?", cls: "ng" };
  const t = new Date(e.ts * 1000).toLocaleTimeString("ko-KR", { hour12: false });

  const left = span("", e.label || "");
  left.append(" ", span("t", t));
  // 지나온 거리를 보여준다. 순변위(dist_mm)로 쓰면 내려갔다 올라온 왕복이
  // 0mm 로 보인다.
  const travelled = (e.path_mm != null) ? e.path_mm : e.dist_mm;
  const moved = travelled >= 0.05 ? `${travelled.toFixed(1)}mm` : "";
  const turned = e.rot_deg >= 0.05 ? `${e.rot_deg.toFixed(0)}°` : "";
  const detail = [moved, turned, `${e.duration_s.toFixed(1)}s`]
    .filter(Boolean).join(" · ");
  left.append(" ", span("t", detail));

  const right = span("v", src.text);
  right.classList.add(src.cls);
  li.append(left, right);
  li.title = `${e.from.slice(0, 3).map((v) => v.toFixed(1)).join(", ")}`
           + `  →  ${e.to.slice(0, 3).map((v) => v.toFixed(1)).join(", ")}`
           + `   순변위 ${e.dist_mm}mm · 최고 ${e.peak_mm_s}mm/s`;
  return li;
}

function pushMotion(e) {
  const ol = $("motion");
  if (!ol) return;
  ol.prepend(motionRow(e));
  while (ol.children.length > 50) ol.lastElementChild.remove();
}

async function loadMotion() {
  try {
    const r = await (await fetch("/api/robot/events?limit=50")).json();
    const ol = $("motion");
    if (!ol) return;
    ol.replaceChildren(...(r.events || []).map(motionRow));
    const badge = $("motion-live");
    if (badge) {
      badge.textContent = r.moving ? "움직이는 중"
        : (r.events || []).length ? "정지" : (r.note ? "실기에서만" : "대기");
      badge.classList.toggle("busy", !!r.moving);
    }
  } catch (e) { /* 조용히 넘어간다 — 표시용이다 */ }
}

async function review(id) {
  try {
    const r = await (await fetch(`/api/runs/${id}`)).json();
    reviewing = id;
    pts = r.curve.map(([, d, f]) => [d, f]);
    bounds = { x: 5, y: 10 };
    updateBounds();
    if (r.limits) limits = r.limits;
    resetDescent(r.contact_z_mm == null ? "저장 당시 접촉 기록 없음" :
                 `저장된 접촉 지점 · Z ${Number(r.contact_z_mm).toFixed(2)} mm`);
    showResult(r);
    const b = $("live-badge");
    b.textContent = "리뷰 — 실시간으로";
    b.classList.add("review");
    loadHistory();
  } catch (e) { $("reasons").textContent = "저장된 곡선을 불러오지 못했습니다"; }
}

function goLive() {
  reviewing = null;
  pts = [];
  bounds = { x: 5, y: 10 };
  resetDescent("하강 대기");
  const b = $("live-badge");
  b.textContent = "실시간";
  b.classList.remove("review");
  loadHistory();
}
bind("live-badge", "onclick", goLive);

function connect() {
  // 페이지가 HTTPS 로 서빙되면 WebSocket 도 wss 여야 한다.
  // `tailscale serve` 를 쓰면 HTTPS 가 되므로 ws:// 를 박아두면 브라우저가 막는다.
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${scheme}//${location.host}/ws/stream`);
  ws.onopen = () => ($("mode").textContent = "연결됨");
  ws.onclose = () => {
    $("mode").textContent = "끊김 — 재연결 중";
    setTimeout(connect, 1500);          // 발표 중 끊겨도 알아서 붙게
  };
  ws.onmessage = (ev) => {
    markStream();          // 무엇이든 받았으면 살아 있다 (정체 표시용)
    const { kind, data } = JSON.parse(ev.data);
    // 저장된 검사를 보는 중에는 화면을 실시간으로 덮어쓰지 않는다.
    if (kind === "sample") {
      if (reviewing) return;
      pts.push([data.disp_mm, data.force_n]);
      if (pts.length > MAX_PTS) pts.shift();
      updateBounds();
    } else if (kind === "force") {
      if (!reviewing) showForce(data);
    } else if (kind === "contact") {
      if (!reviewing) showContact(data);
    } else if (kind === "state") {
      const busy = BUSY_STATES.includes(data.state);
      // 슬롯 진행은 신 검사 노드만 보낸다. 없으면 그냥 빠진다.
      const slot = (data.slot_idx == null) ? ""
        : ` · 슬롯 ${data.slot_idx + 1}/${data.total_slots || 16}`;
      lastStateText = data.state + slot
        + (data.message ? ` · ${data.message}` : "")
        + (busy ? " · 수동 조작 잠김" : "");
      stateBusy = busy;
      showRunEntry();
      $("state").classList.toggle("busy", busy);
      $("state").title = busy
        ? "검사가 도는 중입니다. 홈·조그·가압·텔레옵은 거부되고 긴급 정지만 받습니다."
        : "";
      renderStateChip();
      if (reviewing) return;
      // 새 하강이 시작되면 게이지를 비운다. 지난 접촉 Z 를 남겨두면
      // 지금 내려가는 개체의 값처럼 보인다.
      if (DESCENT_START.includes(data.state)) resetDescent("탐색 중");
      if (CURVE_START.includes(data.state)) { pts = []; bounds = { x: 5, y: 10 }; }
    } else if (kind === "result") {
      if (!reviewing) showResult(data);
      loadHistory();            // 방금 저장된 것이 목록에 뜨도록
    } else if (kind === "joints") {
      lastJoints = data;
      drawRobot(data);
    } else if (kind === "motion") {
      pushMotion(data);
      const badge = $("motion-live");
      if (badge) { badge.textContent = "정지"; badge.classList.remove("busy"); }
    } else if (kind === "telemetry") {
      showTelemetry(data);      // 예전에는 0.5초마다 따로 물어보던 것
    }
  };
}

/* 서버 호출은 전부 여기를 지난다. 끊겼을 때 문구가 8군데에 흩어져 있었다.
   실패는 예외로 올리지 않고 {ok:false} 로 돌려준다 — 호출부마다 표시할 곳이
   다르고(버튼 옆·카드 안·사이드바), 조작이 실패해도 화면은 살아 있어야 한다. */
const NET_FAIL = "서버에 연결할 수 없습니다";

/* ── 운영자 토큰 ─────────────────────────────────────────────────
   제어 API 는 이 헤더 없이는 401 이다 (backend/app/auth.py). 조회·이력·
   WebSocket 은 무인증이라 화면은 토큰 없이도 그대로 뜨고, 제어 버튼을
   처음 누를 때 물어본다 — 보기만 하는 사람에게 암호를 묻지 않기 위해서다.

   localStorage 에 둔다. 발표 중에 새로고침 한 번에 다시 묻는 것이
   긴급 정지가 필요한 순간에 제일 곤란하다. */
const TOKEN_HEADER = "X-Operator-Token";
const TOKEN_KEY = "operatorToken";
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
let askingToken = false;      // 텔레옵이 15Hz 로 부른다 — 창이 겹치면 안 된다
let authEnabled = false;
let authConfigured = false;

/* 401 을 받은 토큰 값. **같은 값으로는 자동으로 다시 묻지 않는다.**
   텔레옵 목표는 15Hz 로 나가므로, 한 번 취소한 뒤에도 계속 물으면 초당
   열다섯 번 창이 뜬다. 헤더의 인증 칩을 누르면 언제든 다시 물어본다. */
let rejectedToken = null;

function showAuth() {
  const el = $("auth");
  if (!el) return;
  if (!authEnabled) {
    el.textContent = "운영자 토큰 사용 안 함";
    el.classList.remove("locked");
    return;
  }
  // 토큰이 있다고 맞는 토큰은 아니다. 401 을 받은 값이면 그렇게 보여준다 —
  // "인증됨" 이라고 써놓고 버튼이 안 먹으면 서버가 죽은 줄로 오해한다.
  const rejected = opToken && opToken === rejectedToken;
  el.textContent = !authConfigured ? "서버 토큰 미설정"
                 : !opToken ? "운영자 인증 필요"
                 : rejected ? "운영자 토큰 거부됨"
                 : "운영자 인증됨";
  el.classList.toggle("locked", !authConfigured || !opToken || !!rejected);
}

function applyAuthStatus(s) {
  if (!s) return;
  authEnabled = !!s.enabled;
  authConfigured = !!s.configured;
  showAuth();
}

/** 토큰을 물어본다. 새로 받았으면 true. (prompt 는 동기라 재진입만 막으면 된다) */
function askToken(msg) {
  if (askingToken) return false;
  askingToken = true;
  try {
    const v = window.prompt(
      msg || "운영자 토큰 — 마스터 PC 의 backend/.env 에 있는 WEB_OPERATOR_TOKEN",
      "");
    if (v === null) return false;                 // 취소
    opToken = v.trim();
    if (opToken !== rejectedToken) rejectedToken = null;   // 새 값 — 다시 시도해본다
    tokenWrite(opToken);
    showAuth();
    return !!opToken;
  } finally {
    askingToken = false;
  }
}

async function postJSON(path, body, retry = true) {
  let j;
  try {
    const headers = { [TOKEN_HEADER]: opToken };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const r = await fetch(path, body === undefined
      ? { method: "POST", headers }
      : { method: "POST", headers, body: JSON.stringify(body) });
    j = await r.json();
  } catch (e) {
    return { ok: false, message: NET_FAIL, offline: true };
  }
  if (path === "/api/operator-auth" && j && j.auth) {
    applyAuthStatus(j.auth);
  }
  if (!authEnabled) return j;
  // 토큰이 없거나 틀렸다 — 그 값으로는 처음일 때만 묻고 그 호출로 재시도한다.
  // 서버에 토큰 자체가 설정되지 않은 경우(unconfigured)는 물어봐야 소용없다.
  if (j && j.auth === "required") {
    const first = opToken !== rejectedToken;   // 이 값이 거절된 걸 처음 봤나
    rejectedToken = opToken;
    showAuth();
    if (retry && first && askToken(`${j.message} — 입력하세요`)) {
      return postJSON(path, body, false);
    }
  }
  return j;
}

/* 헤더에서 누른 명령의 답 — **`#reasons` 에 쓰면 안 된다.**
   그 자리는 텔레메트리가 판정 사유로 매 프레임 덮어쓴다(이 파일의 판정 표시).
   거기 답을 쓰면 수백 ms 만에 지워져서 화면에는 **"눌러도 아무 반응이 없다"**
   로 보인다 — POST 는 나가고 응답도 받은 뒤인데도. 헤더 한 줄에 띄운다. */
let cmdMsg = "", cmdBad = false, cmdTimer = null;
function flashCmd(text, bad) {
  cmdMsg = String(text == null ? "" : text);
  cmdBad = !!bad;
  if (cmdTimer) { clearTimeout(cmdTimer); cmdTimer = null; }
  if (cmdMsg) cmdTimer = setTimeout(function () { cmdMsg = ""; showRunEntry(); }, 6000);
  showRunEntry();
}

/* sink 처럼 생겼지만 헤더로 보내는 것. procPost·startProgram 은 sink 에
   `textContent` 만 쓰므로 setter 하나로 갈아끼운다. */
const headSink = {
  set textContent(v) { flashCmd(v, false); },
  get textContent() { return cmdMsg; },
};

async function post(path) {
  const j = await postJSON(path);
  flashCmd(j.message || (j.ok ? "요청함" : "요청 실패"), !j.ok);
}
/* 로봇이 아무에게도 안 붙어 있으면 한 번 묻는다.

   `bringupUp` 만 보면 안 된다 — 그건 **이 웹이 띄운 것**만 안다. 다른 PC 나
   SSH 에서 띄운 브링업은 `robotLink.state === "external"` 로 잡히고, 그때는
   로봇이 멀쩡히 물려 있으므로 묻지 않는다.

   막지는 않는다. 노드만 띄워 서비스 응답을 보는 경우가 있다. */
bind("btn-start", "onclick", () => {
  if (!bringupUp && robotLink.state === "down" && !window.confirm(
    "로봇이 붙어 있지 않습니다 (브링업 꺼짐).\n" +
    "검사 노드가 명령을 보내도 로봇은 움직이지 않습니다.\n\n그래도 시작할까요?")) return;
  post("/api/start");
});
bind("btn-stop", "onclick", () => post("/api/stop"));
bind("auth", "onclick", () => askToken(
  opToken ? "운영자 토큰 변경 (비우면 저장된 토큰을 지웁니다)" : null));

showAuth();

/* 이 서버가 어느 브랜치에서 도는가.
   **판단은 서버가 한다** — 여기에 `!== "main"` 을 박으면 기준이 두 벌이 되고,
   기대 브랜치가 바뀌는 날 한쪽만 낡는다. 서버가 준 `ok` 를 그대로 쓴다.

   2026-08-27: 마스터 PC 가 `docs/result-report-p1b2` 를 반나절 물고 있었다.
   웹은 멀쩡히 떴고 고친 것만 화면에 안 나타났다. 아무도 몰랐다. */
function showBranch(repo) {
  const el = $("branch");
  if (!el) return;
  const bad = !!(repo && repo.ok === false);
  el.hidden = !bad;
  if (!bad) return;
  el.textContent = "브랜치 " + (repo.branch || "?");
  el.title = "이 서버는 '" + (repo.branch || "?") + "' 에서 돌고 있습니다 — "
           + "'" + (repo.expected || "main") + "' 이어야 합니다. "
           + "화면과 판정이 예전 것일 수 있습니다.";
}

/* 검사가 도는 중인데 로봇이 끊겼다 — **서버가 판단한 것을 그대로 보인다.**
   `procBusy && robotLink.state === "down"` 을 여기서 다시 쓰면 기준이 두 벌이
   된다. 서버의 `link_lost` 하나만 본다 (backend/app/main.py).

   2026-08-27: 브링업이 스스로 죽었는데 검사 노드는 살아서 슬롯 번호를 계속
   올렸다. 칩 두 개("검사 중"·"로봇 연결 없음")가 나란히 있었지만 그 둘이
   모순이라는 것은 사람이 조합해서 알아내야 했다. */
function showLinkLost(lost) {
  const el = $("link-lost");
  if (!el) return;
  const message = "⚠ 검사가 도는 중인데 로봇 연결이 끊겼습니다";
  // 툴팁에는 전문을 남긴다. 짧은 문구만으로는 "지금 보고 있는 곡선이 실제가
  // 아닐 수 있다" 와 "어디를 봐야 하나" 가 사라진다 — 조작자가 판단할 근거다.
  const full = message + " — 화면의 슬롯·곡선은 실제 동작이 아닐 수 있습니다. "
    + "로봇 조작 화면에서 브링업 로그를 확인하세요.";
  el.hidden = !lost;
  el.textContent = lost ? message : "";
  el.title = lost ? full : "";
}

fetch("/api/status").then((r) => r.json()).then((s) => {
  showBranch(s.repo);
  $("mode").textContent = s.mode === "ros" ? "ROS 연결" : "합성 데이터";
  if (s.ros_error) $("mode").title = "ROS 연동 실패: " + s.ros_error;
  if (s.limits) limits = s.limits;
  if (s.force) showForce(s.force);
  if (s.contact) showContact(s.contact);
  if (s.result) showResult(s.result);
  if (s.history) loadHistory();
  loadMotion();
}).catch(() => {});
fetch("/api/config").then((r) => r.json()).then((cfg) => {
  if (cfg.operator_auth) applyAuthStatus(cfg.operator_auth);
}).catch(() => {});

connect();

/* ── 운전 패널 — 브링업·검사 노드를 tmux 세션으로 켜고 끈다 ──────────
 *
 * 서버에 tmux 가 있을 때만 패널을 펼친다 (노트북 개발 환경에서는 숨김).
 * 로그는 offset 폴링으로 이어 받는다 — 파일 꼬리만 오가므로 가볍다.
 */
const PHASE_KO = {
  stopped: "정지됨", starting: "기동 중…", running: "실행 중",
  connected: "DRCF 연결", authority: "제어권 획득", ready: "준비 완료",
};
const REAL_CHECKLIST =
  "실기(real) 모드로 로봇 브링업을 시작합니다.\n\n" +
  "  ✔ 슬랙에 '로봇 사용 시작'을 알렸습니까?\n" +
  "  ✔ 현장에 E-Stop을 누를 사람이 있습니까?\n" +
  "  ✔ 로봇 동작 반경에 사람·물체가 없습니까?\n" +
  "  ✔ 티칭펜던트가 자동(원격) 모드입니까?\n\n" +
  "모두 확인했으면 [확인]을 누르세요.";

const cards = [...document.querySelectorAll(".proc[data-proc]")].map((el) => ({
  el, name: el.dataset.proc, offset: 0,
  dot: el.querySelector("[data-dot]"), phase: el.querySelector("[data-phase]"),
  msg: el.querySelector("[data-msg]"), log: el.querySelector("[data-log]"),
  attach: el.querySelector("[data-attach]"),
  info: el.querySelector("[data-runinfo]"),
  warnBox: el.querySelector("[data-warnings]"),
  warnSignature: "",
  messageCycle: el.querySelector("[data-message-cycle]"),
  messagePage: el.querySelector("[data-message-page]"),
  noticeItems: [],
  noticeIndex: 0,
  noticeSignature: "",
  noticeAction: null,
  noticeQueue: [],
  noticeTimer: null,
}));

/* 브링업 카드는 상시 운전 상태와 명령 결과가 동시에 생긴다. 두 <p>를 함께
   보이면 좁은 카드에서 겹치므로, 명령 결과를 먼저 보여주고 남은 상태·경고를
   한 건씩 순환한다. 같은 문구는 큐에 다시 넣지 않는다. */
const PROC_NOTICE_MS = 4000;

function renderCardNotice(card) {
  if (!card.info || !card.messageCycle) return;
  if (card.noticeTimer) {
    clearTimeout(card.noticeTimer);
    card.noticeTimer = null;
  }

  const persistent = card.noticeItems || [];
  const action = card.noticeAction;
  const item = action || (persistent.length
    ? persistent[card.noticeIndex % persistent.length]
    : null);

  card.info.hidden = true;
  card.msg.hidden = true;
  if (card.messagePage) card.messagePage.hidden = true;

  if (!item) {
    card.messageCycle.hidden = true;
    return;
  }

  card.messageCycle.hidden = false;
  if (action) {
    card.msg.className = "proc-msg" + (item.bad ? " bad" : "");
    card.msg.textContent = item.text;
    card.msg.hidden = false;
  } else {
    card.info.className = "run-info" + (item.kind ? " " + item.kind : "");
    card.info.textContent = item.text;
    card.info.hidden = false;
    if (card.messagePage && persistent.length > 1) {
      card.messagePage.textContent =
        `${(card.noticeIndex % persistent.length) + 1}/${persistent.length}`;
      card.messagePage.hidden = false;
    }
  }

  if (action || persistent.length > 1) {
    card.noticeTimer = setTimeout(function () {
      if (card.noticeAction) {
        card.noticeAction = card.noticeQueue.shift() || null;
      } else if (card.noticeItems.length > 1) {
        card.noticeIndex = (card.noticeIndex + 1) % card.noticeItems.length;
      }
      renderCardNotice(card);
    }, PROC_NOTICE_MS);
  }
}

/* ⚠ 경고는 순환하지 않는다. 넷이 동시에 뜨면 순환에서는 각각 16초 중 4초만
   보인다 — 위험할수록 덜 보이는 셈이다. 여기서는 전부 한꺼번에 세워둔다. */
function setCardWarnings(card, items) {
  if (!card.warnBox) return;
  const clean = (items || []).filter(function (item) {
    return item && item.text;
  });
  const signature = JSON.stringify(clean);
  if (signature === card.warnSignature) return;
  card.warnSignature = signature;

  card.warnBox.replaceChildren.apply(card.warnBox, clean.map(function (item) {
    const li = document.createElement("li");
    // 서버가 준 문자열이 섞인다 (auto_stopped). textContent 로만 넣는다.
    li.textContent = item.text;
    return li;
  }));
  card.warnBox.hidden = clean.length === 0;
}

function setCardPersistentNotices(card, items) {
  if (!card.info) return;
  const clean = (items || []).filter(function (item) {
    return item && item.text;
  });
  const signature = JSON.stringify(clean);
  if (signature === card.noticeSignature) return;

  const current = card.noticeItems[card.noticeIndex]
    ? card.noticeItems[card.noticeIndex].text
    : "";
  card.noticeItems = clean;
  card.noticeSignature = signature;
  const keep = clean.findIndex(function (item) { return item.text === current; });
  card.noticeIndex = keep >= 0 ? keep : 0;
  if (!card.noticeAction) renderCardNotice(card);
}

function enqueueCardNotice(card, text, bad) {
  if (!card.info) {
    card.msg.textContent = text || "";
    card.msg.classList.toggle("bad", !!bad);
    return;
  }
  if (!text) return;
  const item = { text: text, bad: !!bad };
  const duplicate = (card.noticeAction && card.noticeAction.text === text)
    || card.noticeQueue.some(function (queued) { return queued.text === text; });
  if (duplicate) return;

  if (card.noticeAction) card.noticeQueue.push(item);
  else card.noticeAction = item;
  renderCardNotice(card);
}

function clearCardActionNotices(card) {
  if (!card.info) {
    card.msg.textContent = "";
    card.msg.classList.remove("bad");
    return;
  }
  card.noticeAction = null;
  card.noticeQueue = [];
  renderCardNotice(card);
}

async function procPost(name, action, body, sink) {
  // 카드가 없는 화면(검사)에서도 부를 수 있게, DOM 대신 "메시지를 어디에 쓸지"
  // 를 받는다. PR #45 로 운전 패널이 /control 로 갈리면서 검사 화면에는
  // .proc 카드가 하나도 없다 — 카드에 묶어두면 헤더 버튼이 조용히 죽는다.
  const j = await postJSON(`/api/proc/${name}/${action}`, body || {});
  const message = j.message || "";
  if (typeof sink === "function") sink(message, !j.ok || !!j.offline);
  else if (sink) sink.textContent = message;
  if (j.robot_link) showRobotLink(j.robot_link);
  if (!j.offline) pollProc();        // 버튼 반응이 바로 보이게
  return j;
}

async function procAction(card, action, body) {
  clearCardActionNotices(card);
  return procPost(card.name, action, body, function (text, bad) {
    enqueueCardNotice(card, text, bad);
  });
}

/* 기동 절차 — **DOM 이 아니라 값에서** 판단한다.
   조작 화면은 카드 입력에서 값을 읽고, 검사 화면은 카드가 없어서 물어본다.
   확인창·조작자 이름·takeover 는 **여기 한 곳**에서만 본다 — 화면이 갈릴
   때마다 절차가 갈리면, 한쪽에서만 체크리스트가 빠진다.
   돌려주는 값: true(요청 보냄) · "need-operator" · false(사용자가 취소) */
function startProgram(name, opts, sink) {
  const o = opts || {};
  const body = {};
  if (o.mode) {
    body.mode = o.mode;
    body.operator = (o.operator || "").trim();
    if (body.mode === "real") {
      if (!body.operator) return "need-operator";
      if (!window.confirm(REAL_CHECKLIST)) return false;
      body.confirm = true;
    }
  }
  // 다른 곳에서 브링업이 돌고 있으면 시작하는 순간 그 연결이 끊긴다.
  // 서버도 409 로 막지만, 여기서 먼저 무슨 일이 일어나는지 말한다.
  if (name === "bringup" && robotLink.state === "external") {
    if (!window.confirm(
      "다른 곳에서 브링업이 돌고 있습니다.\n" +
      "이 웹이 띄운 것이 아니라, 다른 PC 나 SSH 에서 띄운 것입니다.\n\n" +
      "지금 시작하면 그쪽 연결이 끊깁니다.\n" +
      "로봇이 움직이는 중이면 위험합니다 — 슬랙으로 먼저 확인하세요.\n\n" +
      "정말 넘겨받을까요?")) return false;
    body.takeover = true;
  }
  procPost(name, "start", body, sink);
  return true;
}

function startCard(card) {
  const modeSel = card.el.querySelector("[data-mode]");
  const operator = card.el.querySelector("[data-operator]");
  clearCardActionNotices(card);
  const sink = function (text, bad) { enqueueCardNotice(card, text, bad); };
  const r = startProgram(card.name, modeSel ? {
    mode: modeSel.value, operator: operator ? operator.value : "",
  } : {}, sink);
  if (r === "need-operator") {
    enqueueCardNotice(card, "실기 기동에는 조작자 이름이 필요합니다", true);
  }
  return r;
}

for (const card of cards) {
  card.el.querySelector("[data-start]").onclick = () => startCard(card);
  card.el.querySelector("[data-stop]").onclick = () => {
    const body = {};
    if (card.name === "bringup" && procBusy) {
      if (!window.confirm("검사가 진행 중입니다. 브링업을 강제로 끊으면 로봇이 동작 중에 멈춥니다.\n정말 정지할까요?")) return;
      body.force = true;
    }
    procAction(card, "stop", body);
  };
}

/* 헤더의 [브링업] — 검사 시작 바로 옆에서 누른다.

   화면에 따라 값을 어디서 얻는지만 다르고, **절차는 startProgram() 한 곳**이다.
     조작 화면(/control) — 카드의 모드·조작자 입력을 그대로 쓴다
     검사 화면(/)        — 카드가 없다(PR #45). 실기(real) 전용으로 이름만 묻는다

   **검사 화면은 real 전용이다 (2026-08-27 확정).** 모드 선택을 여기에 넣지 마라.
   여기서 브링업을 누르는 상황은 실기 준비이고, 에뮬레이터는 이 영역에서 쓸 일이
   없다. virtual 이 필요한 것은 노트북에서 화면을 만질 때인데 그때는 /control 을
   연다 — 거기 카드에 모드 선택이 그대로 있다.
   모드를 확인창으로 물으면 "[취소]=virtual" 같은 헷갈리는 창이 되기도 한다. */
const bringupCard = cards.find(function (c) { return c.name === "bringup"; });
const OPERATOR_KEY = "opName";
function askOperator() {
  let prev = "";
  try { prev = localStorage.getItem(OPERATOR_KEY) || ""; } catch (e) { /* 사파리 비공개 */ }
  const v = window.prompt("실기(real) 브링업 — 조작자 이름", prev);
  if (v === null) return null;                    // 취소
  const name = v.trim().slice(0, 20);
  try { if (name) localStorage.setItem(OPERATOR_KEY, name); } catch (e) { /* 무시 */ }
  return name;
}
bind("btn-bringup", "onclick", function () {
  // ── 켜져 있으면 내린다 ──────────────────────────────────────────
  // 로봇 연결이 끊기는 동작이라 되돌리기 번거롭다. 검사 중이면 거절하고,
  // 아니면 한 번 묻는다.
  if (bringupUp) {
    if (procBusy) {
      flashCmd("검사가 도는 중에는 브링업을 내리지 않습니다", true);
      return;
    }
    // 검사 노드는 브링업 없이는 로봇에 붙지 못한다. 브링업만 내리면 화면에
    // "검사 노드 ON · 로봇 연결 없음" 이 남는데, 켜져 있다고 적어놓고 아무것도
    // 못 하는 상태다. 켠 역순으로 같이 내린다 — 무엇이 내려가는지 먼저 적는다.
    const alsoNode = nodeUp;
    if (!window.confirm(
      "브링업을 내립니다 — 로봇 연결이 끊깁니다." +
      (alsoNode ? "\n검사 노드도 같이 내립니다 (브링업 없이는 로봇에 붙지 못합니다)." : "") +
      "\n\n계속할까요?")) return;
    stopStack(alsoNode);
    return;
  }

  // ── 꺼져 있으면 띄운다 ──────────────────────────────────────────
  if (bringupCard) {                              // 조작 화면 — 카드가 여기 있다
    if (startCard(bringupCard) === "need-operator") {
      // 이름 칸이 화면 밖일 수 있다. 데려가지 않으면 눌러도 아무 일이 없어 보인다.
      bringupCard.el.scrollIntoView({ block: "center", behavior: "smooth" });
      const op = bringupCard.el.querySelector("[data-operator]");
      if (op) op.focus();
    }
    return;
  }
  const name = askOperator();
  if (name === null) { flashCmd("브링업을 취소했습니다", false); return; }
  if (!name) {
    flashCmd("실기 기동에는 조작자 이름이 필요합니다", true);
    return;
  }
  startProgram("bringup", { mode: "real", operator: name }, headSink);
});

/* 모두 내려 처음 상태로.

   **순서는 서버가 정한다** (`_RESET_ORDER`). 여기서 프로그램 이름을 늘어놓으면
   실습이 하나 늘어날 때 한쪽만 낡는다 — 서버는 자기가 관리하는 목록을 안다.

   이력(DB)은 안 지운다. 여기서 내리는 것은 실행 중인 프로세스뿐이다. */
bind("btn-reset", "onclick", async function () {
  if (!window.confirm(
    "모두 내려 처음 상태로 되돌립니다.\n\n" +
    "검사 중이면 먼저 로봇과 검사 시퀀스를 안전 정지합니다.\n" +
    "그 다음 실습 · 검사 노드 · 브링업을 내리고 로봇 연결을 끊습니다.\n" +
    "검사 이력은 지우지 않습니다.\n\n계속할까요?")) return;
  const button = this;
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "초기화 중…";
  flashCmd("검사와 실행 프로세스를 정리하는 중입니다", false);
  try {
    const j = await postJSON("/api/proc/reset", {});
    flashCmd(j.message || (j.ok ? "처음 상태로 되돌렸습니다" : "초기화 실패"), !j.ok);
  } finally {
    button.disabled = false;
    button.textContent = label;
    pollProc();
  }
});

/* 켠 역순으로 내린다 — 검사 노드가 먼저, 브링업이 나중.
   브링업을 먼저 끊으면 검사 노드가 컨트롤러를 잃은 채로 남는다.

   답은 **합쳐서 한 줄로** 적는다. 둘을 따로 쓰면 뒤엣것이 앞엣것을 덮어서
   검사 노드가 내려갔는지 알 수 없다. */
async function stopStack(alsoNode) {
  const said = [];
  if (alsoNode) {
    const j = await procPost("node", "stop", {}, null);
    // 서버 메시지에 이미 프로그램 제목이 들어 있다 — 접두사를 붙이면 두 번 나온다.
    said.push(j.ok ? "검사 노드 정지" : (j.message || "검사 노드를 내리지 못했습니다"));
  }
  const j2 = await procPost("bringup", "stop", {}, null);
  said.push(j2.ok ? "브링업 정지" : (j2.message || "브링업을 내리지 못했습니다"));
  flashCmd(said.join(" · "), !j2.ok);
}

/* 검사 노드 — **입력이 없다.** supervisor 의 `node` 는 `modes: ()` 라
   조작자 이름도 확인창도 안 탄다 (브링업의 모드를 따라간다). 그래서 카드를
   거치지 않고 바로 부른다.

   이 노드가 떠야 `/inspection/start` 서비스가 생긴다. 없으면 "검사 시작" 이
   부를 상대가 없어서 **"/inspection/start 서비스가 없습니다"** 가 뜬다 —
   예전에는 이 버튼이 /control 에만 있어서 검사 화면만 보던 사람은 왜 안
   되는지 몰랐다. */
bind("btn-node", "onclick", function () {
  if (nodeUp) {
    if (procBusy) {
      flashCmd("검사가 도는 중에는 검사 노드를 내리지 않습니다", true);
      return;
    }
    if (!window.confirm(
      "검사 노드를 내립니다.\n" +
      "검사 시작·정지 서비스(/inspection/*)가 사라집니다.\n\n계속할까요?")) return;
    procPost("node", "stop", {}, headSink);
    return;
  }
  // 브링업 없이도 노드는 뜬다. 다만 로봇에 못 붙는다 — 막지 않고 알린다.
  if (!bringupUp && !window.confirm(
    "브링업이 아직 안 떠 있습니다.\n" +
    "검사 노드는 뜨지만 로봇에 붙지 못합니다.\n\n그래도 띄울까요?")) return;
  procPost("node", "start", {}, headSink);
});

/* 기동 버튼 하나의 켜짐/꺼짐 — 브링업과 검사 노드가 **같은 코드**를 쓴다.
   복사하면 한쪽만 낡는다 (이 레포가 여러 번 물린 자리).

   **켜짐/꺼짐을 글씨로 적는다.** 예전에는 떠 있으면 `disabled` 로만 두어서,
   눌러도 아무 일이 없고 왜 안 되는지는 title 에만 있었다 — 그것도 "반응이
   없다" 의 한 종류다. 지금은 상태가 버튼에 보이고, 눌러서 내릴 수도 있다. */
function syncPowerBtn(id, label, up, tmux, titleOn, titleOff) {
  const b = $(id);
  if (!b) return;
  // tmux 가 없으면 이 웹이 아무것도 못 띄운다 — 버튼을 숨긴다.
  b.hidden = !tmux;
  b.setAttribute("aria-pressed", up ? "true" : "false");
  b.textContent = label + (up ? " ON" : " OFF");
  b.disabled = false;
  b.title = up ? titleOn : titleOff;
}

/* 기동 버튼 상태 — pollProc 이 부른다. 헤더의 순서가 곧 하는 순서다:
   브링업 → 검사 노드 → 검사 시작 → 정지 → 긴급 정지. */
let bringupUp = false;
let nodeUp = false;
function syncPowerBtns(st) {
  const progs = st.programs || {};
  bringupUp = !!(progs.bringup || {}).running;
  nodeUp = !!(progs.node || {}).running;

  syncPowerBtn("btn-bringup", "브링업", bringupUp, st.tmux,
    procBusy ? "검사가 도는 중에는 브링업을 내리지 않습니다"
             : "브링업이 떠 있습니다 — 누르면 내립니다",
    bringupCard ? "로봇 브링업을 시작합니다 — 검사 시작 전에 필요합니다"
                : "실기(real) 브링업을 시작합니다 — 검사 시작 전에 필요합니다");

  syncPowerBtn("btn-node", "검사 노드", nodeUp, st.tmux,
    procBusy ? "검사가 도는 중에는 검사 노드를 내리지 않습니다"
             : "검사 노드가 떠 있습니다 — 누르면 내립니다",
    bringupUp ? "검사 노드를 띄웁니다 — /inspection/start 서비스가 생깁니다"
              : "브링업이 먼저 떠 있어야 로봇에 붙습니다");
}

/* 실행 중인 진입점 한 줄 (디버그).
   검사가 도는 동안만 보이고 끝나면 사라진다. 아는 것만 적는다 — 이 웹이 띄운
   프로그램의 진입점만 안다. 다른 PC·SSH 에서 띄운 것은 무슨 파일인지 모르므로
   그때는 비워둔다. */
let stateBusy = false;
let runEntry = null;
function showRunEntry() {
  const el = $("run-entry");
  if (!el) return;
  const running = !!(runEntry && (procBusy || stateBusy));
  // 명령의 답이 진입점 표시보다 우선한다 — 방금 누른 것에 대한 대답이라
  // 몇 초는 남아 있어야 한다. 지나면 원래 표시로 돌아간다.
  const text = cmdMsg || (running ? runEntry : "");
  el.textContent = text;
  el.classList.toggle("on", !!text);
  el.classList.toggle("bad", !!(cmdMsg && cmdBad));
}

/* 로봇이 지금 누군가에게 물려 있나. 세 가지를 구분해서 보여준다 —
   특히 "다른 곳에서 돌고 있다" 를 놓치면 브링업을 눌러 남의 작업을 끊는다.
   슈퍼바이저는 자기 tmux 세션만 알기 때문에, 다른 PC·SSH 에서 띄운 브링업은
   운전 패널 카드에 "정지됨" 으로 보인다. */
let robotLink = { state: "down" };

const LINK_VIEW = {
  ours:     { text: "로봇 연결됨",       cls: "link-ours",
              tip: "이 웹이 띄운 브링업이 컨트롤러에 붙어 있습니다." },
  external: { text: "⚠ 다른 곳에서 사용 중", cls: "link-external",
              tip: "이 웹이 띄운 것이 아닌 브링업이 로봇을 잡고 있습니다. "
                 + "브링업을 시작하면 그 연결이 끊깁니다 — 슬랙으로 먼저 확인하세요." },
  starting: { text: "브링업 기동 중",     cls: "link-starting",
              tip: "브링업은 떴는데 컨트롤러에서 아직 값이 오지 않습니다." },
  down:     { text: "로봇 연결 없음",     cls: "link-down",
              tip: "어디에서도 브링업이 돌고 있지 않습니다." },
};

function showRobotLink(link) {
  robotLink = link || { state: "down" };
  const el = $("robot-link");
  if (!el) return;
  const v = LINK_VIEW[robotLink.state] || LINK_VIEW.down;
  const where = robotLink.where === "this_pc" ? " (이 PC 의 SSH)"
              : robotLink.where === "unknown" ? " (다른 PC 로 보임)" : "";
  // 펜던트가 잡고 있으면 링크 상태보다 이게 먼저다. 우리 브링업이 떠 있어도
  // 웹 명령은 안 먹는다 — 모르면 "버튼이 왜 안 먹지" 를 겪는다.
  if (robotLink.pendant) {
    el.textContent = "✋ 펜던트가 잡고 있음";
    el.className = "chip link-external";
    el.title = "누군가 티칭 펜던트로 로봇을 직접 잡고 있습니다 (직접 교시). "
             + "이 상태에서는 웹의 이동 명령이 먹지 않습니다.";
    return;
  }
  el.textContent = v.text + where;
  el.className = "chip " + v.cls;
  el.title = v.tip + (robotLink.age_s != null ? ` (마지막 수신 ${robotLink.age_s}초 전)` : "");
}

let procBusy = false;
async function pollProc() {
  let st;
  try { st = await (await fetch("/api/proc")).json(); }
  catch (e) { return; }
  // 로봇 링크는 tmux 와 무관하다. 오히려 tmux 가 없는(= 이 웹이 브링업을
  // 못 띄우는) 환경일수록 "다른 곳에서 돌고 있다" 를 봐야 한다.
  showRobotLink(st.robot_link);
  procBusy = !!st.inspection_busy;
  const progs = st.programs || {};
  const nodeProg = progs.node || {};
  // 이 웹이 띄운 검사 노드일 때만 진입점을 안다 (supervisor.status 의 entry).
  runEntry = nodeProg.running ? (nodeProg.entry || null) : null;
  showRunEntry();
  syncPowerBtns(st);
  showLinkLost(st.link_lost);
  // tmux 가 없으면 이 웹은 브링업을 못 띄운다 (노트북 개발 환경 등).
  // 로봇 조작 화면은 이 패널이 전부라 그냥 두면 빈 화면이 되므로,
  // 왜 비었는지를 대신 말한다.
  const absent = $("ops-absent");
  if (absent) absent.hidden = !!st.tmux;
  if (!st.tmux) return;
  // 운전 패널은 두 조각이다 — 브링업·검사 노드(#ops)와 로봇 조작(#ops-manual).
  // 열마다 높이가 독립이어야 해서 한 요소로 묶지 않았다.
  const opsCard = $("ops");
  if (opsCard) opsCard.hidden = false;
  const opsManual = $("ops-manual");
  if (opsManual) opsManual.hidden = false;
  const ext = st.external_real || {};
  const rbMsg = $("rb-msg");     // 로봇 조작 화면에만 있다
  if (rbMsg && ext.active) {
    const hint = ext.managed
      ? "웹 관리 세션 외에 추가 실기 연결 흔적"
      : "웹 밖(SSH 등) 실기 연결 흔적";
    rbMsg.textContent =
      `⚠ ${hint} 감지 — 수동 조작을 차단합니다. 기존 real 연결을 먼저 정리하세요`;
  } else if (rbMsg && (rbMsg.textContent.startsWith("⚠ 웹 밖(") ||
                       rbMsg.textContent.startsWith("⚠ 웹 관리 세션 외에"))) {
    rbMsg.textContent = "";
  }
  for (const card of cards) {
    const p = st.programs[card.name];
    if (!p) continue;
    card.dot.className = "dot " + p.phase;
    card.phase.textContent = PHASE_KO[p.phase] || p.phase;
    card.phase.classList.remove("danger");
    // 로봇이 비상 정지면 브링업의 "준비 완료" 는 거짓말이 된다 — 덮는다.
    // 브링업 프로세스는 죽이지 않는다: 펜던트 복구 후 제어권을 되찾을 수 있다.
    if (card.name === "bringup" && p.running && lastRobotState && lastRobotState.danger) {
      card.phase.textContent = "⛔ " + lastRobotState.label + " — 제어 풀림";
      card.phase.classList.add("danger");
      card.phase.title = "펜던트에서 복구 후에도 준비 완료로 돌아오지 않으면 브링업을 재기동하세요";
      card.dot.className = "dot stopped";
    }
    card.attach.textContent = p.running ? `현장 화면: ${p.attach}` : "";
    card.el.querySelector("[data-start]").disabled = p.running;
    card.el.querySelector("[data-stop]").disabled = !p.running;

    // 새로고침해도 "지금 뭐가 돌고 있는지" 가 크게 보여야 한다.
    // 도는 동안엔 모드·조작자 입력을 실제 값으로 맞추고 잠근다.
    const modeSel = card.el.querySelector("[data-mode]");
    const opInput = card.el.querySelector("[data-operator]");
    if (modeSel) {
      if (p.running && p.mode) {
        modeSel.value = p.mode;
        if (p.operator) opInput.value = p.operator;
      }
      modeSel.disabled = p.running;
      opInput.disabled = p.running;
    }
    card.el.classList.toggle("mode-real", p.running && p.mode === "real");
    if (card.info) {
      const notices = [];    // 순환해도 되는 것 — 위험을 알리지 않는 상태 문구
      const warnings = [];   // ⚠ — 순환하지 않고 상시 세워둔다
      if (p.running && p.mode) {
        const t = p.started_at
          ? new Date(p.started_at * 1000).toLocaleTimeString("ko-KR",
              { hour12: false, hour: "2-digit", minute: "2-digit" })
          : "";
        if (p.mode === "real") {
          warnings.push({ text: `⚠ 실물 로봇(real) 구동 중 · 조작자 ${p.operator || "?"}`
            + (t ? ` · ${t} 기동` : "") });
        } else {
          notices.push({ kind: p.mode,
            text: `에뮬레이터(virtual) 구동 중` + (t ? ` · ${t} 기동` : "") });
        }
      } else if (p.auto_stopped) {
        // 워치독이 끊어 정지시킨 것 — 다음 기동 전까지 사유를 계속 보여준다.
        const t2 = p.auto_stopped_at
          ? new Date(p.auto_stopped_at * 1000).toLocaleTimeString("ko-KR",
              { hour12: false, hour: "2-digit", minute: "2-digit" })
          : "";
        warnings.push({ text: `⚠ ${p.auto_stopped}` + (t2 ? ` (${t2})` : "") });
      }

      // 긴 문장 하나에 이어 붙이지 않고 한 줄씩 세운다. 다만 순환은 시키지
      // 않는다 — 안 보이는 4초 동안 조작자가 화면을 보고 있을 수 있다.
      const link = st.link || {};
      if (p.running && p.mode === "real" &&
          (link.state === "flaky" || link.state === "lost")) {
        warnings.push({ text: "⚠ 로봇 응답 없음" });
      }
      /* 실기 브링업이 도는데 백엔드가 합성이면 웹 긴급 정지가 컨트롤러에
         나가지 않는다. 새 기동은 서버가 막지만, 이미 떠 있는 것은 막을 수
         없으니 화면이 계속 말해줘야 한다 — 물리 E-Stop 밖에 없는 상태다. */
      if (p.running && p.mode === "real" && st.source_mode &&
          st.source_mode !== "ros") {
        warnings.push({ text: "⚠ 백엔드 ROS 미연결 — 웹 긴급 정지 불가" });
      }
      if (card.name === "bringup" && ext.active && p.mode === "real") {
        warnings.push({ text: "⚠ 웹 밖 실기 연결 흔적 감지" });
      }
      setCardWarnings(card, warnings);
      setCardPersistentNotices(card, notices);
    }
  }

  // 실습 프로그램 — 실제 실행 중인 항목을 기준으로 공용 실행/정지를 잠근다.
  // 드롭다운의 현재 선택값으로 정지 대상을 추측하면 다른 실습을 멈출 수 있다.
  runningPractice = null;
  for (const [name, p] of Object.entries(st.programs)) {
    if (name.startsWith("practice") && p.running) {
      runningPractice = name;
      const sp = p.params && p.params.speed ? ` · 속도 ${p.params.speed}%` : "";
      const pm = $("practice-msg");
      if (pm) pm.textContent = `${p.title} 실행 중${sp} · ${p.attach}`;
    }
  }
  syncMotionRunner();
}

/* 로그는 카드마다 따로 묻지 않고 한 번에 받는다.
   카드 5개 × 1.5초면 시간당 12,000 요청이었다 — tailnet 너머로는 체감된다. */
async function pollLogs() {
  const q = cards.map((c) => `${c.name}:${c.offset}`).join(",");
  let logs;
  try { logs = (await (await fetch(`/api/proc/logs?offsets=${q}`)).json()).logs; }
  catch (e) { return; }              // 다음 폴링에서 다시
  for (const card of cards) {
    const j = logs[card.name];
    if (!j) continue;
    if (j.offset < card.offset) card.log.textContent = "";   // 로그가 새로 시작됨
    if (j.text) {
      card.log.textContent = (card.log.textContent + j.text).slice(-30000);
      card.log.scrollTop = card.log.scrollHeight;
    }
    card.offset = j.offset;
  }
}

pollProc();
setInterval(pollProc, 2000);
setInterval(() => { const o = $("ops"); if (o && !o.hidden) pollLogs(); }, 1500);

/* ── 긴급 정지 + 수동 조작 ──────────────────────────────────────
 *
 * 긴급 정지는 확인창 없이 즉시 나간다. 결과는 헤더 아래가 아니라
 * 버튼 옆 상태로 보여준다. 나머지 조작은 서버가 검사 중이면 거부한다.
 */
async function doEstop(btn) {
  btn.textContent = "정지 중…";
  const j = await postJSON("/api/estop");
  /* ok=false 는 "정지 명령이 컨트롤러까지 가지 않았다" 는 뜻이다 — 백엔드가
     ROS 에 못 붙어 합성 모드로 떨어진 경우가 그렇다. 성공과 같은 글씨로 적으면
     조작자가 세워졌다고 읽고 물리 E-Stop 을 누를 타이밍을 놓친다. */
  const head = j.offline ? "[긴급 정지 — 서버 응답 없음]"
             : j.ok ? "[긴급 정지]"
             : "[⚠ 긴급 정지가 로봇에 나가지 않았습니다 — 물리 E-Stop 을 누르세요]";
  // #reasons 는 텔레메트리가 덮어쓴다. 긴급 정지야말로 그러면 안 되므로
  // 헤더 줄에 띄우고, 검사 화면이면 판정 자리에도 같이 남긴다.
  const line = head + " " + (j.message || "");
  flashCmd(line, !j.ok || !!j.offline);
  if ($("reasons")) $("reasons").textContent = line;
  btn.textContent = "긴급 정지";
}
// 헤더와 로봇 조작 카드, 두 군데. 급할 때 손 가까운 쪽을 누른다.
document.querySelectorAll("#btn-estop, [data-estop]")
  .forEach((b) => (b.onclick = () => doEstop(b)));

let motionBusy = false;   // 모션 명령이 서버에서 완료 응답을 줄 때까지 true

async function robotCmd(cmd, body) {
  const m = $("rb-msg");
  m.textContent = "동작 중…";
  motionBusy = true;        // 서버도 잠그지만(sync + 잠금) 연타 자체를 막는다
  setManualDisabled(true);
  const j = await postJSON(`/api/robot/${cmd}`, body || {});
  m.textContent = j.message || (j.ok ? "완료" : "실패");
  motionBusy = false;
  setManualDisabled(false);
}

function setManualDisabled(on) {
  // 실행 중에도 공용 정지와 긴급 정지는 살아 있어야 한다.
  document.querySelectorAll("#manual button:not(.estop):not(.motion-stop)")
    .forEach((b) => { b.disabled = on; });
  const select = $("motion-select");
  if (select) select.disabled = on;
  if (!on) syncMotionRunner();
}

document.querySelectorAll("[data-jog]").forEach((b) => {
  b.onclick = () => {
    const [axis, dir] = b.dataset.jog.split(",");
    robotCmd("jog", { axis, dir: +dir, step: +$("jog-step").value });
  };
});

/* 키보드 조그 — 입력 필드에서는 문자를 가로채지 않는다.
   로봇 좌표계 기준 Z-가 들기, Z+가 내리기다. */
const JOG_KEYS = {
  ArrowLeft: ["x", -1], ArrowRight: ["x", 1],
  ArrowUp: ["y", 1], ArrowDown: ["y", -1],
  z: ["z", -1], Z: ["z", -1],
  x: ["z", 1], X: ["z", 1],
};
document.addEventListener("keydown", (e) => {
  const target = e.target;
  if (target && (target.matches("input, textarea, select, button") || target.isContentEditable)) return;
  const jog = JOG_KEYS[e.key];
  if (!jog || e.repeat || motionBusy || opsHidden()) return;
  e.preventDefault();
  robotCmd("jog", { axis: jog[0], dir: jog[1], step: +$("jog-step").value });
});
bind("btn-home", "onclick", () => {
  if (window.confirm("로봇이 홈 자세로 움직입니다. 동작 반경에 사람·물체가 없습니까?"))
    robotCmd("home", {});
});
bind("btn-press", "onclick", () => robotCmd("press", { depth: 2, speed: 2 }));
/* 데모·실습 실행은 아래의 공용 드롭다운 처리에서 한 곳으로 묶는다. */

/* ── 로봇 자세 개략도 — joint_states 를 받아 2D 스틱 피겨로 그린다 ──
 *
 * 각도는 실제값(J1~J6), 링크 길이는 M0609 비례 근사. 왼쪽은 측면(J2·J3·J5),
 * 오른쪽은 위에서 본 J1 방향. 데모 모션을 돌리면 여기서 같이 움직인다.
 */
let lastJoints = null;
let lastRobotState = null;   // 텔레메트리의 로봇 상태. 브링업 카드 표시에도 쓴다
//: 마지막으로 **보낸** 그리퍼 명령. 실제 물린 상태를 읽어오는 것이 아니라,
//: 공압이 빠졌거나 물린 게 있으면 그림과 실물이 다를 수 있다 (web-hmi.md).
//: 그래서 개략도도 "모름" 을 따로 그린다 — null 이면 점선이다.
let lastGripper = null;
const rcv = $("robot-view"), rctx = rcv ? rcv.getContext("2d") : null;
//: 집게가 **열렸다 닫히는 과정**을 그린다. 값이 툭 바뀌면 조작자가 그 변화를
//: 놓친다 — 캔버스는 깜빡이지 않아서, 눈을 떼고 있으면 언제 바뀌었는지
//: 알 수 없다. 실기도 ~1초 걸려 닫히므로 그 시간을 그대로 쓴다 (Pose.GRIP_MS).
//:
//: 이 줄은 app.js **최상위**다 — 여기서 예외가 나면 아래 전부(텔레메트리,
//: 스트림, 운전 패널)가 통째로 안 실린다. pose.js 가 낡은 채 캐시되어
//: gripAnim 이 없을 수 있으므로(두 파일은 따로 캐시된다) 그때는 애니메이션만
//: 포기하고 화면은 뜨게 한다. half() 가 undefined 면 drawGripper 가 state 로
//: 떨어지고, set() 이 false 면 부르는 쪽이 직접 다시 그린다.
const gripAnim = (window.Pose && Pose.gripAnim)
  ? Pose.gripAnim(() => drawRobot(lastJoints))
  : { set: () => false, half: () => undefined, stop: () => {}, state: () => null };

function drawRobot(j) {
  if (!rctx) return;
  const W = rcv.width, H = rcv.height, D = Math.PI / 180;
  rctx.clearRect(0, 0, W, H);
  rctx.strokeStyle = css("--line");
  rctx.strokeRect(0.5, 0.5, W - 1, H - 1);

  if (!j) {
    rctx.fillStyle = css("--muted");
    rctx.font = "12px ui-monospace, monospace";
    rctx.textAlign = "center";
    // 검사 화면에는 브링업 버튼이 없다 — 어디로 가야 하는지까지 말한다.
    rctx.fillText(has("ops") ? "joint_states 수신 없음 — 브링업을 켜세요"
                             : "joint_states 수신 없음 — 로봇 조작 화면에서 브링업을 켜세요",
                  W / 2, H / 2);
    return;
  }
  const [j1, j2, j3, , j5] = j;       // j4·j6 는 개략도에 안 그린다

  /* 측면 — 바닥에서 어깨, J2(수직 기준)·J3·J5 체인 */
  const S = 62, bx = W * 0.30, by = H - 28;
  // J3·J5 는 이전 링크 기준 상대각 (0 = 일직선). 수직(위) 기준 누적각으로 변환.
  const a1 = j2 * D, a2 = (j2 + j3) * D, a3 = (j2 + j3 + j5) * D;
  const shoulder = [bx, by - 0.45 * S];
  const elbow = [shoulder[0] + Math.sin(a1) * S, shoulder[1] - Math.cos(a1) * S];
  const wrist = [elbow[0] + Math.sin(a2) * 0.9 * S, elbow[1] - Math.cos(a2) * 0.9 * S];
  const tool = [wrist[0] + Math.sin(a3) * 0.35 * S, wrist[1] - Math.cos(a3) * 0.35 * S];

  rctx.strokeStyle = css("--muted");
  rctx.beginPath(); rctx.moveTo(bx - 30, by); rctx.lineTo(bx + 30, by); rctx.stroke();
  rctx.lineWidth = 5; rctx.lineCap = "round"; rctx.lineJoin = "round";
  rctx.strokeStyle = css("--accent");
  rctx.beginPath();
  rctx.moveTo(bx, by); rctx.lineTo(...shoulder); rctx.lineTo(...elbow);
  rctx.lineTo(...wrist); rctx.stroke();
  rctx.strokeStyle = css("--ng");
  rctx.beginPath(); rctx.moveTo(...wrist); rctx.lineTo(...tool); rctx.stroke();
  // 그리퍼 — 열림이면 넓게, 닫힘이면 좁게, 모르면 점선. 히스토리 화면과
  // 같은 모양을 쓴다 (pose.js). 두 화면의 그림이 다르면 어느 쪽을 믿을지
  // 알 수 없다.
  Pose.drawGripper(rctx, wrist, tool, {
    state: lastGripper, half: gripAnim.half(), size: 21, color: css("--ng"),
  });
  rctx.lineWidth = 1;
  rctx.fillStyle = css("--accent");
  for (const p of [shoulder, elbow, wrist])
    { rctx.beginPath(); rctx.arc(p[0], p[1], 4, 0, 7); rctx.fill(); }

  /* 평면 — J1 방향 + 수평 도달 거리 */
  const cx = W * 0.78, cy = H * 0.47, R = 46;
  const reach = Math.max(0.15, Math.abs(Math.sin(a1)) + 0.9 * Math.abs(Math.sin(a2)));
  const hx = cx + Math.cos((j1 - 90) * D) * R * Math.min(1, reach);
  const hy = cy + Math.sin((j1 - 90) * D) * R * Math.min(1, reach);
  rctx.strokeStyle = css("--grid");
  rctx.beginPath(); rctx.arc(cx, cy, R, 0, 7); rctx.stroke();
  rctx.lineWidth = 4; rctx.strokeStyle = css("--accent");
  rctx.beginPath(); rctx.moveTo(cx, cy); rctx.lineTo(hx, hy); rctx.stroke();
  rctx.lineWidth = 1;
  rctx.fillStyle = css("--muted");
  rctx.font = "10.5px ui-monospace, monospace"; rctx.textAlign = "center";
  rctx.fillText("측면", bx, 14);
  rctx.fillText("위에서 (J1)", cx, 14);
  rctx.textAlign = "left";
  rctx.fillText(`J ${j.map((v) => v.toFixed(0)).join(" ")}`, 8, H - 8);
  rctx.textAlign = "right";
  rctx.fillText(Pose.gripperLabel(lastGripper), W - 8, H - 8);
}
drawRobot(null);

/* ── 실습·데모 공용 실행기 ────────────────────────────────────
 *
 * 상시 버튼은 홈·살짝 누르기만 남긴다. 실습 3종과 데모 4종은 한 드롭다운에서
 * 고르고 실행/정지한다. 정지는 선택값이 아니라 실제 실행 상태를 본다.
 */
let runningPractice = null;

const MOTION_ACTIONS = {
  practice1: { kind: "practice" },
  practice2: { kind: "practice" },
  practice3: { kind: "practice" },
  demo: {
    kind: "demo",
    confirm: "데모 모션: 홈 → 좌우 스윙 → 홈, 약 8초간 로봇이 움직입니다.",
  },
  demo_infinity: {
    kind: "demo",
    confirm: "데모 모션 2: Infinity Sweep, 약 12초간 부드러운 8자 스윕을 합니다.",
  },
  demo_bow: {
    kind: "demo",
    confirm: "데모 모션 3: Bow + Present, 약 11초간 전진 인사 후 좌우 소개 동작을 합니다.",
  },
  demo_showcase: {
    kind: "demo",
    confirm: "데모 모션 4: Inspection Showcase, 약 10초간 좌·중·우 포인트를 차례로 보여줍니다.",
  },
};

function syncMotionRunner() {
  const select = $("motion-select");
  const run = $("btn-motion-run");
  const stop = $("btn-motion-stop");
  const busy = motionBusy || !!runningPractice;
  if (select) select.disabled = busy;
  if (run) run.disabled = busy;
  if (stop) stop.disabled = !busy;
}

async function startSelectedMotion() {
  const select = $("motion-select");
  const pm = $("practice-msg");
  if (!select) return;
  const name = select.value;
  const action = MOTION_ACTIONS[name];
  const label = select.options[select.selectedIndex].textContent;
  if (!action) {
    if (pm) pm.textContent = "실습 또는 데모를 선택하세요";
    return;
  }

  if (action.kind === "demo") {
    if (!window.confirm(
        action.confirm + "\n동작 반경에 사람·물체가 없습니까?")) return;
    await robotCmd(name, {});
    return;
  }

  const sp = window.prompt(
    `${label} — 로봇 실행 속도 % (1~100)\n처음이면 10~20 으로 시작하세요.`, "20");
  if (sp === null) return;
  const speed = parseInt(sp, 10);
  if (!(speed >= 1 && speed <= 100)) {
    if (pm) pm.textContent = "속도는 1~100 사이 정수여야 합니다";
    return;
  }
  if (!window.confirm(
      `${label}을(를) 속도 ${speed}%로 시작합니다. 로봇이 움직입니다.\n` +
      "동작 반경에 사람·물체가 없습니까?\n\n" +
      "⚠ 실기(real)에서는 티칭 좌표가 현재 작업대 배치와 맞는지 확인된\n" +
      "경우에만 돌리세요. 안 맞으면 로봇이 옛 좌표로 그대로 갑니다.")) return;

  const run = $("btn-motion-run");
  if (run) run.disabled = true;
  select.disabled = true;
  const j = await postJSON(`/api/proc/${name}/start`, { speed });
  if (pm) pm.textContent = j.message || "";
  if (!j.offline && j.ok !== false) runningPractice = name;
  syncMotionRunner();
  if (!j.offline) pollProc();
}

bind("btn-motion-run", "onclick", startSelectedMotion);

bind("btn-motion-stop", "onclick", async () => {
  const pm = $("practice-msg");
  let j;
  if (runningPractice) {
    j = await postJSON(`/api/proc/${runningPractice}/stop`);
    if (!j.offline && j.ok !== false) runningPractice = null;
  } else if (motionBusy) {
    // 데모 API는 동기 모션이다. 별도 종료 API 대신 기존 안전 정지를 사용한다.
    j = await postJSON("/api/estop");
  } else {
    return;
  }
  if (pm) pm.textContent = j.message || "";
  syncMotionRunner();
  if (!j.offline) pollProc();
});

syncMotionRunner();

/* ── 마우스 텔레옵 — 좌클릭 드래그 추종 + 우클릭 그리퍼 토글 ──────
 *
 * 마우스 이벤트를 명령 큐로 만들지 않는다. 서버는 "최신 목표" 하나만
 * 유지하고(latest-wins), 동기 소스텝이 끝날 때마다 그 목표를 향해 다음
 * 스텝을 간다 (backend/app/teleop_math.py). 여기서는 목표를 15Hz로 죽여
 * 보내고, 누르고 있는 동안 움직임이 없어도 200ms마다 재전송한다 —
 * 서버 데드맨(0.6초)의 하트비트다. 손을 떼면/패드를 벗어나면/창이
 * 포커스를 잃으면 즉시 정지를 보낸다. 못 보내도 데드맨이 세운다.
 *
 * 매핑: 누른 지점이 원점(= 그 순간의 로봇 위치)이고, 드래그한 만큼이
 * 목표 오프셋이다. 누르는 순간 로봇이 튀지 않는다.
 */
let TP_RANGE = 80;                    // /api/config 가 서버 값으로 덮는다
let TP_RANGE_Z = 20;                  // Z 는 일부러 좁다 (teleop_math.RANGE_Z_MM)
const tpad = $("teleop-pad"), tpc = tpad ? tpad.getContext("2d") : null;
let tpArmed = false, tpDrag = false, tpBeat = null, tpOriginPx = null;
let tpTarget = [0, 0, 0], tpRobot = [0, 0, 0], tpActive = false, tpStep = "";
let tpLastSend = 0, tpGripBusy = false;
/* 버튼이 지금 눌려 있는가. tpDrag 와 다르다 — tpDrag 는 서버가 세션을
   열어준 뒤에야 켜지고, 그 사이(tailnet 경유면 수백 ms)의 mouseup 을
   놓치면 "버튼을 뗐는데 세션이 켜지는" 상태가 된다. */
let tpPressed = false, tpStarting = false;

/* 화면 방향 보정.
 *
 * 패드는 베이스 좌표계를 그린다. 그런데 조작자가 로봇의 어느 쪽에 서 있는지
 * 웹은 알 수 없다 — 마주보고 서면 베이스 +X 가 나를 향하고 +Y 는 내 오른쪽이라,
 * "위로 끌었는데 오른쪽으로 간다" 가 된다. 방향을 하나로 정할 수 없으니
 * 조작자가 맞추게 한다. 브라우저에 기억시켜 매번 고르지 않게 한다. */
let tpRot = 0;                        // 화면을 베이스 기준으로 몇 도 돌려 볼 것인가
try { tpRot = Number(localStorage.getItem("tpRot")) || 0; } catch (e) { tpRot = 0; }

const RAD = Math.PI / 180;
/** 베이스 XY → 화면 XY (회전 적용). 화면 y 는 아래가 +라 그리는 쪽에서 뒤집는다. */
function baseToView(x, y) {
  const c = Math.cos(tpRot * RAD), s2 = Math.sin(tpRot * RAD);
  return [x * c - y * s2, x * s2 + y * c];
}
/** 화면 XY → 베이스 XY (역회전). */
function viewToBase(x, y) {
  const c = Math.cos(-tpRot * RAD), s2 = Math.sin(-tpRot * RAD);
  return [x * c - y * s2, x * s2 + y * c];
}

const tpScale = () => Math.min(tpad.width, tpad.height) / 2 / (TP_RANGE * 1.15);
const tpClamp = (v) => Math.max(-TP_RANGE, Math.min(TP_RANGE, v));
const tpClampZ = (v) => Math.max(-TP_RANGE_Z, Math.min(TP_RANGE_Z, v));

function tpEvtPx(e) {
  const r = tpad.getBoundingClientRect();
  return [(e.clientX - r.left) * (tpad.width / r.width),
          (e.clientY - r.top) * (tpad.height / r.height)];
}
function tpEvtMm(e) {                 // 누른 지점 기준 베이스 오프셋 [mm]
  const [x, y] = tpEvtPx(e), sc = tpScale();
  // 화면에서 잰 뒤 베이스로 되돌린다 — 화면 방향 설정이 여기서 흡수된다.
  const [bx, by] = viewToBase((x - tpOriginPx[0]) / sc,
                              -(y - tpOriginPx[1]) / sc);
  return [tpClamp(bx), tpClamp(by)];
}

function tpDraw() {
  if (!tpc) return;
  const W = tpad.width, H = tpad.height, sc = tpScale();
  tpc.clearRect(0, 0, W, H);
  tpc.font = "10.5px ui-monospace, monospace";
  tpc.textBaseline = "top";
  tpc.fillStyle = css("--muted");
  tpc.textAlign = "left";
  tpc.fillText(`±${TP_RANGE}mm · 휠 = Z ±${TP_RANGE_Z}mm`, 6, 5);
  tpc.textAlign = "right";
  tpc.fillText(tpArmed ? (tpDrag ? tpStep || "추적 중"
                                 : "좌클릭 끌기 · 휠 Z · 우클릭 그리퍼")
                       : "꺼짐 — [켜기]를 누르세요", W - 6, 5);
  if (!tpArmed) { tpCompass(W, H); return; }

  const org = tpDrag ? tpOriginPx : [W / 2, H / 2];
  /** 베이스 오프셋 → 화면 픽셀 */
  const P = (v) => {
    const [vx, vy] = baseToView(v[0], v[1]);
    return [org[0] + vx * sc, org[1] - vy * sc];
  };

  // 작업 범위 — 누른 지점 기준 사각형. 회전해도 축에 붙어 있어야 하므로
  // 네 꼭짓점을 각각 변환해서 그린다.
  tpc.strokeStyle = css("--grid");
  tpc.beginPath();
  [[-1, -1], [1, -1], [1, 1], [-1, 1]].forEach(([sx, sy], i) => {
    const [px, py] = P([sx * TP_RANGE, sy * TP_RANGE]);
    i ? tpc.lineTo(px, py) : tpc.moveTo(px, py);
  });
  tpc.closePath();
  tpc.stroke();
  tpc.beginPath();
  for (const [a, b] of [[[0, -TP_RANGE], [0, TP_RANGE]],
                        [[-TP_RANGE, 0], [TP_RANGE, 0]]]) {
    const p1 = P(a), p2 = P(b);
    tpc.moveTo(p1[0], p1[1]); tpc.lineTo(p2[0], p2[1]);
  }
  tpc.stroke();

  // 로봇(누적 명령 위치) — 파란 점, 목표(마우스) — 붉은 원
  const [rx, ry] = P(tpRobot);
  tpc.fillStyle = css("--accent");
  tpc.beginPath(); tpc.arc(rx, ry, 7, 0, 7); tpc.fill();
  if (tpDrag) {
    const [tx, ty] = P(tpTarget);
    tpc.strokeStyle = css("--ng"); tpc.lineWidth = 1.5;
    tpc.beginPath(); tpc.moveTo(rx, ry); tpc.lineTo(tx, ty); tpc.stroke();
    tpc.beginPath(); tpc.arc(tx, ty, 5, 0, 7); tpc.stroke();
    tpc.lineWidth = 1;
  }

  tpZBar(W, H);
  tpCompass(W, H);
}

/* Z 막대 — 오른쪽 가장자리. 휠이 무엇을 움직이는지 눈에 보여야 한다.
   위가 +Z(들기), 아래가 -Z(내리기). 아래쪽을 붉게 칠해 "이쪽이 위험" 을 말한다. */
function tpZBar(W, H) {
  const x = W - 26, top = 34, bot = H - 20, mid = (top + bot) / 2;
  const half = (bot - top) / 2;
  const zPx = (z) => mid - (z / TP_RANGE_Z) * half;

  tpc.fillStyle = css("--ng") + "1A";
  tpc.fillRect(x - 6, mid, 12, bot - mid);       // 아래쪽 = 내려가는 방향
  tpc.strokeStyle = css("--line");
  tpc.strokeRect(x - 6, top, 12, bot - top);
  tpc.beginPath();
  tpc.moveTo(x - 6, mid); tpc.lineTo(x + 6, mid);
  tpc.stroke();

  const z = tpDrag ? tpTarget[2] : tpRobot[2];
  tpc.fillStyle = css("--accent");
  tpc.beginPath();
  tpc.moveTo(x - 9, zPx(z)); tpc.lineTo(x + 9, zPx(z));
  tpc.lineTo(x + 9, zPx(z) + 3); tpc.lineTo(x - 9, zPx(z) + 3);
  tpc.closePath(); tpc.fill();

  tpc.fillStyle = css("--muted");
  tpc.textAlign = "center"; tpc.textBaseline = "bottom";
  tpc.fillText("Z↑", x, top - 2);
  tpc.textBaseline = "top";
  tpc.fillText(`${z >= 0 ? "+" : ""}${z.toFixed(1)}`, x, bot + 3);
  tpc.textBaseline = "top";
}

/* 나침반 — 왼쪽 아래. **어느 쪽이 팔이고 어느 쪽이 베이스인지** 보여준다.
 *
 * 조작자가 로봇의 어디에 서 있는지 웹은 모른다. 그래서 방향을 대신 정해주지
 * 않고, 지금 화면이 실제로 어느 쪽을 가리키는지만 정직하게 그린다.
 * 팔 방향은 posx(베이스→TCP 방위)로 구한다 — 실측이라 추측이 아니다. */
function tpCompass(W, H) {
  const cx = 48, cy = H - 42, r = 26;

  tpc.strokeStyle = css("--line");
  tpc.beginPath(); tpc.arc(cx, cy, r, 0, 7); tpc.stroke();

  // 베이스 축 화살표
  const axis = (bx, by, label, color) => {
    const [vx, vy] = baseToView(bx, by);
    const ex = cx + vx * r * 0.82, ey = cy - vy * r * 0.82;
    tpc.strokeStyle = color; tpc.lineWidth = 1.5;
    tpc.beginPath(); tpc.moveTo(cx, cy); tpc.lineTo(ex, ey); tpc.stroke();
    tpc.lineWidth = 1;
    tpc.fillStyle = color;
    tpc.textAlign = "center"; tpc.textBaseline = "middle";
    tpc.fillText(label, cx + vx * (r + 9), cy - vy * (r + 9));
  };
  axis(1, 0, "+X", css("--muted"));
  axis(0, 1, "+Y", css("--muted"));

  // 팔 방향 — 베이스에서 TCP 를 향하는 방위. 그 반대편이 베이스 쪽이다.
  if (posLatest.x) {
    const bearing = Math.atan2(posLatest.x[1], posLatest.x[0]);
    const [vx, vy] = baseToView(Math.cos(bearing), Math.sin(bearing));
    tpc.strokeStyle = css("--accent"); tpc.lineWidth = 3;
    tpc.beginPath();
    tpc.moveTo(cx - vx * r * 0.95, cy + vy * r * 0.95);
    tpc.lineTo(cx + vx * r * 0.95, cy - vy * r * 0.95);
    tpc.stroke();
    tpc.lineWidth = 1;
    tpc.fillStyle = css("--accent");
    tpc.beginPath();
    tpc.arc(cx + vx * r * 0.95, cy - vy * r * 0.95, 3.5, 0, 7);
    tpc.fill();

    tpc.textAlign = "center"; tpc.textBaseline = "middle";
    tpc.fillText("팔", cx + vx * (r + 11), cy - vy * (r + 11));
    tpc.fillStyle = css("--muted");
    tpc.fillText("축", cx - vx * (r + 11), cy + vy * (r + 11));
  } else {
    tpc.fillStyle = css("--muted");
    tpc.textAlign = "center"; tpc.textBaseline = "middle";
    tpc.fillText("위치 —", cx, cy);
  }
  tpc.textBaseline = "top";
}

async function tpSend() {
  tpLastSend = performance.now();
  const j = await postJSON("/api/robot/teleop/target",
                           { dx: tpTarget[0], dy: tpTarget[1],
                             dz: tpTarget[2] || 0 });
  // 끊긴 것은 넘긴다 — 다음 하트비트에서 다시. 계속 끊기면 서버 데드맨이 세운다.
  if (!j.offline) {
    if (j.teleop) {
      tpActive = !!j.teleop.active;
      tpRobot = j.teleop.cmd || tpRobot;
      tpStep = j.teleop.step || "";
    }
    if (!j.ok && tpDrag) tpEnd(false);   // 서버 쪽에서 세션이 끝났다 (자동 정지)
  }
  tpDraw();
}

async function tpStart(e) {
  // tpStarting — 응답 대기 중의 재클릭을 막는다. 이게 없으면 tpBeat 인터벌이
  // 이중으로 생겨 하나가 영영 안 꺼진다.
  if (!tpArmed || e.button !== 0 || tpDrag || tpStarting) return;
  e.preventDefault();
  tpPressed = true;
  tpOriginPx = tpEvtPx(e);
  tpTarget = [0, 0, 0]; tpRobot = [0, 0, 0];
  tpStarting = true;
  let j;
  try {
    j = await postJSON("/api/robot/teleop/start");
  } finally {
    tpStarting = false;
  }
  $("tp-msg").textContent = j.message || "";
  if (!j.ok) return;
  /* 응답을 기다리는 사이에 버튼을 뗐다면 세션을 켜지 않는다.
     "짧게 클릭했다 뗌" 이면 mouseup 이 tpDrag=false 를 보고 그냥 돌아가고,
     그 뒤 여기서 세션이 켜져 — 버튼을 누르지 않아도 패드 위 mousemove 가
     로봇을 따라오게 만든다. 200ms 하트비트가 서버 데드맨(0.6초)을 계속
     리셋하므로 자동 정지도 안 걸린다. 서버에는 이미 켜졌으니 꺼줘야 한다. */
  if (!tpPressed) {
    $("tp-msg").textContent = "짧은 클릭 — 세션을 켜지 않았습니다";
    await postJSON("/api/robot/teleop/stop");
    return;
  }
  tpDrag = true; tpActive = true;
  $("teleop").classList.add("dragging");
  tpSend();
  clearInterval(tpBeat);
  tpBeat = setInterval(() => { if (tpDrag) tpSend(); }, 200);
}

async function tpEnd(sendStop = true) {
  if (!tpDrag) return;
  tpDrag = false;
  clearInterval(tpBeat); tpBeat = null;
  $("teleop").classList.remove("dragging");
  // 실패해도 그냥 둔다 — 서버 데드맨(0.6초)이 대신 세운다.
  if (sendStop) await postJSON("/api/robot/teleop/stop");
  tpDraw();
}

/* 그리퍼 표시 — 버튼의 턱 모양과 글자를 함께 바꾼다.
   급할 때는 글자를 안 읽으니 모양이 먼저 보여야 한다. */
function tpGripChip(state) {
  const btn = $("btn-grip");
  if (!btn) return;
  btn.className = "grip " + (state || "");
  btn.setAttribute("aria-pressed", state === "closed" ? "true" : "false");
  $("grip-label").textContent =
    "그리퍼 " + (state === "closed" ? "닫힘 — 누르면 열기"
              : state === "open" ? "열림 — 누르면 닫기"
              : "– 누르면 열기");
}

/* 그리퍼 값이 **어디서 온 것인지** 를 밝힌다.
 *
 *   measured  컨트롤러 DO 를 되읽은 값. 노드가 dsr_task.grasp() 로 집은
 *             것까지 잡힌다. 실습 중 화면이 얼어 있던 것이 이걸로 풀린다
 *   commanded 웹이 마지막으로 보낸 명령. 노드·펜던트가 만졌으면 낡아 있다
 *
 * 되읽는 중인데 상태 이름이 안 붙으면 **DO 극성이 아직 안 정해진 것**이다.
 * 그때는 원값을 그대로 보여준다 — 조작자가 그리퍼를 눈으로 보면서 이 숫자를
 * backend/.env 의 GRIPPER_DO_CLOSED 에 적으면 끝난다 (app/gripper_do.py). */
function tpGripSource(t) {
  const box = $("grip-src");
  if (!box) return;
  const src = t.gripper_source, raw = t.gripper_do;
  if (src !== "measured") {
    // 되읽기가 안 되는 환경. 화면 값이 명령 기준이라는 것을 밝힌다.
    box.textContent = "보낸 명령 기준 (실제 개폐는 읽지 못함)";
    box.classList.add("stale");
    return;
  }
  if (t.gripper) {                    // 되읽었고 이름도 붙었다 — 제일 좋은 상태
    box.textContent = `DO 되읽기 ${raw ? `[${raw.join(", ")}]` : ""}`;
    box.classList.remove("stale");
    return;
  }
  box.classList.add("stale");
  box.textContent = t.gripper_pair_ok
    // 읽히는데 어느 쪽이 닫힘인지 모른다. 사람이 한 번 정해주면 된다.
    ? `DO [${raw.join(", ")}] — 극성 미설정. 지금 모양을 보고 GRIPPER_DO_CLOSED 에 적으세요`
    // 두 포트가 같다 = 상보가 아니다. 배선·전원 쪽 문제일 수 있다.
    : `DO [${raw ? raw.join(", ") : "?"}] — 신호가 상보가 아닙니다`;
}

async function tpGrip() {
  // 버튼은 텔레옵을 켜지 않아도 눌린다 — 그리퍼는 모션이 아니라 I/O 라
  // 서버도 _motion_lock 을 잡지 않는다. 패드 우클릭만 세션 중으로 제한된다.
  if (tpGripBusy) return;
  tpGripBusy = true;                      // 실제 개폐에 ~1초 — 연타 방지
  setTimeout(() => { tpGripBusy = false; }, 1200);
  const j = await postJSON("/api/robot/gripper", { action: "toggle" });
  $("tp-msg").textContent = j.message || "";
  if (!j.offline) {
    tpGripChip(j.gripper);
    lastGripper = j.gripper || null;
    // set() 이 프레임마다 drawRobot 을 부른다. 여기서 또 그리면 첫 프레임이
    // 애니메이션 시작 전 값으로 한 번 깜빡인다.
    if (!gripAnim.set(lastGripper)) drawRobot(lastJoints);
  }
}

if (tpad) {
  tpad.addEventListener("mousedown", tpStart);
  tpad.addEventListener("mousemove", (e) => {
    if (!tpDrag) return;
    /* tpEvtMm 은 [x, y] 두 개만 준다. 통째로 대입하면 휠로 넣어둔 Z 가
       사라지고, 서버는 dz=0 을 받아 로봇을 세션 원점 높이로 되돌린다 —
       장애물을 넘으려 들어 올린 직후 마우스를 조금만 움직여도 도로 내려간다. */
    const [x, y] = tpEvtMm(e);
    tpTarget = [x, y, tpTarget[2] || 0];
    if (performance.now() - tpLastSend > 66) tpSend();   // ~15Hz
    else tpDraw();
  });
  /* 놓임은 tpEnd 와 별개로 먼저 기록한다 — 세션이 아직 안 열렸을 때의
     mouseup 은 tpEnd 가 (tpDrag=false 라) 그냥 흘려보내기 때문이다. */
  const tpRelease = () => { tpPressed = false; tpEnd(); };
  window.addEventListener("mouseup", (e) => { if (e.button === 0) tpRelease(); });
  tpad.addEventListener("mouseleave", tpRelease);        // 패드 밖 = 정지
  window.addEventListener("blur", tpRelease);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") tpRelease(); });
  tpad.addEventListener("contextmenu", (e) => { e.preventDefault(); tpGrip(); });

  /* 휠 = Z. 드래그 중이 아니어도 목표를 바꿀 수 있으면 위험하니 세션이
     돌 때만 받는다. passive:false — preventDefault 로 페이지 스크롤을 막는다. */
  tpad.addEventListener("wheel", (e) => {
    if (!tpArmed || !tpDrag) return;
    e.preventDefault();
    // 브라우저·OS 마다 deltaY 단위가 달라서(픽셀/줄/페이지) 크기를 믿지 않고
    // 방향만 쓴다. 한 눈금에 1mm — 미세 조정이 되는 크기다.
    const dir = e.deltaY > 0 ? -1 : 1;      // 휠 위로 = 들기(+Z)
    tpTarget[2] = tpClampZ((tpTarget[2] || 0) + dir);
    if (performance.now() - tpLastSend > 66) tpSend();
    else tpDraw();
  }, { passive: false });

  /* 화면 방향 — 조작자가 서 있는 쪽에 맞춘다. 브라우저가 기억한다. */
  const rotSel = $("tp-rot");
  if (rotSel) {
    rotSel.value = String(tpRot);
    rotSel.onchange = () => {
      tpRot = Number(rotSel.value) || 0;
      try { localStorage.setItem("tpRot", String(tpRot)); } catch (e) { /* 사파리 비공개 등 */ }
      tpDraw();
    };
  }

  /* 그리퍼 버튼 — 좌클릭으로도 여닫는다 (패드 우클릭은 그대로). */
  const gripBtn = $("btn-grip");
  if (gripBtn) gripBtn.onclick = () => tpGrip();
  $("btn-teleop").onclick = () => {
    if (!tpArmed) {
      if (!window.confirm(
          "마우스 텔레옵을 켭니다. 패드에서 좌클릭을 누른 동안 실제 로봇이\n" +
          "마우스를 따라 움직이고, 우클릭은 그리퍼를 여닫습니다.\n\n" +
          "동작 반경에 사람·물체가 없습니까? (실기 전에 virtual로 먼저 확인)"))
        return;
      tpArmed = true;
      $("btn-teleop").textContent = "끄기";
      $("teleop").classList.add("armed");
    } else {
      tpEnd();
      tpArmed = false;
      $("btn-teleop").textContent = "켜기";
      $("teleop").classList.remove("armed");
    }
    tpDraw();
  };
  tpDraw();
}

/* ── 현재 위치 복사 (티칭) ─────────────────────────────────────────
 *
 * posx 는 get_current_posx 폴링이라 rt_topic 이 꺼져 있어도 나오고,
 * posj 는 joint_states. DRL 코드에 그대로 붙일 수 있는 형식으로 보여준다.
 * 입력칸에 포커스가 있는 동안은 값을 갱신하지 않는다 — 갱신이 선택을
 * 풀어버리면 손으로 복사할 수가 없다. [복사]는 항상 최신값을 담는다.
 * tailnet http 접속은 비보안 컨텍스트라 navigator.clipboard 가 없다 —
 * execCommand 폴백을 쓴다.
 */
const posFmt = (fname, arr) =>
  `${fname}([${arr.map((v) => Number(v).toFixed(2)).join(", ")}])`;

function posShow(el, text, stale) {
  if (document.activeElement === el) return;   // 사용자가 고르는 중 — 건드리지 않는다
  el.value = text;
  el.classList.toggle("stale", !!stale);
}

async function copyText(text, btn) {
  let ok = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch (e) { /* 아래 폴백으로 */ }
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
  }
  btn.textContent = ok ? "복사됨 ✓" : "복사 실패";
  setTimeout(() => { btn.textContent = "복사"; }, 1200);
}

if ($("pos-x")) {
  $("copy-posx").onclick = () =>
    copyText(posLatest.x ? posFmt("posx", posLatest.x) : $("pos-x").value,
             $("copy-posx"));
  $("copy-posj").onclick = () =>
    copyText(posLatest.j ? posFmt("posj", posLatest.j) : $("pos-j").value,
             $("copy-posj"));
  for (const id of ["pos-x", "pos-j"])
    $(id).addEventListener("focus", (e) => e.target.select());
}

/* 로봇 상태 표시. 값은 WebSocket 이 밀어준다 (kind: "telemetry").
 * 예전에는 여기서 0.5초마다 따로 물어봤다 — 푸시 채널이 이미 있는데
 * 폴링 루프가 따로 도는 구조라, 한쪽만 끊기면 "연결됨인데 값이 안 바뀐다"
 * 가 됐다. 첫 화면만 REST 로 한 번 받는다. */
/* 텔레메트리 한 프레임. 화면마다 받을 조각이 다르다 —
   **로봇 상태**(읽기 전용)는 검사·조작 두 화면에 다 있고,
   **조작 상태**(텔레옵·데모·잠금)는 조작 화면에만 있다.

   예전에는 맨 앞에서 `opsHidden()` 으로 통째로 막았다. 그래서 운전 패널을
   갈라낸 뒤 검사 화면에서는 힘·높이·자세·그리퍼가 **전부 안 들어왔다** —
   곡선이 이상해도 로봇이 어디 있는지 같은 화면에서 못 봤다. */
function showTelemetry(t) {
  if (!t) return;
  // ── 모듈 상태와 전역 부수효과는 **부모가 무조건** 한다 ──
  // DOM 쓰기만 카드를 가진 자식이 한다. 갈라 두는 이유: 예전에 가드 하나가
  // 조용히 70줄을 껐고, 아무도 몰랐다. 상태 갱신이 표시 가드에 딸려 있으면
  // 그 실패가 반복된다.
  const rsStale = t.state_age_s == null || t.state_age_s > 4;
  const prevDanger = !!(lastRobotState && lastRobotState.danger);
  lastRobotState = t.robot_state && !rsStale ? t.robot_state : null;
  // 운전 패널의 브링업 카드가 이 값으로 "준비 완료" 를 덮어쓰고,
  // pollProc 은 헤더의 로봇 링크 칩도 같이 갱신한다 (두 화면에 다 있다).
  if (prevDanger !== !!(lastRobotState && lastRobotState.danger)) pollProc();

  if (t.joints) { lastJoints = t.joints; posLatest.j = t.joints; }
  const px = t.posx || t.pos;
  if (px) posLatest.x = px.slice(0, 6);

  // 그리퍼 — 여기가 `lastGripper` 를 채우는 두 곳 중 하나다 (다른 하나는
  // tpGrip). 자식 안에 두면, 나중에 그 가드가 한 번 더 좁아질 때 집게가
  // 다시 조용히 점선으로 굳는다. 실제로 그렇게 굳어 있었다.
  if (t.gripper !== lastGripper) {
    lastGripper = t.gripper || null;
    // set() 이 프레임마다 drawRobot 을 부른다. false 면 애니메이션이 없는
    // 경우(폴백·동작 줄이기)이므로 여기서 한 번 그린다.
    if (!gripAnim.set(lastGripper)) drawRobot(lastJoints);
  } else if (t.joints) {
    drawRobot(t.joints);
  }

  showRobotStatus(t);
  showManualState(t);
}

/** 읽기 전용 — 힘·높이·수신·자세·그리퍼·현재 위치. **두 화면 모두.**
 *
 *  두 화면의 **배치는 다르다.** 검사 화면은 `#robot-status` 카드 하나로 묶여
 *  있고, 조작 화면은 `#manual` 안에 개략도 칸·조작 칸으로 흩어져 있다.
 *  그래서 껍데기가 아니라 **조각이 있는지**로 가른다 — 배치가 또 바뀌어도
 *  이 함수는 그대로다. */
function showRobotStatus(t) {
  if (!has("tel-fz")) return;
  // 위험 상태 테두리는 그 조각을 품은 카드에 건다. 화면마다 다른 카드다.
  const card = $("robot-status") || $("manual");
  const stale = t.age_s == null || t.age_s > 2;
  $("rb-dot").className = "dot " + (stale ? "stopped" : "ready");
  $("tel-fz").textContent = t.force ? t.force[2].toFixed(2) + " N" : "–";
  $("tel-z").textContent = t.pos ? t.pos[2].toFixed(1) + " mm" : "–";
  $("tel-age").textContent =
    t.age_s == null ? "없음" : stale ? t.age_s.toFixed(0) + "s 전" : "실시간";
  // 비상정지·서보오프는 어떤 화면에서든 즉시 보여야 한다
  const chip = $("rb-state");
  if (lastRobotState) {
    chip.textContent = lastRobotState.label;
    chip.className = "phase chip" + (lastRobotState.danger ? " danger" : "");
    if (card) card.classList.toggle("alert", !!lastRobotState.danger);
  } else {
    chip.textContent = "상태 –";
    chip.className = "phase chip";
    if (card) card.classList.remove("alert");
  }
  // 관절 한계 경고 — 한계를 실제로 넘기면 컨트롤러 보호 정지가 걸린다.
  // 텔레옵은 이 상태에서 시작이 거부되고, 동작 중이면 자동 정지된다.
  $("limit-warn").textContent = t.joint_alert
    ? `⚠ 관절 한계 근접: ${t.joint_alert} — 조그(1mm)나 홈 이동으로 벗어나세요`
    : "";
  // 현재 위치 (티칭 복사용). posx 는 서비스 폴링, 없으면 rt_topic 폴백.
  if (posLatest.x)
    posShow($("pos-x"), posFmt("posx", posLatest.x),
            t.posx && t.posx_age_s != null && t.posx_age_s > 3);
  if (posLatest.j)
    posShow($("pos-j"), posFmt("posj", posLatest.j), false);
}

/** 조작 상태 — 데모 진행, 텔레옵, 그리퍼 버튼, 버튼 잠금. **조작 화면만.** */
function showManualState(t) {
  if (!has("manual")) return;
  // 데모 모션 진행 단계. 동작 중에는 다른 조작 버튼을 잠근다
  const demoOn = !!(t.demo && t.demo.running);
  if (t.demo && (demoOn || t.demo.step))
    $("rb-msg").textContent = "데모 모션: " + t.demo.step;
  // 텔레옵 — 서버가 자동 정지했으면(입력 끊김·검사 시작·위험 상태)
  // 이쪽 드래그도 끝낸다. 드래그 중 위치 갱신은 tpSend 응답이 한다.
  if (t.teleop) {
    tpActive = !!t.teleop.active;
    if (tpDrag && !tpActive) tpEnd(false);
    if (!tpDrag) {
      tpRobot = t.teleop.cmd || [0, 0];
      tpStep = t.teleop.step || "";
      if (tpArmed && tpStep) $("tp-msg").textContent = tpStep;
      if (tpArmed) tpDraw();
    }
  }
  tpGripChip(t.gripper);
  tpGripSource(t);
  // 긴급 정지는 어떤 상황에도 잠그지 않는다
  setManualDisabled(demoOn || motionBusy);
}

// 첫 화면 한 장. 이후는 WebSocket 이 민다.
fetch("/api/robot/telemetry").then((r) => r.json()).then(showTelemetry).catch(() => {});

/* 프론트가 손으로 베껴 쓰던 상수들을 서버에서 받는다. 예전에는 주석으로
   "서버 값과 같음" 이라 적어둔 것이 유일한 안전장치였다 — 갈라져도 몰랐다. */
fetch("/api/config").then((r) => r.json()).then((c) => {
  // 스트림이 이미 알려줬으면 덮지 않는다 — 그쪽이 실제로 도는 노드의 값이다.
  if (c.contact_n && !thresholdKnown) threshold = c.contact_n;
  if (c.teleop) {
    if (c.teleop.range_mm) TP_RANGE = c.teleop.range_mm;
    if (c.teleop.range_z_mm) TP_RANGE_Z = c.teleop.range_z_mm;
    if (tpad) tpDraw();
  }
  if (c.jog_step_max) {
    const el = $("jog-step");
    if (el) el.max = c.jog_step_max;
  }
  // 검사 노드 어휘. 서버가 두 노드의 합집합을 내려준다 (node_contract).
  if (Array.isArray(c.curve_start_states) && c.curve_start_states.length)
    CURVE_START = c.curve_start_states;
  if (Array.isArray(c.descent_start_states) && c.descent_start_states.length)
    DESCENT_START = c.descent_start_states;
  if (c.verdict_severity) VERDICT_SEV = c.verdict_severity;
  if (Array.isArray(c.busy_states) && c.busy_states.length)
    BUSY_STATES = c.busy_states;
}).catch(() => {});

/* ── 테마가 바뀌면 캔버스를 다시 그린다 ──────────────────────────────
   css() 는 **그리는 순간** getComputedStyle 로 색을 읽는다 (이 파일 :22).
   CSS 로 칠한 곳은 팔레트가 바뀌면 알아서 따라오지만, 캔버스에 이미 찍힌
   픽셀은 예전 색 그대로 남는다 — 곡선만 옛 테마 색으로 떠 있게 된다.

   곡선은 다음 WS 메시지에 어차피 다시 그려지지만, 검사가 멈춰 있으면
   메시지가 안 온다. 자세 개략도와 텔레옵 패드는 아예 이벤트가 있어야
   다시 그린다. 그래서 셋 다 여기서 부른다. */
document.addEventListener("theme-change", () => {
  draw();
  drawRobot(lastJoints);        // null 이어도 된다 (초기화가 그렇게 부른다)
  tpDraw();                     // 패드가 없는 화면이면 스스로 빠져나간다
});
