/* 자세 개략도의 공용 조각 — 그리퍼 그리기와 자세 보간.
 *
 * 검사 화면(app.js)과 히스토리(history.js)가 팔을 각각 그린다. 좌표계도
 * 배율도 달라서 그리는 코드를 하나로 합칠 수는 없지만, **그리퍼 모양과
 * 보간 규칙은 같아야 한다** — 두 화면의 그림이 다르면 조작자가 둘 중
 * 어느 쪽을 믿어야 할지 알 수 없다. 그래서 그 둘만 여기 둔다.
 *
 * 빌드 도구가 없으므로 전역(window.Pose)으로 노출한다. 두 페이지가
 * 각자 <script src="/pose.js"> 로 먼저 읽는다.
 */
(function (global) {
  "use strict";

  /** 두 점을 잇는 단위 벡터. 길이가 0 이면 아래쪽(공구 기본 방향). */
  function unit(from, to) {
    const dx = to[0] - from[0], dy = to[1] - from[1];
    const d = Math.hypot(dx, dy);
    if (d < 1e-6) return [0, 1];
    return [dx / d, dy / d];
  }

  // 턱 벌어짐(반폭)을 `size` 대비 비율로. 애니메이션은 이 사이를 채운다.
  //
  // 예전 값(open .62 / closed .2)은 size 15 에서 턱 사이가 18.6px ↔ 6px 이라,
  // 400px 짜리 개략도에서 **여닫는 것이 눈에 안 띄었다.** 벌어짐 차이를
  // 8배로 벌린다 — 열림은 몸통 폭만큼 활짝, 닫힘은 거의 맞물린다.
  const GRIP_HALF = { open: 0.85, closed: 0.11, unknown: 0.45 };

  //: 턱이 다 열리거나 닫히는 데 걸리는 시간 [ms].
  //  실기 값에 맞춘다 — ros_bridge.gripper() 가 "~1초" 라고 안내한다.
  //  화면만 빨리 끝나면 조작자는 이미 물린 줄 알고 다음 동작을 누른다.
  const GRIP_MS = 900;

  /** 상태 → 벌어짐 비율. 모르는 값은 그 중간. */
  function gripperHalf(state) {
    return GRIP_HALF[state === "open" || state === "closed" ? state : "unknown"];
  }

  /** RG2 그리퍼 개략도 — 공구 끝에 턱 두 개.
   *
   *  `state` 는 "open" · "closed" · null(모름) 이다. **모를 때는 반쯤 벌린
   *  회색**으로 그린다. 닫힌 모양으로 그려두면 화면이 모르는 것을 아는 척하게
   *  된다 — 실제로 웹은 마지막으로 **보낸 명령**만 알고 물린 상태는 모른다.
   *
   *  좌표는 화면 픽셀이다. 호출부가 자기 배율로 wrist·tip 을 넘긴다.
   *
   *  `half` 를 주면 그 비율(0~1)로 그린다. 개폐 **중간**을 그리는 값이라
   *  애니메이션이 두 상태 사이를 채울 때 쓴다. 안 주면 state 로 정한다.
   *
   *  @param ctx    2D 컨텍스트
   *  @param wrist  손목 [x, y] (픽셀)
   *  @param tip    공구 끝 [x, y] (픽셀)
   *  @param opts   { state, half, size, color, dim }
   */
  function drawGripper(ctx, wrist, tip, opts) {
    const o = opts || {};
    const size = o.size || 12;              // 턱 길이 [px]
    const state = o.state === "open" || o.state === "closed" ? o.state : null;
    // 벌어짐(반폭). 열림이 제일 넓고, 모를 때는 그 사이.
    const frac = Number.isFinite(o.half) ? o.half : gripperHalf(state);
    const half = size * frac;

    const u = unit(wrist, tip);             // 공구 축 방향
    const n = [-u[1], u[0]];                // 축에 수직

    // 손목 쪽으로 조금 물러난 곳에서 시작한다 — 공구 끝(빨간 선)과 겹치면
    // 어디까지가 공구고 어디부터가 턱인지 안 읽힌다.
    const root = [tip[0] - u[0] * size * 0.15, tip[1] - u[1] * size * 0.15];
    const tipOut = size * 0.85;             // 턱이 축 방향으로 뻗는 길이

    ctx.save();
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = o.dim ? 2 : 3;
    ctx.strokeStyle = o.color || "currentColor";
    if (!state) ctx.setLineDash([3, 2.5]);  // 모르는 값은 점선 — 추정 표시

    // 턱은 ⌐ 모양이다 — 축을 따라 뻗은 뒤 끝에서 **안쪽으로** 꺾인다.
    // 곧은 막대 두 개였을 때는 열림·닫힘이 그저 간격 차이라, 물체를 무는
    // 쪽이 어디인지가 안 읽혔다. 꺾인 끝이 서로 마주 보므로 닫히면
    // 맞물리는 것이 보인다.
    const pad = size * 0.26;
    for (const s of [1, -1]) {
      const a = [root[0] + n[0] * half * s, root[1] + n[1] * half * s];
      const b = [a[0] + u[0] * tipOut, a[1] + u[1] * tipOut];
      // 안쪽으로 꺾는 길이는 벌어짐을 넘지 않는다 — 닫혔을 때 서로 뚫고
      // 지나가면 X 자로 보인다.
      const inward = Math.min(pad, Math.max(0, half - ctx.lineWidth * 0.5));
      const c = [b[0] - n[0] * inward * s, b[1] - n[1] * inward * s];
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
      ctx.lineTo(c[0], c[1]);
      ctx.stroke();
    }
    // 두 턱을 잇는 가로대 (그리퍼 몸통). 이게 없으면 턱 두 개가 따로 논다.
    ctx.setLineDash([]);
    ctx.beginPath();
    ctx.moveTo(root[0] + n[0] * half, root[1] + n[1] * half);
    ctx.lineTo(root[0] - n[0] * half, root[1] - n[1] * half);
    ctx.stroke();
    ctx.restore();
  }

  /** 그리퍼 상태를 사람 말로. 화면 라벨과 툴팁이 같은 문구를 쓰게. */
  function gripperLabel(state) {
    return state === "open" ? "그리퍼 열림"
         : state === "closed" ? "그리퍼 닫힘"
         : "그리퍼 상태 모름";
  }

  // ── 보간 ────────────────────────────────────────────────────────────
  //
  // 재생은 **기록된 두 시점 사이를 잇는 그림**이지 실제 궤적이 아니다.
  // 로봇이 그 사이를 어떤 경로로 갔는지는 기록에 없다 (시작·끝 관절값만
  // 남는다). 그래서 화면이 "재현" 이라고 말하지 않고 "이어서 보기" 라고
  // 말하게 두는 편이 정직하다.

  const lerp = (a, b, t) => a + (b - a) * t;

  /** 같은 길이의 숫자 배열 두 개를 t(0~1) 로 섞는다. 못 섞으면 null. */
  function lerpArray(a, b, t) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return null;
    const out = [];
    for (let i = 0; i < a.length; i++) {
      const x = Number(a[i]), y = Number(b[i]);
      if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
      out.push(lerp(x, y, t));
    }
    return out;
  }

  /** 부드럽게 시작하고 부드럽게 멈춘다 (ease-in-out). 등속으로 움직이면
   *  기계가 아니라 슬라이드처럼 보인다. */
  function ease(t) {
    const x = Math.max(0, Math.min(1, t));
    return x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
  }

  /** 사용자가 움직임을 줄여달라고 했는가 (OS 설정). 그러면 재생하지 않고
   *  끝 자세만 보여준다 — 접근성 설정을 화면이 무시하면 안 된다. */
  function reducedMotion() {
    try {
      return global.matchMedia &&
             global.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch (_) {
      return false;
    }
  }

  // ── 개폐 모션 ───────────────────────────────────────────────────────
  //
  // 그리퍼 상태가 바뀌면 턱이 **그 사이를 지나간다.** 값이 툭 바뀌는 그림은
  // 조작자가 "바뀌었다" 를 놓치기 쉽고(캔버스는 깜빡임이 없다), 실기와도
  // 다르다 — 실제 RG2 는 1초쯤 걸려 닫힌다.
  //
  // 벽시계로 도는 애니메이션이라 **검사 화면(app.js)** 이 쓴다. 히스토리
  // 재생은 시간축이 재생 위치라, 거기서는 gripperHalf 를 직접 섞는다.

  /** 개폐 애니메이터 하나. `redraw` 는 프레임마다 불린다.
   *
   *  쓰는 쪽:
   *      const grip = Pose.gripAnim(drawRobot);
   *      grip.set(t.gripper);       // 상태가 바뀌면
   *      ... drawGripper(ctx, w, tip, { state: grip.state(), half: grip.half() })
   *
   *  두 화면이 각자 rAF 를 돌리면 감속 곡선과 시간이 갈린다. 그래서 그리는
   *  코드가 아니라 **타이밍**을 여기 둔다.
   */
  function gripAnim(redraw) {
    let cur = null;          // 지금 그리는 상태 (도착점)
    let from = null;         // 출발점 비율
    let t0 = 0, raf = 0;

    const stop = () => { if (raf) global.cancelAnimationFrame(raf); raf = 0; };

    /** 지금 그려야 할 벌어짐 비율. 애니메이션 중이면 그 중간값. */
    function half() {
      if (!raf) return gripperHalf(cur);
      const t = ease((global.performance.now() - t0) / GRIP_MS);
      return from + (gripperHalf(cur) - from) * t;
    }

    /** 새 상태. 같으면 아무것도 안 한다 — 텔레메트리가 같은 값을 계속
     *  보내는데 매번 다시 재생하면 턱이 영원히 떨린다. */
    function set(next) {
      next = next === "open" || next === "closed" ? next : null;
      if (next === cur) return false;
      from = half();                    // 진행 중이었으면 그 자리에서 이어간다
      cur = next;
      stop();
      // 접근성 설정을 켠 사람에게는 결과만 보여준다.
      if (reducedMotion()) { if (redraw) redraw(); return true; }
      t0 = global.performance.now();
      const step = () => {
        const done = global.performance.now() - t0 >= GRIP_MS;
        if (done) raf = 0;
        if (redraw) redraw();
        if (!done) raf = global.requestAnimationFrame(step);
      };
      raf = global.requestAnimationFrame(step);
      return true;
    }

    return { set, half, stop, state: () => cur, busy: () => raf !== 0 };
  }

  global.Pose = { drawGripper, gripperLabel, gripperHalf, gripAnim, GRIP_MS,
                  lerpArray, ease, unit, reducedMotion };
})(window);
