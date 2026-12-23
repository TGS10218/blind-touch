/* 히스토리 — 지나간 동작을 개략도로 되짚는다.
 *
 * 검사 화면(app.js)의 목록은 최근 50건이 흘러갈 뿐이라 "그때 로봇이 어디서
 * 어디로 갔나" 를 되돌아볼 수 없었다. 여기는 /api/robot/events 로 DB 를
 * 직접 읽고, 기록된 TCP 위치를 그림으로 펼친다.
 *
 * 두 개략도가 있다
 *     이동 개략도  TCP 가 지나간 자리. 목록 전체를 겹쳐 두고 고른 하나를
 *                  진하게 — "어떤 히스토리로 움직였나".
 *     자세 개략도  고른 동작 하나의 시작·끝 팔 모양 — "그때 어떤 자세였나".
 *                  검사 화면(app.js drawRobot)이 실시간으로 그리는 그림을,
 *                  기록으로 되짚는 자리다.
 *
 * 외부 라이브러리를 쓰지 않는다 (app.js 와 같은 이유 — 실습실이 오프라인일
 * 수 있고 node_modules 를 레포에 넣지 않는다).
 */
"use strict";

const $ = (id) => document.getElementById(id);
const css = (n) => getComputedStyle(document.body).getPropertyValue(n).trim();

/** <span class="cls">text</span>. text 는 항상 textContent 로 들어간다.
 *  label 은 DB 에 저장된 값이라 innerHTML 로 조립하면 태그가 실행된다. */
function span(cls, text) {
  const e = document.createElement("span");
  if (cls) e.className = cls;
  e.textContent = text;
  return e;
}

const SOURCE = {
  web:      { text: "웹",   cls: "ok" },
  node:     { text: "노드", cls: "margin" },
  external: { text: "외부", cls: "ng" },
};
const srcOf = (s) => SOURCE[s] || { text: s || "?", cls: "ng" };

const RELOAD_MS = 10000;   // 자동 새로고침. 고른 행은 id 로 지켜준다

let events = [];
let selId = null;
// 목록이 비었을 때 원인을 가르는 값. total 은 거르기 무시 전체 건수,
// poseSource 는 지금 위치가 어느 채널로 들어오는지 (null 이면 못 받는 중).
let diag = { total: 0, poseSource: undefined, persisted: true,
             jointsLive: undefined };
const filt = { source: "", since: 0, limit: 100 };

/* ── 불러오기 ──────────────────────────────────────────────────── */

function query() {
  const p = new URLSearchParams({ limit: String(filt.limit) });
  if (filt.source) p.set("source", filt.source);
  // since 는 epoch 초다. 0 이면 붙이지 않는다 — 붙이면 전체를 고른 것이
  // 아니라 "1970년 이후" 를 고른 것이 되어, 서버가 쓸데없이 조건을 탄다.
  if (filt.since) p.set("since", String(Math.floor(Date.now() / 1000 - filt.since)));
  return p.toString();
}

async function load() {
  let r;
  try {
    r = await (await fetch(`/api/robot/events?${query()}`)).json();
  } catch (e) {
    $("hist-msg").textContent = "서버에 연결할 수 없습니다.";
    return;
  }
  events = r.events || [];
  $("hist-live").textContent = r.moving ? "움직이는 중"
    : events.length ? "정지" : (r.note ? "실기에서만" : "대기");
  $("hist-live").classList.toggle("busy", !!r.moving);

  diag = { total: r.total ?? events.length, poseSource: r.pose_source,
           persisted: !!r.persisted, jointsLive: r.joints_live };

  const persist = $("hist-persist");
  // persisted=false 는 "DB 없이 메모리 링만 보고 있다" 는 뜻이다. 백엔드를
  // 재시작하면 사라진다는 것을 보는 사람이 알아야 한다.
  persist.textContent = r.persisted ? "DB 기록" : "메모리 (재시작 시 사라짐)";
  persist.classList.toggle("stale", !r.persisted);

  // 고른 행이 이번 목록에 없으면(거르기가 바뀌었다) 맨 위로 옮긴다.
  if (!events.some((e) => e.id === selId)) selId = events.length ? events[0].id : null;

  $("hist-msg").textContent = "";
  render();
}

/* ── 목록·요약·상세 ────────────────────────────────────────────── */

function render() {
  renderStats();
  renderList();
  renderDetail();
  draw();
}

function renderStats() {
  const box = $("hist-stats");
  if (!events.length) {
    box.replaceChildren(...emptyReason());
    return;
  }
  const by = { web: 0, node: 0, external: 0 };
  let travel = 0, secs = 0;
  for (const e of events) {
    by[e.source] = (by[e.source] || 0) + 1;
    travel += e.path_mm || 0;
    secs += e.duration_s || 0;
  }
  const first = events[events.length - 1].ts, last = events[0].ts;
  const stat = (k, v) => {
    const d = document.createElement("div");
    d.className = "hist-stat";
    d.append(span("k", k), span("v", v));
    return d;
  };
  box.replaceChildren(
    stat("동작", `${events.length} 건`),
    stat("웹 · 노드 · 외부", `${by.web || 0} · ${by.node || 0} · ${by.external || 0}`),
    // 지나온 거리의 합이다. 순변위로 더하면 왕복이 서로 지워진다.
    stat("지나온 거리", `${(travel / 1000).toFixed(2)} m`),
    stat("움직인 시간", `${secs.toFixed(0)} s`),
    stat("구간", `${clock(first)} – ${clock(last)}`),
  );
}

/** 빈 목록의 이유. "안 움직였다" 와 "못 보고 있다" 는 전혀 다른 문제다. */
function emptyReason() {
  const line = (t) => span("hist-empty", t);
  if (diag.total > 0) {
    // 쌓여는 있는데 이 조건에서만 없다 — 거르기 문제다.
    return [line(`거른 조건에 맞는 동작이 없습니다. 전체로는 ${diag.total}건이 있습니다 — 위 거르기를 "전체" 로 되돌려 보세요.`)];
  }
  const out = [line("기록이 한 건도 없습니다.")];
  // pose_source 가 아예 없으면 합성 모드다. 로봇이 없으니 당연히 안 쌓인다.
  if (diag.poseSource === undefined) {
    out.push(line("지금은 합성 모드(USE_ROS=0)로 보입니다. 실기에 붙어야 쌓입니다."));
  } else if (diag.poseSource === null) {
    // 여기가 실제로 물렸던 자리다 — 위치가 안 들어오면 움직임은 영원히 0건.
    out.push(line("⚠ 로봇 위치를 받지 못하고 있습니다. 이 상태로는 로봇을 움직여도 한 건도 안 잡힙니다 — 브링업이 떠 있는지, ROS_DOMAIN_ID 가 백엔드와 같은지 확인하세요."));
  } else {
    out.push(line(`위치는 받고 있습니다 (${diag.poseSource}). 로봇을 움직이면 3mm 넘는 동작부터 쌓입니다.`));
  }
  if (!diag.persisted) {
    out.push(line("DB 가 꺼져 있어(DB_PATH 빈 값) 백엔드를 재시작하면 사라집니다."));
  }
  return out;
}

//: 관절 각도 한 개를 정수 문자열로. toFixed(0) 을 쓰면 -0.06 이 "-0" 이 되어
//: 표에 없는 값처럼 보인다 (String(Math.round(...)) 은 "0").
const degText = (v) => String(Math.round(v));

const clock = (ts) =>
  new Date(ts * 1000).toLocaleTimeString("ko-KR", { hour12: false });
const stamp = (ts) =>
  new Date(ts * 1000).toLocaleString("ko-KR", { hour12: false });

function renderList() {
  const ol = $("hist-list");
  $("hist-count").textContent = `${events.length} 건`;
  ol.replaceChildren(...events.map((e) => {
    const li = document.createElement("li");
    const s = srcOf(e.source);

    const left = span("", e.label || "(이름 없음)");
    left.append(" ", span("t", clock(e.ts)));
    // 지나온 거리를 보여준다. 순변위(dist_mm)로 쓰면 내려갔다 올라온 왕복이
    // 0mm 로 보인다 (app.js motionRow 와 같은 이유).
    const travelled = e.path_mm != null ? e.path_mm : e.dist_mm;
    const detail = [
      travelled >= 0.05 ? `${travelled.toFixed(1)}mm` : "",
      e.rot_deg >= 0.05 ? `${e.rot_deg.toFixed(0)}°` : "",
      `${(e.duration_s || 0).toFixed(1)}s`,
    ].filter(Boolean).join(" · ");
    left.append(" ", span("t", detail));

    const right = span("v", s.text);
    right.classList.add(s.cls);
    li.append(left, right);
    if (e.id === selId) li.classList.add("sel");
    li.onclick = () => { selId = e.id; render(); playPose(); };
    return li;
  }));
  const sel = ol.querySelector("li.sel");
  if (sel) sel.scrollIntoView({ block: "nearest" });
}

const selected = () => events.find((e) => e.id === selId) || null;

function renderDetail() {
  const dl = $("hist-detail");
  const e = selected();
  if (!e) { dl.replaceChildren(); return; }
  const row = (k, v) => {
    const d = document.createElement("div");
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = k; dd.textContent = v;
    d.append(dt, dd);
    return d;
  };
  const pose = (p) => p
    ? p.slice(0, 3).map((v) => v.toFixed(1)).join(", ")
    : "기록 없음";
  dl.replaceChildren(
    row("시각", stamp(e.ts)),
    row("출처", srcOf(e.source).text),
    row("지나온 거리", `${(e.path_mm ?? 0).toFixed(1)} mm`),
    // 순변위와 지나온 거리를 같이 둔다. 둘이 크게 다르면 왕복한 동작이다.
    row("순변위", `${(e.dist_mm ?? 0).toFixed(1)} mm`),
    row("자세 변화", `${(e.rot_deg ?? 0).toFixed(1)} °`),
    row("최고 속도", `${(e.peak_mm_s ?? 0).toFixed(1)} mm/s`),
    row("걸린 시간", `${(e.duration_s ?? 0).toFixed(1)} s`),
    row("시작 TCP", pose(e.from)),
    row("끝 TCP", pose(e.to)),
    // 관절값은 자세 개략도가 근사인지 기록 그대로인지를 가르는 값이다.
    row("끝 관절", e.to_joints
      ? e.to_joints.map(degText).join(" ") : "기록 없음"),
  );
}

/* ── 이동 개략도 ───────────────────────────────────────────────────
 *
 * 검사 화면의 자세 개략도와 같은 두 시점으로 둔다.
 *   측면  — 가로는 베이스에서의 수평거리 √(x²+y²), 세로는 Z
 *   위에서 — 가로 X, 세로 Y
 * 수평거리를 쓰는 이유: 측면을 XZ 로만 그리면 Y 로 크게 돈 동작이 제자리에
 * 선 것처럼 보인다. 어느 방향으로 돌았는지는 오른쪽 위에서 본 그림이 맡는다.
 */
const SIDE = (p) => [Math.hypot(p[0], p[1]), p[2]];
const TOP = (p) => [p[0], p[1]];

const cv = $("trace-view");
const ctx = cv ? cv.getContext("2d") : null;

//: 축 범위의 최소 폭 [mm]. 조그 몇 mm 짜리 동작 하나만 있으면 범위가 0 이
//: 되어 확대율이 폭발한다. 최소 폭을 두면 "거의 안 움직였다" 로 보인다.
const MIN_SPAN = 40;

function bounds(pts) {
  let lo0 = Infinity, hi0 = -Infinity, lo1 = Infinity, hi1 = -Infinity;
  for (const [a, b] of pts) {
    if (a < lo0) lo0 = a; if (a > hi0) hi0 = a;
    if (b < lo1) lo1 = b; if (b > hi1) hi1 = b;
  }
  if (!isFinite(lo0)) return null;
  const fix = (lo, hi) => {
    const mid = (lo + hi) / 2, span = Math.max(hi - lo, MIN_SPAN) * 1.18;
    return [mid - span / 2, mid + span / 2];
  };
  return { x: fix(lo0, hi0), y: fix(lo1, hi1) };
}

function arrow(x0, y0, x1, y1) {
  ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
  const a = Math.atan2(y1 - y0, x1 - x0), h = 7;
  if (!isFinite(a)) return;
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x1 - h * Math.cos(a - 0.42), y1 - h * Math.sin(a - 0.42));
  ctx.lineTo(x1 - h * Math.cos(a + 0.42), y1 - h * Math.sin(a + 0.42));
  ctx.closePath();
  ctx.fill();
}

/** 한 패널. rect=[x,y,w,h], proj 은 TCP 포즈 → [가로, 세로] 데이터 좌표. */
function panel(rect, proj, title, xlab, ylab, drawn, sel) {
  const [rx, ry, rw, rh] = rect;
  const pad = 26;
  ctx.strokeStyle = css("--line");
  ctx.lineWidth = 1;
  ctx.strokeRect(rx + 0.5, ry + 0.5, rw - 1, rh - 1);

  ctx.fillStyle = css("--muted");
  ctx.font = "10.5px ui-monospace, monospace";
  ctx.textAlign = "center";
  ctx.fillText(title, rx + rw / 2, ry + 14);

  const all = [];
  for (const e of drawn) { all.push(proj(e.from), proj(e.to)); }
  const bb = bounds(all);
  if (!bb) {
    ctx.fillText("그릴 기록이 없습니다", rx + rw / 2, ry + rh / 2);
    return null;
  }
  const X = (v) => rx + pad + (v - bb.x[0]) / (bb.x[1] - bb.x[0]) * (rw - 2 * pad);
  // 화면 세로는 아래로 커진다. 위가 큰 값이 되도록 뒤집는다.
  const Y = (v) => ry + rh - pad - (v - bb.y[0]) / (bb.y[1] - bb.y[0]) * (rh - 2 * pad - 12);

  // 원점(로봇 베이스)이 범위 안에 있을 때만 표시한다. 밖이면 억지로 넣지
  // 않는다 — 넣으면 실제 움직임이 한 점으로 뭉친다.
  if (bb.x[0] <= 0 && 0 <= bb.x[1] && bb.y[0] <= 0 && 0 <= bb.y[1]) {
    ctx.strokeStyle = css("--grid");
    ctx.beginPath(); ctx.moveTo(X(0), ry + pad); ctx.lineTo(X(0), ry + rh - pad); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(rx + pad, Y(0)); ctx.lineTo(rx + rw - pad, Y(0)); ctx.stroke();
  }

  // 지나간 동작 전부를 옅게. 이게 "어떤 히스토리로 움직였나" 의 본체다.
  ctx.strokeStyle = css("--grid");
  ctx.lineWidth = 1.5;
  ctx.lineCap = "round";
  for (const e of drawn) {
    if (e.id === (sel && sel.id)) continue;
    const a = proj(e.from), b = proj(e.to);
    ctx.beginPath(); ctx.moveTo(X(a[0]), Y(a[1])); ctx.lineTo(X(b[0]), Y(b[1]));
    ctx.stroke();
  }

  // 고른 동작 하나만 진하게 + 화살표로 방향.
  if (sel) {
    const a = proj(sel.from), b = proj(sel.to);
    ctx.strokeStyle = ctx.fillStyle = css("--accent");
    ctx.lineWidth = 2.5;
    arrow(X(a[0]), Y(a[1]), X(b[0]), Y(b[1]));
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(X(a[0]), Y(a[1]), 3.5, 0, 7); ctx.stroke();
  }

  ctx.lineWidth = 1;
  ctx.fillStyle = css("--muted");
  ctx.font = "10px ui-monospace, monospace";
  ctx.textAlign = "left";
  ctx.fillText(`${xlab} ${bb.x[0].toFixed(0)}‥${bb.x[1].toFixed(0)}`, rx + 8, ry + rh - 8);
  ctx.textAlign = "right";
  ctx.fillText(`${ylab} ${bb.y[0].toFixed(0)}‥${bb.y[1].toFixed(0)}`, rx + rw - 8, ry + rh - 8);
  return bb;
}

function draw() {
  // 재생 중이면 그 프레임이 계속 그리게 둔다. 여기서 또 그리면 10초마다
  // 도는 자동 새로고침이 재생을 끝 자세로 되돌려버린다.
  if (!playRAF) drawPose();
  if (!ctx) return;
  ctx.clearRect(0, 0, cv.width, cv.height);

  // from/to 가 없는 기록은 그릴 수 없다 (예전 행이거나 저장이 실패한 경우).
  const drawn = events.filter(
    (e) => Array.isArray(e.from) && Array.isArray(e.to)
        && e.from.length >= 3 && e.to.length >= 3);
  const sel = selected();
  const selDrawable = sel && drawn.some((e) => e.id === sel.id) ? sel : null;

  if (!drawn.length) {
    ctx.strokeStyle = css("--line");
    ctx.strokeRect(0.5, 0.5, cv.width - 1, cv.height - 1);
    ctx.fillStyle = css("--muted");
    ctx.font = "12px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText("그릴 기록이 없습니다 — 로봇이 움직이면 쌓입니다",
                 cv.width / 2, cv.height / 2);
    $("trace-scale").textContent = "–";
    return;
  }

  const W = cv.width, H = cv.height, gap = 12;
  const w = (W - gap) / 2;
  const bs = panel([0, 0, w, H], SIDE, "측면 (수평거리 · Z)", "r", "Z", drawn, selDrawable);
  panel([w + gap, 0, w, H], TOP, "위에서 (X · Y)", "X", "Y", drawn, selDrawable);

  $("trace-scale").textContent = bs
    ? `Z 범위 ${(bs.y[1] - bs.y[0]).toFixed(0)} mm · ${drawn.length} 건`
    : "–";
}

/* ── 자세 개략도 ───────────────────────────────────────────────────
 *
 * 검사 화면(app.js drawRobot)은 **지금** 들어오는 joint_states 로 팔을
 * 그린다. 히스토리는 지나간 동작을 되짚는 자리라 "그때 그 자세" 가 필요해서,
 * 움직임 이벤트에 시작·끝 관절값을 같이 남긴다 (backend motion_log.pick_joints).
 *
 * 관절값이 없는 기록도 있다 — 관절을 남기기 전에 쌓인 행이거나, 그때
 * joint_states 가 안 들어오고 있었거나. 그때는 **기록된 TCP 포즈에서
 * 역산**하고 칩에 "역산" 이라고 밝힌다. 없는 값을 지어내는 것과 있는 값에서
 * 되짚는 것은 다르지만, 되짚기에도 가정이 하나 들어간다 — 같은 TCP 자리를
 * 팔꿈치가 위로 선 자세로도 접힌 자세로도 잡을 수 있어서, 위로 선 쪽을
 * 고른다. 실기에서 쓰는 자세가 그쪽이다.
 */

//: 개략도의 링크 길이 [mm]. M0609 의 도달거리 900mm 를 어깨·팔뚝·손목으로
//: 나눈 근사값이다 (URDF 가 이 레포에 없다 — 들어오면 그 값으로 바꾼다).
//: **그림 비율일 뿐이다.** 좌표·판정 계산에는 쓰지 않는다.
const ARM = { base: 135, upper: 411, fore: 368, tool: 121 };
const REACH = ARM.upper + ARM.fore + ARM.tool;

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const D2R = Math.PI / 180;

/** 관절값 J1~J6 [deg] → 측면 개략도의 점들 (r, z) [mm].
 *
 *  app.js drawRobot 과 같은 체인이다 — J3·J5 는 이전 링크 기준 상대각이라
 *  수직 기준 누적각으로 바꿔서 쓴다. J4·J6 은 팔 모양을 바꾸지 않는다.
 */
function armFromJoints(j) {
  const a1 = j[1] * D2R, a2 = (j[1] + j[2]) * D2R, a3 = (j[1] + j[2] + j[4]) * D2R;
  const sh = [0, ARM.base];
  const el = [sh[0] + Math.sin(a1) * ARM.upper, sh[1] + Math.cos(a1) * ARM.upper];
  const wr = [el[0] + Math.sin(a2) * ARM.fore, el[1] + Math.cos(a2) * ARM.fore];
  const tp = [wr[0] + Math.sin(a3) * ARM.tool, wr[1] + Math.cos(a3) * ARM.tool];
  return { chain: [[0, 0], sh, el, wr, tp], j1: j[0], exact: true, joints: j.slice() };
}

/** 기록된 TCP 포즈 [x,y,z,rx,ry,rz] → 같은 체인의 **근사** 자세.
 *
 *  관절값이 없는 기록에만 쓴다. 손목까지는 기록에서 그대로 나오고(공구
 *  방향을 알기 때문에), 팔꿈치만 2링크 역기구학으로 푼다.
 */
function armFromPose(p) {
  const [x, y, z] = p;
  const r = Math.hypot(x, y);
  // 공구 접근 방향. 두산의 rx·ry·rz 는 ZYZ 오일러라, Rz(rx)Ry(ry)Rz(rz) 를
  // 공구 z축에 먹이면 [cos(rx)sin(ry), sin(rx)sin(ry), cos(ry)] 만 남는다
  // (마지막 rz 는 그 축을 중심으로 도는 것이라 방향을 바꾸지 않는다).
  // 각도가 없는 기록이면 아래를 향한 것으로 본다 — 이 셀의 공구 자세다.
  const rx = (p.length >= 6 ? p[3] : 0) * D2R;
  const ry = (p.length >= 6 ? p[4] : 180) * D2R;
  const u = [Math.cos(rx) * Math.sin(ry), Math.sin(rx) * Math.sin(ry), Math.cos(ry)];
  // (r, z) 평면 성분. r 방향 단위벡터는 (x, y)/r 이다.
  const ur = r > 1e-6 ? (u[0] * x + u[1] * y) / r : 0;
  const tp = [r, z];
  const wr = [r - ARM.tool * ur, z - ARM.tool * u[2]];

  const sh = [0, ARM.base];
  const dr = wr[0] - sh[0], dz = wr[1] - sh[1];
  // 두 링크로 닿을 수 있는 거리로 자른다. 안 자르면 acos 가 NaN 이 되어
  // 팔이 통째로 사라진다 (기록이 팔 길이 가정과 안 맞을 수 있다).
  const d = clamp(Math.hypot(dr, dz),
                  Math.abs(ARM.upper - ARM.fore) + 1, ARM.upper + ARM.fore - 1);
  const phi = Math.atan2(dr, dz);          // 어깨→손목 방향 (수직 기준)
  const A = Math.acos(clamp(
    (d * d + ARM.upper * ARM.upper - ARM.fore * ARM.fore) / (2 * d * ARM.upper),
    -1, 1));
  const a1 = phi - A;                      // 팔꿈치를 위로 세운 쪽
  const el = [sh[0] + Math.sin(a1) * ARM.upper, sh[1] + Math.cos(a1) * ARM.upper];
  return { chain: [[0, 0], sh, el, wr, tp], j1: Math.atan2(y, x) / D2R, exact: false };
}

/** 관절이 있으면 그대로, 없으면 TCP 에서 역산. 둘 다 없으면 null. */
function armOf(joints, pose) {
  if (Array.isArray(joints) && joints.length >= 6 && joints.every(Number.isFinite))
    return armFromJoints(joints);
  if (Array.isArray(pose) && pose.length >= 3 && pose.slice(0, 3).every(Number.isFinite))
    return armFromPose(pose);
  return null;
}

const pcv = $("pose-view");
const pctx = pcv ? pcv.getContext("2d") : null;

/** @param g  { state, half } — 이 시점의 그리퍼. 없으면 "모름"(점선). */
function armChainDraw(X, Y, arm, accent, g) {
  pctx.lineWidth = accent ? 4.5 : 2;
  pctx.lineCap = pctx.lineJoin = "round";
  // 시작 자세를 --grid 로 그리면 배경선과 구분되지 않는다 (밝기가 --line 급).
  // 읽히되 끝 자세를 가리지 않는 --muted 로 둔다.
  pctx.strokeStyle = accent ? css("--accent") : css("--muted");
  const c = arm.chain;
  pctx.beginPath();
  pctx.moveTo(X(c[0][0]), Y(c[0][1]));
  for (const q of c.slice(1, 4)) pctx.lineTo(X(q[0]), Y(q[1]));
  pctx.stroke();
  // 공구는 다른 색. 어디가 주사기에 닿는 끝인지 한눈에 보여야 한다.
  pctx.strokeStyle = accent ? css("--ng") : css("--muted");
  pctx.beginPath();
  pctx.moveTo(X(c[3][0]), Y(c[3][1]));
  pctx.lineTo(X(c[4][0]), Y(c[4][1]));
  pctx.stroke();
  // 그리퍼. 웹이 낸 동작이면 그때 보낸 개폐 명령이 기록에 남아 있고
  // (motions.from_grip · to_grip), 재생 중에는 그 사이를 지나가게 그린다.
  // 없으면 "모름" — 점선 + 반쯤 벌린 모양이다.
  Pose.drawGripper(pctx, [X(c[3][0]), Y(c[3][1])], [X(c[4][0]), Y(c[4][1])], {
    state: (g && g.state) || null,
    half: g && g.half,
    size: accent ? 13 : 10,
    color: accent ? css("--ng") : css("--muted"),
    dim: !accent,
  });
  if (!accent) return;
  pctx.fillStyle = css("--accent");
  for (const q of c.slice(1, 4)) {
    pctx.beginPath(); pctx.arc(X(q[0]), Y(q[1]), 3.2, 0, 7); pctx.fill();
  }
}

/* ── 이어서 보기 (재생) ────────────────────────────────────────────
 *
 * **실제 궤적이 아니다.** 기록에 남는 것은 시작·끝 두 시점뿐이라, 그 사이를
 * 곧게 이어 그린다. 로봇이 실제로 어떤 경로로 갔는지(회피 경로, 블렌딩)는
 * 여기 없다. 그래서 버튼 문구도 "재현" 이 아니라 "이어서 보기" 다.
 *
 * 그래도 겹쳐 그리기만 할 때보다 낫다 — 왕복처럼 시작·끝이 겹치는 동작은
 * 정지 화면으로는 아무것도 안 움직인 것처럼 보인다.
 */
const PLAY_MS = 1100;
let playFrom = null, playTo = null, playT0 = 0, playRAF = 0;

/** 두 자세 사이의 중간 자세. 관절이 양쪽 다 있으면 관절을 섞고(그게 실제
 *  로봇이 움직이는 방식이다), 아니면 그림의 꼭짓점을 섞는다. */
function armBetween(a, b, t) {
  if (a.joints && b.joints) {
    const j = Pose.lerpArray(a.joints, b.joints, t);
    if (j) return armFromJoints(j);
  }
  const chain = a.chain.map((p, i) => [
    p[0] + (b.chain[i][0] - p[0]) * t,
    p[1] + (b.chain[i][1] - p[1]) * t,
  ]);
  return { chain, j1: a.j1 + (b.j1 - a.j1) * t, exact: a.exact && b.exact };
}

function stopPlay() {
  if (playRAF) cancelAnimationFrame(playRAF);
  playRAF = 0;
}

/** 재생 시작. 그릴 게 없거나 OS 가 움직임을 줄이라고 하면 그냥 끝 자세로. */
function playPose() {
  stopPlay();
  if (!playFrom || !playTo || Pose.reducedMotion()) { drawPose(); return; }
  playT0 = performance.now();
  const step = () => {
    const t = (performance.now() - playT0) / PLAY_MS;
    drawPose(t >= 1 ? null : Pose.ease(t));
    playRAF = t >= 1 ? 0 : requestAnimationFrame(step);
  };
  playRAF = requestAnimationFrame(step);
}

/** 측면 패널. 시작·끝을 **같은 배율**로 겹쳐 그린다 — 따로 맞추면 팔이
 *  움직인 것인지 그림이 커진 것인지 구분할 수 없다. */
function poseSide(rect, arms, bounds) {
  const [rx, ry, rw, rh] = rect, pad = 22;
  pctx.strokeStyle = css("--line");
  pctx.lineWidth = 1;
  pctx.strokeRect(rx + 0.5, ry + 0.5, rw - 1, rh - 1);

  let lo0 = 0, hi0 = 0, lo1 = 0, hi1 = ARM.base;
  for (const a of (bounds || arms)) for (const [q0, q1] of a.arm.chain) {
    lo0 = Math.min(lo0, q0); hi0 = Math.max(hi0, q0);
    lo1 = Math.min(lo1, q1); hi1 = Math.max(hi1, q1);
  }
  // 가로세로 배율이 다르면 팔이 눌린 그림이 된다. 하나로 쓴다.
  const sc = Math.min((rw - 2 * pad) / Math.max(hi0 - lo0, 300),
                      (rh - 2 * pad - 10) / Math.max(hi1 - lo1, 300));
  const cx = rx + rw / 2 - (lo0 + hi0) / 2 * sc;
  const cy = ry + rh - pad - 4 + lo1 * sc;
  const X = (v) => cx + v * sc;
  const Y = (v) => cy - v * sc;

  // 바닥선 — 팔이 어디에 서 있는지가 보여야 자세가 읽힌다.
  pctx.strokeStyle = css("--grid");
  pctx.beginPath();
  pctx.moveTo(X(lo0) - 6, Y(0)); pctx.lineTo(X(hi0) + 6, Y(0));
  pctx.stroke();

  for (const a of arms) armChainDraw(X, Y, a.arm, a.accent, a.grip);
}

/** 위에서 본 J1 방향. 시작·끝을 같이 그려 "얼마나 돌았나" 를 보여준다. */
function poseTop(rect, arms, endArm) {
  const [rx, ry, rw, rh] = rect;
  pctx.strokeStyle = css("--line");
  pctx.lineWidth = 1;
  pctx.strokeRect(rx + 0.5, ry + 0.5, rw - 1, rh - 1);

  const cx = rx + rw / 2, cy = ry + rh / 2 + 2;
  const R = Math.min(rw, rh) / 2 - 30;
  pctx.strokeStyle = css("--grid");
  pctx.beginPath(); pctx.arc(cx, cy, R, 0, 7); pctx.stroke();
  // 십자선이 없으면 원 안의 선이 어디를 가리키는지 읽히지 않는다.
  pctx.beginPath();
  pctx.moveTo(cx - R, cy); pctx.lineTo(cx + R, cy);
  pctx.moveTo(cx, cy - R); pctx.lineTo(cx, cy + R);
  pctx.stroke();
  poseLabel("+X", cx, cy - R - 5);

  for (const { arm, accent } of arms) {
    // 팔이 뻗은 만큼만 길게 그린다. 도달거리(900mm) 기준 비율이다.
    const reach = clamp(arm.chain[4][0] / REACH, 0.12, 1);
    // 화면 위쪽이 J1 = 0 이다 (app.js drawRobot 과 같은 기준).
    const a = (arm.j1 - 90) * D2R;
    pctx.strokeStyle = accent ? css("--accent") : css("--muted");
    pctx.lineWidth = accent ? 4 : 2.5;
    pctx.beginPath();
    pctx.moveTo(cx, cy);
    pctx.lineTo(cx + Math.cos(a) * R * reach, cy + Math.sin(a) * R * reach);
    pctx.stroke();
  }
  pctx.lineWidth = 1;
  // 몇 도에서 몇 도로 돌았는지. 원 안의 선만으로는 작은 회전이 안 읽힌다.
  // 라벨은 **시작 → 끝** 을 쓴다. 재생 중 진한 팔은 중간 자세라, 그 값을
  // 그대로 쓰면 숫자가 굴러가서 "어디서 어디로" 가 안 읽힌다.
  const deg = (v) => `${Math.round(v)}°`;
  const last = endArm || (arms.length > 1 ? arms[1].arm : arms[0].arm);
  poseLabel(arms.length > 1 ? `J1 ${deg(arms[0].arm.j1)} → ${deg(last.j1)}`
                            : `J1 ${deg(arms[0].arm.j1)}`, cx, ry + rh - 8);
}

function poseLabel(text, x, y, align) {
  pctx.fillStyle = css("--muted");
  pctx.font = "10.5px ui-monospace, monospace";
  pctx.textAlign = align || "center";
  pctx.fillText(text, x, y);
}

/** 자세가 근사로만 나오는 이유. 지나간 기록은 어쩔 수 없지만, **앞으로
 *  쌓일 기록**까지 그런 것이면 지금 고칠 수 있는 문제다 (브링업이 안 떠
 *  있거나 ROS_DOMAIN_ID 가 갈렸거나). 화면이 그걸 말해야 한다. */
function poseNote(arms) {
  const box = $("pose-msg");
  if (!box) return;
  if (arms.every((a) => a.arm.exact)) { box.textContent = ""; return; }
  // 세 경우를 가른다 (emptyReason 과 같은 기준):
  //   undefined 합성 모드 — 로봇이 없으니 관절도 없다
  //   false     실기인데 joint_states 를 못 받고 있다 → 지금 고칠 수 있다
  //   true      받고는 있다 → 이 행이 관절을 남기기 전에 쌓인 것이다
  box.textContent = diag.jointsLive === undefined
    ? "지금은 합성 모드(USE_ROS=0)로 보입니다 — 관절값이 없어 TCP 로 역산해 그립니다. 실기에 붙으면 기록된 관절값으로 그려집니다."
    : diag.jointsLive === false
    ? "⚠ 지금 관절값(joint_states)을 받지 못하고 있습니다 — 앞으로 쌓일 기록도 역산으로만 그려집니다. 브링업이 떠 있는지, ROS_DOMAIN_ID 가 백엔드와 같은지 확인하세요."
    : "이 기록에는 관절값이 없습니다 (관절을 남기기 전에 쌓인 동작입니다). 지금 움직이는 것부터는 기록된 관절값으로 그려집니다.";
}

/** 기록에서 읽은 그리퍼 값을 pose.js 가 아는 세 값으로 좁힌다.
 *  관절을 남기기 전에 쌓인 행은 칸이 아예 NULL 이다 — 그건 "모름" 이다. */
function gripOf(v) {
  return v === "open" || v === "closed" ? v : null;
}

/** @param t 재생 중이면 0~1, 아니면 null(끝 자세로 정지). */
function drawPose(t) {
  if (!pctx) return;
  const W = pcv.width, H = pcv.height;
  pctx.clearRect(0, 0, W, H);

  const e = selected();
  const start = e && armOf(e.from_joints, e.from);
  const end = e && armOf(e.to_joints, e.to);
  const chip = $("pose-mode");
  playFrom = start; playTo = end;

  if (!start && !end) {
    pctx.strokeStyle = css("--line");
    pctx.strokeRect(0.5, 0.5, W - 1, H - 1);
    poseLabel(e ? "이 기록에는 자세를 그릴 값이 없습니다"
                : "동작을 고르면 그때의 팔 자세를 그립니다", W / 2, H / 2);
    chip.textContent = "–";
    chip.classList.remove("stale");
    if ($("pose-msg")) $("pose-msg").textContent = "";
    return;
  }

  // 재생 중이면 진한 팔을 중간 자세로 바꿔 그린다. 옅은 시작 자세는 그대로
  // 남긴다 — 어디서 출발했는지가 사라지면 얼마나 움직였는지 안 읽힌다.
  const playing = t != null && start && end;
  const moving = playing ? armBetween(start, end, t) : end;

  // 집게 개폐. 웹이 낸 동작에만 기록이 있다 (app/motion_log.py — 노드나
  // 펜던트가 만지면 웹이 보낸 명령이 낡아서, 아예 안 남긴다).
  const g0 = gripOf(e && e.from_grip), g1 = gripOf(e && e.to_grip);
  // **언제** 열고 닫았는지는 기록에 없다. 남는 것은 이 동작의 시작·끝
  // 상태뿐이라, 그 사이를 재생 시간에 고르게 펴서 그린다 — "이 동작 중
  // 어딘가에서 바뀌었다" 까지가 실제로 아는 전부다.
  const gNow = playing && g0 !== g1
    ? { state: t < 0.5 ? g0 : g1,
        half: Pose.gripperHalf(g0) +
              (Pose.gripperHalf(g1) - Pose.gripperHalf(g0)) * t }
    : { state: g1 };

  const arms = [];
  if (start) arms.push({ arm: start, accent: false, grip: { state: g0 } });
  if (moving) arms.push({ arm: moving, accent: true, grip: gNow });
  // 배율은 **시작·끝 기준으로 고정**한다. 중간 자세만으로 맞추면 재생하는
  // 동안 그림이 커졌다 작아졌다 해서 팔이 아니라 화면이 움직여 보인다.
  const bounds = [];
  if (start) bounds.push({ arm: start });
  if (end) bounds.push({ arm: end });

  const gap = 12, w = (W - gap) * 0.67;
  poseSide([0, 0, w, H], arms, bounds);
  poseTop([w + gap, 0, W - w - gap, H], arms, end);
  poseLabel(playing ? "측면 (시작 옅게 · 지금 진하게)"
                    : "측면 (시작 옅게 · 끝 진하게)", w / 2, 14);
  poseLabel("위에서 (J1)", w + gap + (W - w - gap) / 2, 14);

  // 재생 진행 막대. 어디쯤인지 안 보이면 멈춘 것인지 끝난 것인지 모른다.
  // 패널 **위쪽 테두리**에 붙인다 — 아래쪽에는 관절값 readout 이 있어서
  // 거기 그리면 숫자를 덮는다.
  if (playing) {
    pctx.lineWidth = 2.5;
    pctx.strokeStyle = css("--grid");
    pctx.beginPath(); pctx.moveTo(1, 3); pctx.lineTo(w - 1, 3); pctx.stroke();
    pctx.strokeStyle = css("--accent");
    pctx.beginPath(); pctx.moveTo(1, 3); pctx.lineTo(1 + (w - 2) * t, 3); pctx.stroke();
    pctx.lineWidth = 1;
  }

  poseNote(arms);
  const exact = arms.every((a) => a.arm.exact);
  const some = arms.some((a) => a.arm.exact);
  chip.textContent = exact ? "기록된 관절값"
    : some ? "한쪽만 관절 기록" : "TCP 로 역산 · 근사";
  // 근사일 때는 칩을 흐리게 — 화면이 스스로 "이건 추정이다" 라고 말한다.
  chip.classList.toggle("stale", !exact);

  const j = end && end.exact ? (e.to_joints || []) : null;
  poseLabel(j ? `J ${j.map(degText).join(" ")}`
              : "관절 기록 없음 — TCP 로 역산", 8, H - 8, "left");
  // 집게 상태도 글자로. **측면 패널 안**에 둔다 — 캔버스 오른쪽 끝에 붙이면
  // 위에서-본 패널의 "J1 22° → 22°" 와 겹친다 (실제로 겹쳤다).
  // 문구는 검사 화면과 같은 것을 쓴다 (Pose.gripperLabel) — 두 화면이 다르게
  // 말하면 조작자가 어느 쪽을 믿을지 알 수 없다. 바뀐 경우만 화살표로
  // 잇는다. 양쪽에 "그리퍼" 를 두 번 적으면 관절값 readout 까지 밀린다.
  poseLabel(g0 !== g1 && g0 && g1
              ? `${Pose.gripperLabel(g0)} → ${g1 === "open" ? "열림" : "닫힘"}`
              : Pose.gripperLabel(gNow.state),
            w - 8, H - 8, "right");
}

/* ── 조작 ──────────────────────────────────────────────────────── */

function pickGroup(attr, apply) {
  document.querySelectorAll(`[${attr}]`).forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(`[${attr}]`).forEach(
        (o) => o.classList.toggle("sel", o === b));
      apply(b.getAttribute(attr));
      load();
    };
  });
}

pickGroup("data-source", (v) => { filt.source = v; });
pickGroup("data-since", (v) => { filt.since = Number(v) || 0; });

$("hist-limit").onchange = (ev) => {
  filt.limit = Number(ev.target.value) || 100;
  load();
};
$("hist-reload").onclick = () => load();

// ↑ ↓ 로 목록을 넘긴다. 개략도가 같이 바뀌므로 하나씩 되짚기 좋다.
document.addEventListener("keydown", (ev) => {
  if (ev.key !== "ArrowUp" && ev.key !== "ArrowDown") return;
  if (ev.target instanceof HTMLSelectElement) return;
  const i = events.findIndex((e) => e.id === selId);
  if (i < 0) return;
  const next = i + (ev.key === "ArrowDown" ? 1 : -1);
  if (next < 0 || next >= events.length) return;
  ev.preventDefault();
  selId = events[next].id;
  render();
  playPose();
});

// 다시 보기 버튼. 왕복처럼 시작·끝이 겹치는 동작은 정지 화면으로는 아무것도
// 안 움직인 것처럼 보여서, 손으로 한 번 더 돌려볼 수 있어야 한다.
if ($("pose-play")) $("pose-play").onclick = () => playPose();

// 탭을 떠나면 재생을 멈춘다. 안 보이는 화면에 requestAnimationFrame 을
// 남겨두면 브라우저가 프레임을 몰아줬을 때 한꺼번에 튄다.
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { stopPlay(); drawPose(); }
});

// 테마가 바뀌면 css() 가 주는 색이 달라진다. 다시 그린다.
if (window.matchMedia) {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  if (mq.addEventListener) mq.addEventListener("change", draw);
}

load();
// 안 보이는 탭에서는 부르지 않는다. 이 화면은 열어두고 보는 성격이라 탭이
// 여러 개 남기 쉽고, 마스터 PC 는 tailnet 너머에서도 읽힌다.
setInterval(() => { if (!document.hidden) load(); }, RELOAD_MS);

/* 테마가 바뀌면 캔버스를 다시 그린다 — 이유는 app.js 끝의 같은 주석 참고.
   목록·상세는 CSS 가 칠하므로 건드리지 않는다 (render() 를 부르면 고른 행과
   스크롤이 초기화된다). */
document.addEventListener("theme-change", () => {
  draw();
  drawPose();
});
