"use strict";
/* 화면 테마 — light · dark · system.
 *
 * **`<head>` 에서 동기로 실행된다.** defer/async 를 붙이면 첫 페인트가 시스템
 * 테마로 한 번 그려진 뒤 뒤집혀서 화면이 번쩍인다 (FOUC). 그래서 이 파일은
 * 세 화면 모두 `<head>` 안, 스타일시트 바로 뒤에 놓는다.
 *
 * 저장은 **localStorage** 다. 서버에 두면 한 사람이 다크로 바꾼 것이 관객·조원
 * 화면까지 같이 바뀐다 — 보는 사람마다 다른 값이어야 하는 종류다.
 *
 * CSS 쪽 계약은 `<html>` 의 data-theme 속성 하나다:
 *   없음            → 시스템 설정을 따른다 (prefers-color-scheme)
 *   data-theme=dark  → 항상 다크
 *   data-theme=light → 항상 라이트
 */
(function () {
  const KEY = "theme";
  const MODES = ["light", "dark", "system"];

  // 이번 세션에서 고른 값. 저장이 막힌 브라우저에서도 **고른 것이 화면에
  // 반영된 동안에는** read() 가 그것을 돌려줘야 한다. 안 그러면 화면은
  // 라이트인데 설정 칩은 "시스템 동기화" 라고 적히는 거짓말이 된다.
  let current = null;
  let storageOK = true;   // localStorage 를 실제로 쓸 수 있나

  function read() {
    if (current) return current;
    try {
      const saved = localStorage.getItem(KEY);
      return MODES.includes(saved) ? saved : "system";
    } catch (e) {
      // 사생활 보호 모드나 사이트 데이터 차단이면 접근 자체가 던진다.
      // 그때는 시스템 설정으로 도는 게 맞다 — 화면이 안 뜨는 것보다 낫다.
      storageOK = false;
      return "system";
    }
  }

  /** 고른 값이 새로고침 뒤에도 남는가 (false 면 이번 세션 한정) */
  function canPersist() { return storageOK; }

  function apply(mode) {
    const root = document.documentElement;
    if (mode === "light" || mode === "dark") root.setAttribute("data-theme", mode);
    else root.removeAttribute("data-theme");
  }

  function save(mode) {
    if (!MODES.includes(mode)) return;
    try {
      if (mode === "system") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, mode);
      storageOK = true;
    } catch (e) {
      /* 저장을 못 해도 이번 세션 동안은 적용된다 — current 가 들고 있다 */
      storageOK = false;
    }
  }

  function notify() {
    // 캔버스는 **그리는 순간** getComputedStyle 로 색을 읽는다 (app.js 의 css()).
    // 이미 그려진 곡선·개략도는 테마가 바뀌어도 예전 색 그대로 남으므로,
    // 듣는 쪽이 다시 그리게 알린다.
    document.dispatchEvent(new CustomEvent("theme-change", { detail: { mode: read() } }));
  }

  function set(mode) {
    if (!MODES.includes(mode)) return;
    current = mode;
    save(mode);
    apply(mode);
    notify();
  }

  apply(read());

  // 시스템 동기화 중에 OS 가 낮/밤을 바꾸면 따라간다. CSS 는 미디어 쿼리가
  // 알아서 바꾸지만, 캔버스는 안 그렇다 — 그래서 여기서도 알린다.
  try {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemChange = () => { if (read() === "system") notify(); };
    if (mq.addEventListener) mq.addEventListener("change", onSystemChange);
    else if (mq.addListener) mq.addListener(onSystemChange);   // 구형 사파리
  } catch (e) {
    /* matchMedia 가 없으면 시스템 추적만 못 할 뿐, 수동 선택은 그대로 된다 */
  }

  window.Theme = { KEY, MODES, read, apply, save, set, canPersist };
})();
