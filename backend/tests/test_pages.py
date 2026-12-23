#!/usr/bin/env python3
"""화면 넷이 서로 같은 자리를 지키는지.

    cd backend && python3 -m pytest tests/test_pages.py -q

화면마다 네비게이션이 달라서 "설정에 들어가면 돌아올 링크가 없다" 가 실제로
났습니다. 이력·조작이 어느 화면에 있는지도 여러 번 옮겼습니다. 옮기는 것은
괜찮지만 **한 화면만 빠뜨리는 것**이 문제라, 여기서 넷을 나란히 놓고 봅니다.
"""

import asyncio
import pathlib
import re
from html.parser import HTMLParser

import pytest

import app.main as main

FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "public"

#: (라우트 함수, 주소, 파일명)
PAGES = [
    (main.index, "/", "index.html"),
    (main.control_page, "/control", "control.html"),
    (main.history_page, "/history", "history.html"),
    (main.settings_page, "/settings", "settings.html"),
]

#: 네 화면 모두 같은 순서로 갖고 있어야 하는 이동 링크.
NAV = ["/", "/control", "/history", "/settings"]


def _req(path):
    return type("R", (), {"scope": {"type": "http", "method": "GET",
                                    "path": path, "headers": []}})()


def html(name):
    return (FRONTEND / name).read_text(encoding="utf-8")


# ── 라우트 ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("route,url,name", PAGES)
def test_라우트가_제_파일을_돌려준다(route, url, name):
    r = asyncio.run(route(_req(url)))
    assert r.status_code == 200
    assert pathlib.Path(r.path).name == name


# ── 네비게이션 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("_r,url,name", PAGES)
def test_네_화면이_같은_네비게이션을_같은_순서로_갖는다(_r, url, name):
    links = re.findall(r'<a href="([^"]+)" class="nav-link"', html(name))
    assert links == NAV, f"{name}: {links}"


@pytest.mark.parametrize("_r,url,name", PAGES)
def test_지금_보는_화면이_표시된다(_r, url, name):
    """aria-current 가 없으면 어느 화면인지 눈으로 알 수 없다."""
    m = re.findall(r'<a href="([^"]+)" class="nav-link" aria-current="page"',
                   html(name))
    assert m == [url], f"{name}: {m}"


# ── 무엇이 어느 화면에 있나 ─────────────────────────────────────────

#: 누르면 **로봇이 움직이는** 것. 검사 화면에 하나도 없어야 한다.
#: 헤더의 검사 시작/정지/긴급 정지는 검사 명령이라 여기 없다.
MOVES_ROBOT = ['id="ops"', 'id="ops-manual"', 'id="teleop-pad"',
               'data-proc="bringup"', 'data-jog=', 'id="motion-select"',
               'id="jog-step"', 'id="btn-home"', 'id="btn-press"',
               'id="btn-motion-run"', 'id="btn-motion-stop"',
               'id="btn-teleop"', 'id="btn-grip"',
               'id="rb-msg"', 'data-estop']

#: 로봇 상태 카드가 들고 있는 조각. **두 화면에 각각 하나씩** 있어야 한다.
ROBOT_STATUS_IDS = ["rb-dot", "rb-state", "tel-fz", "tel-z", "tel-age",
                    "robot-view", "limit-warn",
                    "pos-x", "copy-posx", "pos-j", "copy-posj"]


def test_움직이는_조작은_로봇_조작_화면에만_있다():
    """읽기 전용(로봇 상태)은 두 화면에 다 있다 — 여기서 보는 것은
    **누르면 로봇이 움직이는 것**뿐이다.

    검사 화면에 조작을 같이 두면 1000px 높이에서 넷 중 둘만 보였고,
    검사 중에 그 화면에서 팔이 움직여서도 안 된다.
    """
    ctl, idx = html("control.html"), html("index.html")
    for anchor in MOVES_ROBOT:
        assert anchor in ctl, f"control.html 에 {anchor} 가 없다"
        assert anchor not in idx, f"index.html 에 {anchor} 가 남아 있다"


def test_실습과_데모는_한_드롭다운에서_고른다():
    h = html("control.html")
    values = re.findall(r'<option value="([^"]+)">', h)
    for value in ("practice1", "practice2", "practice3",
                  "demo", "demo_infinity", "demo_bow", "demo_showcase"):
        assert values.count(value) == 1, value
    assert h.count('id="btn-motion-run"') == 1
    assert h.count('id="btn-motion-stop"') == 1
    for old_id in ("btn-demo", "btn-demo-infinity", "btn-demo-bow",
                   "btn-demo-showcase", "btn-practice-stop"):
        assert f'id="{old_id}"' not in h


def test_홈과_살짝_누르기만_상시_버튼으로_남는다():
    h = html("control.html")
    start = h.index('<div class="drive-box motion-box">')
    block = h[start:h.index('<div class="drive-box">', start)]
    assert block.count('id="btn-home"') == 1
    assert block.count('id="btn-press"') == 1
    assert "data-practice" not in block


def test_공용_정지는_실행_중에도_잠기지_않는다():
    js = app_js()
    i = js.index("function setManualDisabled")
    body = js[i:js.index("\n}", i)]
    assert ":not(.motion-stop)" in body
    assert 'postJSON("/api/estop")' in js, "동기 데모도 공용 정지로 세울 수 있어야 한다"
    assert "/api/proc/${runningPractice}/stop" in js


# ── 로봇 상태 — 두 화면에 **같은 조각**이, 배치는 다르게 ──────────────
#
# 검사 화면은 `#robot-status` 카드 하나로 묶고, 조작 화면은 `#manual` 안에
# 개략도 칸·조작 칸으로 흩어 둔다 (그 화면은 조작이 주인공이라 그 배치가
# 맞다). **배치는 갈라도 조각은 같아야 한다** — 값을 채우는 것은 app.js 의
# `showRobotStatus` 한 벌이고, 그 함수는 껍데기가 아니라 조각(`#tel-fz`)이
# 있는지로 돈다.


@pytest.mark.parametrize("name", ["index.html", "control.html"])
@pytest.mark.parametrize("i", ROBOT_STATUS_IDS)
def test_로봇_상태_조각이_화면마다_하나씩만_있다(i, name):
    """두 번 나오면 getElementById 가 먼저 것만 집어서, 새 카드가 조용히 안 돈다.

    실제로 조작 카드 헤더에 있던 rb-dot·rb-state 를 옮기면서 원본을 지우는
    것을 빠뜨리기 쉽다.
    """
    assert html(name).count(f'id="{i}"') == 1, f"{name}: {i}"


class _Ancestors(HTMLParser):
    """어떤 id 를 감싼 태그들을 모은다 (기본 `#robot-status`)."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "source", "track", "wbr"}

    def __init__(self, target="robot-status"):
        super().__init__()
        self.target = target
        self.stack, self.found = [], None

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if d.get("id") == self.target and self.found is None:
            self.found = list(self.stack)
        if tag not in self.VOID:
            self.stack.append((tag, d))

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop()[0] == tag:
                break


def test_로봇_상태는_검사_화면에서_tmux_가_없어도_보인다():
    """텔레메트리·로봇 링크는 tmux 와 무관하다 (app.js 의 pollProc 주석).

    `hidden` 이 붙는 껍데기(`#ops`·`#ops-manual`) 안에 넣으면 tmux 없는 PC 에서
    로봇 상태가 통째로 사라진다 — 웹이 브링업을 못 띄우는 환경일수록 "다른
    곳에서 돌고 있다" 를 봐야 한다.

    조작 화면은 이 단언에서 뺀다. 거기는 운전 패널이 주인공이라 tmux 가 없으면
    본문이 원래 안 뜨고, `#ops-absent` 가 왜 비었는지를 말한다.
    """
    p = _Ancestors()
    p.feed(html("index.html"))
    assert p.found is not None, "index.html 에 #robot-status 가 없다"
    hidden = [a[0] for a in p.found if "hidden" in a[1]]
    assert not hidden, f"#robot-status 가 {hidden} (hidden) 안에 들어 있다"


# ── 오른쪽은 카드 하나 — 로봇 상태 + 로봇 움직임 ──────────────────
#
# 로봇 움직임은 따로 뜬 카드였다가 `#robot-status` 의 마지막 조각으로
# 들어왔습니다. 카드 둘이 나란히 서면 자리를 먹고, 둘 다 "지금 로봇이
# 무엇을 하고 있나" 라 나눌 이유가 없습니다.


class _Children(HTMLParser):
    """어떤 id 의 **직계** 자식 태그를 모은다."""

    VOID = _Ancestors.VOID

    def __init__(self, target):
        super().__init__()
        self.target, self.depth, self.kids = target, None, []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if self.depth is not None and len(self.stack) == self.depth:
            self.kids.append((tag, d))
        if d.get("id") == self.target and self.depth is None:
            self.depth = len(self.stack) + 1
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop() == tag:
                break
        if self.depth is not None and len(self.stack) < self.depth:
            self.depth = -1        # 카드를 빠져나왔다. 더 안 센다


def _kids(name, target):
    p = _Children(target)
    p.feed(html(name))
    return p.kids


def test_로봇_움직임이_로봇_상태_카드_안에_있다():
    """따로 뜬 카드로 되돌리면 오른쪽 열이 다시 둘로 갈린다.

    `#motion` 이 `#robot-status` **밖**으로 나가면 style.css 의
    `.inspect-main #robot-status{grid-template-rows:… minmax(0,1fr)}` 가
    늘릴 것이 없어져서, 두 열의 바닥이 조용히 어긋난다.
    """
    p = _Ancestors("motion")
    p.feed(html("index.html"))
    assert p.found is not None, "index.html 에 #motion 이 없다"
    ids = [a[1].get("id") for a in p.found]
    assert "robot-status" in ids, f"#motion 의 조상이 {ids} — 카드 밖이다"

    # 1180px 이상에서 `#motion` 은 `position:absolute; inset:0` 으로 뜬다.
    # 그 기준이 되는 것이 `.rs-motion-box`(position:relative) 다 — 이 칸이
    # 없으면 목록이 엉뚱한 조상을 기준으로 깔린다.
    box = p.found[-1][1].get("class", "")
    assert "rs-motion-box" in box, f"#motion 의 부모가 .rs-motion-box 가 아니다: {box!r}"


def test_로봇_상태_카드의_자식_수():
    """style.css 의 `grid-template-rows:repeat(6, auto) minmax(0,1fr)` 은
    **자식이 일곱**(움직임 앞 여섯 + 움직임)이라고 가정한다.

    자식을 하나 더 넣으면 그것이 마지막 행의 `1fr` 을 나눠 갖는 것이 아니라,
    암묵 행이 `auto` 로 붙어 로봇 움직임 자리가 줄어든다. 에러는 안 나고
    **목록만 조용히 납작해진다** — 그래서 여기서 못박는다.

    자식을 늘리거나 줄이면 CSS 의 6 도 같이 고칠 것.
    """
    kids = [t for t, _ in _kids("index.html", "robot-status")]
    assert len(kids) == 7, f"로봇 상태 카드의 자식이 {len(kids)}개: {kids}"
    assert kids[-1] == "div", f"마지막 자식이 로봇 움직임(div)이 아니다: {kids}"


# ── 헤더는 불투명 ───────────────────────────────────────────────────

def _css():
    return (FRONTEND / "style.css").read_text(encoding="utf-8")


def _rules(css):
    """`선택자 { 선언 }` 을 뽑는다.

    `@media`·`@supports` 안쪽 규칙도 **선택자만** 잡힌다 — 바깥 괄호는
    `[^{}]` 가 못 건너서 안쪽부터 물린다.
    """
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return re.findall(r"([^{}]+)\{([^{}]*)\}", css)


#: 알파를 1 미만으로 만드는 것들.
SEE_THROUGH = ["transparent", "rgba(", "hsla(", "color-mix(", "opacity"]


def test_헤더가_불투명하다():
    """헤더는 sticky 라 본문이 그 밑을 지나간다.

    blur 가 되는 브라우저에서만 88% 로 낮춘 적이 있는데, 크로미움에서도
    로봇 상태 카드가 헤더를 뚫고 비쳤다. 본문 **글자**는 흐려져 안 보이지만
    카드는 불투명한 색면 덩어리(캔버스 배경 + 테두리·그림자)라 그대로
    보인다. 알파를 조금 남기는 것으로는 안 되고 1 이어야 한다.
    """
    bad = []
    for sel, decl in _rules(_css()):
        if "header" not in [s.strip() for s in sel.split(",")]:
            continue
        if "backdrop-filter" in decl:
            bad.append(f"{sel.strip()}: backdrop-filter")
        for line in decl.split(";"):
            if "background" in line and any(t in line for t in SEE_THROUGH):
                bad.append(f"{sel.strip()}:{line.strip()}")
    assert not bad, "헤더가 반투명하다: " + " / ".join(bad)


# ── 헤더 ────────────────────────────────────────────────────────────

def _strip(name, cls):
    """헤더의 한 줄(버튼·칩)을 뽑는다.

    두 줄 다 `<div>` 를 품지 않아서 **첫 닫는 태그가 곧 끝**이다. 예전에는
    `</div>\\s*</div>` 로 찾았는데, 줄 밖에 형제가 하나 생기자(`#run-entry`)
    다음 `</div>` 짝까지 삼켜서 엉뚱한 것을 비교했다.
    """
    m = re.search(rf'<div class="{cls}">(.*?)</div>', html(name), re.S)
    assert m, f"{name} 에 .{cls} 가 없다"
    body = m.group(1)
    assert "<div" not in body, f"{name}: .{cls} 안에 <div> 가 생겼다 — 위 전제가 깨진다"
    return [ln.strip() for ln in body.splitlines() if ln.strip()]


def _hgroup(name, label):
    """헤더의 Status / Control 묶음 전체 — 줄 밖 형제까지 포함해서."""
    h = html(name)
    i = h.index(f'<p class="hgroup-label">{label}</p>')
    j = h.index("    </div>\n", i)
    return [ln.strip() for ln in h[i:j].splitlines() if ln.strip()]


def test_헤더_상태_묶음이_두_화면에서_통째로_같다():
    """상태는 **어느 화면에서 보든 같은 것**이어야 한다.

    줄 안의 칩만이 아니라 묶음 전체를 본다 — 줄 밖에 붙는 형제가 한쪽에만
    생기는 일이 실제로 났다 (`#run-entry`).
    """
    assert _hgroup("index.html", "Status") == _hgroup("control.html", "Status")


def test_헤더의_상태_줄이_두_화면에서_같다():
    assert _strip("index.html", "status-strip") == _strip("control.html", "status-strip")


# ── 헤더의 명령 줄은 **일부러 다르다** ──────────────────────────────
#
# 검사 명령(브링업·검사 시작·정지)은 검사 화면 것이다. 로봇 조작 화면에는
# 브링업·검사 노드 카드가 본문에 있어서 헤더에 또 두면 같은 일을 두 자리에서
# 하게 된다. 대신 **긴급 정지는 양쪽 다** 있어야 한다.

#: 검사 화면 헤더에만 있는 것. **긴급 정지도 여기 있다** — 아래 참고.
INSPECT_ONLY_HEADER = ['id="btn-bringup"', 'id="btn-start"',
                       'id="btn-stop"', 'id="run-entry"', 'id="btn-estop"']


@pytest.mark.parametrize("anchor", INSPECT_ONLY_HEADER)
def test_검사_명령은_검사_화면_헤더에만_있다(anchor):
    assert anchor in html("index.html"), f"index.html 에 {anchor} 가 없다"
    assert anchor not in html("control.html"), \
        f"control.html 에 {anchor} 가 남아 있다 — 본문 카드와 겹친다"


def test_로봇_조작_헤더에는_명령_줄이_없다():
    """헤더가 얇아야 본문(운전 패널·로봇 조작)이 그만큼 보인다.

    이 화면의 명령은 전부 본문 카드에 있다 — 브링업·검사 노드 기동, 조그,
    텔레옵, 긴급 정지(`estop-wide`). 헤더에 또 두면 같은 일을 두 자리에서
    하게 된다.
    """
    assert 'class="action-strip"' not in html("control.html")
    assert 'hgroup-label">Control<' not in html("control.html")


def test_검사는_검사_화면에만_있다():
    ctl, idx = html("control.html"), html("index.html")
    for anchor in ('id="plot"', 'id="verdict"', 'id="history"', 'id="descent"'):
        assert anchor in idx, f"index.html 에 {anchor} 가 없다"
        assert anchor not in ctl, f"control.html 에 {anchor} 가 남아 있다"


def test_긴급_정지는_두_화면_모두에_있다():
    """검사 중이든 조작 중이든 손에 닿아야 한다 — 자리는 화면마다 다르다.

    검사 화면은 **헤더**(sticky, 항상 같은 자리), 조작 화면은 **로봇 조작
    카드 안**(`estop-wide`)이다. 조작 화면 헤더에는 안 둔다 — 그 화면의
    명령은 전부 본문에 있고, 헤더를 비운 만큼 본문이 보인다.

    조작 화면 카드는 tmux 가 없으면 안 뜬다. 그때는 `#ops-absent` 가 검사
    화면 헤더로 보낸다 — 아래 테스트가 그 안내를 지킨다.
    """
    assert 'id="btn-estop"' in html("index.html"), "검사 화면 헤더에 긴급 정지가 없다"
    assert "data-estop" in html("control.html"), "조작 화면 카드에 긴급 정지가 없다"


def test_조작_화면이_비었을_때_긴급_정지가_어디인지_말한다():
    """tmux 가 없으면 이 화면에 긴급 정지가 하나도 안 보인다.

    막다른 길로 두지 않는다 — 어디로 가야 하는지까지 적는다.
    """
    h = html("control.html")
    i = h.index('id="ops-absent"')
    notice = h[i:h.index("</p>", i)]
    assert "긴급 정지" in notice
    assert 'href="/"' in notice


# ── 스크립트 ────────────────────────────────────────────────────────

def test_두_화면이_같은_app_js_를_쓴다():
    """화면별로 스크립트를 복사하면 조작·판정 로직이 두 벌이 된다 (CLAUDE.md §2).

    한 벌을 같이 쓰되, 없는 조각에는 손대지 않는 방식이다 (app.js 의 bind/has).
    """
    for name in ("index.html", "control.html"):
        assert '<script src="/app.js"></script>' in html(name)
        assert '<script src="/pose.js"></script>' in html(name)
    assert not (FRONTEND / "control.js").exists(), "app.js 를 복사하지 않는다"


def test_테마_스크립트는_동기_로드다():
    """defer 를 붙이면 시스템 테마로 한 번 그려진 뒤 뒤집혀 화면이 번쩍인다."""
    for _r, _u, name in PAGES:
        assert '<script src="/theme.js"></script>' in html(name), name
        assert 'src="/theme.js" defer' not in html(name), name


# ── 헤더 명령의 답이 보이는가 ───────────────────────────────────────
#
# 실제로 났던 일: 헤더의 검사 시작·정지를 눌러도 **아무 반응이 없어 보였다.**
# POST 는 나가고 응답도 받았는데, 답을 `#reasons` 에 쓰고 있었고 그 자리는
# 텔레메트리가 판정 사유로 매 프레임 덮어쓴다. 수백 ms 만에 지워진다.

def app_js():
    return (FRONTEND / "app.js").read_text(encoding="utf-8")


def test_헤더_명령의_답은_판정_사유_자리에_쓰지_않는다():
    """`post()` 는 헤더 줄(flashCmd)로 보낸다 — `#reasons` 는 덮어쓰인다."""
    js = app_js()
    body = js[js.index("async function post(path)"):]
    body = body[:body.index("\n}")]
    assert "flashCmd(" in body, "헤더 줄로 보내야 한다"
    assert '$("reasons")' not in body, (
        '#reasons 는 텔레메트리가 덮어쓴다 — 여기에 쓰면 답이 조용히 사라진다')


def test_실행_중_표시보다_명령의_답이_먼저다():
    """한 줄을 같이 쓴다. 방금 누른 것에 대한 답이 진입점 표시보다 앞선다."""
    js = app_js()
    body = js[js.index("function showRunEntry()"):]
    body = body[:body.index("\n}")]
    assert "cmdMsg ||" in body, "명령 메시지가 우선해야 한다"


def test_긴급_정지의_답도_헤더에_남는다():
    """가장 지워지면 안 되는 답이다. 실패면 눈에 띄게(bad) 적는다."""
    js = app_js()
    i = js.index("async function doEstop")
    body = js[i:js.index("\n}", i)]
    assert "flashCmd(" in body


# ── 브링업 버튼이 켜짐/꺼짐을 말하는가 ──────────────────────────────

def test_기동_버튼이_켜짐_꺼짐을_글씨로_적는다():
    """색만으로 알리지 않는다 (색각 이상·흑백 화면). 예전에는 떠 있으면
    `disabled` 뿐이라 눌러도 아무 일이 없고 이유는 title 에만 있었다."""
    js = app_js()
    i = js.index("function syncPowerBtn(")
    body = js[i:js.index("\n}", i)]
    assert 'label + (up ? " ON" : " OFF")' in body, "글씨로 상태를 적는다"
    assert 'setAttribute("aria-pressed"' in body
    # 두 버튼의 이름표는 syncPowerBtns 가 준다
    j = js.index("function syncPowerBtns")
    outer = js[j:js.index("\n}", j)]
    assert '"브링업"' in outer and '"검사 노드"' in outer


def test_검사가_도는_중에는_브링업을_내리지_않는다():
    """브링업을 내리면 로봇 연결이 끊긴다. 검사 중이면 거절한다."""
    js = app_js()
    i = js.index('bind("btn-bringup"')
    body = js[i:js.index("\n});", i)]
    assert "procBusy" in body, "검사 중인지 봐야 한다"
    assert "window.confirm" in body, "내리기 전에 한 번 묻는다"


# ── 브랜치 경고가 두 화면에 있는가 ──────────────────────────────────
#
# 2026-08-27: 마스터 PC 가 `main` 이 아닌 브랜치를 반나절 물고 있었고, 웹은
# 멀쩡히 떴다. 고쳐서 머지한 것만 화면에 안 나타났다. 배포 타이머는 제대로
# 멈춰 섰지만 저널에만 한 줄 남겼고, **저널을 보는 사람이 없었다.**

def test_브랜치_경고가_두_화면에_다_있다():
    """한 화면만 넣으면 다른 화면을 보던 사람은 계속 모른다."""
    for name in ("index.html", "control.html"):
        h = html(name)
        assert 'id="branch"' in h, name
        assert "branch-bad" in h, name
        # 평소에는 없다 — 늘 뜨는 경고는 진짜일 때 무시된다.
        i = h.index('id="branch"')
        assert "hidden" in h[i:h.index(">", i)], f"{name}: 기본은 숨김이어야 한다"


def test_화면은_어느_브랜치가_맞는지_스스로_정하지_않는다():
    """`!== "main"` 을 프론트에 박으면 기준이 두 벌이 된다.

    서버가 `expected` 와 `ok` 를 주고, 화면은 그것만 본다.
    """
    js = app_js()
    i = js.index("function showBranch")
    body = js[i:js.index("\n}", i)]
    assert "repo.ok === false" in body, "판단은 서버가 준 ok 를 쓴다"
    assert '"main"' not in body.replace('repo.expected || "main"', ""), (
        "기대 브랜치를 화면에 박아두지 않는다 — 서버의 expected 를 쓴다")


# ── 헤더 명령 줄은 하는 순서대로 서 있는가 ──────────────────────────
#
# 브링업 → 검사 노드 → 검사 시작 → 정지 → 긴급 정지.
# 검사 노드가 /control 에만 있던 동안, 검사 화면만 보던 사람은
# "/inspection/start 서비스가 없습니다" 를 보고도 어디서 켜는지 몰랐다.

HEADER_ORDER = ["btn-bringup", "btn-node", "btn-start", "btn-stop", "btn-estop"]


def test_헤더_명령이_하는_순서대로_서_있다():
    h = html("index.html")
    seen = [i for i in HEADER_ORDER if f'id="{i}"' in h]
    assert seen == HEADER_ORDER, f"빠졌거나 순서가 다릅니다: {seen}"
    pos = [h.index(f'id="{i}"') for i in HEADER_ORDER]
    assert pos == sorted(pos), "화면에 놓인 순서가 하는 순서와 다릅니다"


def test_검사_노드_버튼은_입력을_묻지_않는다():
    """supervisor 의 `node` 는 `modes: ()` 라 조작자 이름도 확인창도 안 탄다.

    브링업의 모드를 따라가므로 카드를 거칠 이유가 없다. 여기에 이름을 묻는
    코드가 생기면 브링업과 답이 갈린다.
    """
    js = app_js()
    i = js.index('bind("btn-node"')
    body = js[i:js.index("\n});", i)]
    assert "askOperator" not in body, "검사 노드는 조작자 이름을 묻지 않는다"
    assert "procPost(\"node\", \"start\"" in body


def test_검사_노드도_검사_중에는_내리지_않는다():
    js = app_js()
    i = js.index('bind("btn-node"')
    body = js[i:js.index("\n});", i)]
    assert "procBusy" in body
    assert "window.confirm" in body


def test_두_기동_버튼이_같은_코드를_쓴다():
    """복사하면 한쪽만 낡는다 — 이 레포가 여러 번 물린 자리다."""
    js = app_js()
    i = js.index("function syncPowerBtns")
    body = js[i:js.index("\n}", i)]
    assert body.count("syncPowerBtn(") == 2, "브링업·검사 노드가 같은 함수를 쓴다"


# ── 브링업을 내리면 검사 노드도 내려가는가 ──────────────────────────
#
# 브링업만 내리면 화면에 "검사 노드 ON · 로봇 연결 없음" 이 남는다.
# 켜져 있다고 적어놓고 아무것도 못 하는 상태다.

def test_브링업을_내리면_검사_노드도_내린다():
    js = app_js()
    i = js.index('bind("btn-bringup"')
    body = js[i:js.index("\n});", i)]
    assert "stopStack(" in body, "둘을 같이 내리는 경로를 거쳐야 한다"
    assert "검사 노드도 같이 내립니다" in body, "무엇이 내려가는지 먼저 말한다"


def test_켠_역순으로_내린다():
    """브링업을 먼저 끊으면 검사 노드가 컨트롤러를 잃은 채 남는다."""
    js = app_js()
    i = js.index("async function stopStack")
    body = js[i:js.index("\n}", i)]
    assert body.index('"node", "stop"') < body.index('"bringup", "stop"')


def test_로봇이_없으면_검사_시작_전에_묻는다():
    """`bringupUp` 만 보면 안 된다 — 다른 PC·SSH 가 띄운 브링업은
    robotLink 로만 보인다. 그때는 로봇이 물려 있으므로 묻지 않는다."""
    js = app_js()
    i = js.index('bind("btn-start"')
    body = js[i:js.index("\n});", i)]
    assert "bringupUp" in body and 'robotLink.state === "down"' in body


# ── 모바일에서 글자가 쪼개지지 않는가 ───────────────────────────────
#
# 390px 화면에서 명령 버튼 다섯이 flex:1 로 균등 배분되어 하나가 64px 이
# 됐다. "검사 시 / 작", "긴급 정 / 지" 처럼 낱말 가운데가 잘렸고,
# border-radius:999px 이라 원형으로 보였다.

def css():
    return (FRONTEND / "style.css").read_text(encoding="utf-8")


def test_한국어는_어절_단위로_끊는다():
    """기본값은 낱말 가운데를 자른다. 한국어 화면에서는 어절이 맞다."""
    c = css()
    assert "word-break:keep-all" in c
    # 어절이 칸보다 길면(긴 URL·식별자) 넘치지 않게 예외를 둔다
    assert "overflow-wrap:break-word" in c


def test_모바일_명령_줄은_두_열이고_긴급_정지가_한_줄이다():
    c = css()
    i = c.index("@media (max-width:560px)")
    block = c[i:i + 1600]
    assert "grid-template-columns:1fr 1fr" in block, "다섯을 한 줄에 밀어넣지 않는다"
    assert ".action-strip .estop{grid-column:1/-1" in block, (
        "긴급 정지는 한 줄을 통째로 쓴다 — 급할 때 가장 크게")
    assert "min-height:46px" in block, "손가락 터치 최소치"


# ── 검사 중 로봇이 끊긴 것을 두 화면이 다 말하는가 ──────────────────

def test_링크_끊김_경고가_두_화면에_다_있다():
    """한 화면만 넣으면 다른 화면을 보던 사람은 계속 모른다."""
    for name in ("index.html", "control.html"):
        h = html(name)
        assert 'id="link-lost"' in h, name
        i = h.index('id="link-lost"')
        tag = h[i:h.index(">", i)]
        assert "hidden" in tag, f"{name}: 평소에는 없어야 한다"
        assert 'role="alert"' in tag, f"{name}: 화면을 안 보는 사람에게도 알린다"
        right = h.index('<div class="right">')
        status = h.index('<p class="hgroup-label">Status</p>', right)
        assert right < i < status, f"{name}: 경고는 STATUS 왼쪽에 있어야 한다"

    # 화면에는 짧게, 툴팁에는 전문. 짧은 문구만 남기면 "지금 보고 있는 곡선이
    # 실제가 아닐 수 있다" 와 "어디를 봐야 하나" 가 통째로 사라진다.
    js = app_js()
    assert 'const message = "⚠ 검사가 도는 중인데 로봇 연결이 끊겼습니다";' in js
    assert "화면의 슬롯·곡선은 실제 동작이 아닐 수 있습니다" in js
    assert "el.title = lost ? full : \"\";" in js


def test_화면은_링크_끊김을_스스로_판단하지_않는다():
    """`procBusy && robotLink.state === "down"` 을 프론트에 박으면 기준이
    두 벌이 된다. 서버의 `link_lost` 하나만 본다."""
    js = app_js()
    i = js.index("function showLinkLost")
    body = js[i:js.index("\n}", i)]
    assert "procBusy" not in body and "robotLink" not in body, (
        "판단은 서버가 한다 — 여기서는 받은 값만 보인다")


# ── 브링업 카드 메시지 순차 표시 ──────────────────────────────────

def test_브링업_상태와_명령_결과는_한_영역에서_순환한다():
    h = html("control.html")
    i = h.index('data-message-cycle')
    block = h[i:h.index("</div>", i)]
    assert 'aria-live="polite"' in block
    assert 'data-runinfo hidden' in block
    assert 'data-msg hidden' in block
    assert 'data-message-page hidden' in block

    js = app_js()
    assert "const PROC_NOTICE_MS = 4000" in js
    assert "function enqueueCardNotice" in js
    assert "card.noticeQueue.shift() || null" in js
    assert "function setCardPersistentNotices" in js
    assert 'info.textContent += " · ⚠' not in js, (
        "경고를 한 문장에 이어 붙이지 않는다")

    c = css()
    assert ".proc-message-cycle > [hidden]{display:none}" in c
    assert "line-height:1.4" in c


def test_경고는_순환하지_않고_상시_보인다():
    """넷이 동시에 뜨면 순환에서는 각각 16초 중 4초만 보인다.

    위험할수록 경고가 늘고, 경고가 늘수록 각각이 덜 보이는 구조가 된다.
    특히 "웹 긴급 정지 불가" 는 물리 E-Stop 밖에 없다는 뜻이라, 그 4초를
    놓친 조작자에게는 없는 것과 같다.
    """
    h = html("control.html")
    assert "data-warnings" in h, "경고 전용 영역이 있어야 한다"

    js = app_js()
    assert "function setCardWarnings" in js
    # 이 넷은 순환 큐(notices)가 아니라 상시 목록(warnings)으로 가야 한다.
    줄 = js.splitlines()
    for 경고 in ("⚠ 실물 로봇(real) 구동 중",
                 "⚠ 로봇 응답 없음",
                 "⚠ 백엔드 ROS 미연결 — 웹 긴급 정지 불가",
                 "⚠ 웹 밖 실기 연결 흔적 감지"):
        쓴줄 = [i for i, l in enumerate(줄) if 경고 in l and "assert" not in l]
        assert 쓴줄, f"{경고} 를 찾지 못했습니다"
        # 문구가 push 줄과 갈릴 수 있으니 그 줄과 바로 앞 줄까지 본다.
        둘레 = "\n".join(줄[max(0, 쓴줄[0] - 1):쓴줄[0] + 1])
        assert "warnings.push" in 둘레, f"{경고} 가 순환 큐에 들어가 있습니다"

    c = css()
    assert ".proc-warnings[hidden]{display:none}" in c


# ── 초기화 버튼 ─────────────────────────────────────────────────

def test_초기화는_명령_줄_맨_앞이고_긴급_정지에서_멀다():
    """되돌리는 것이라 긴급 정지 옆에 두면 급할 때 헛누른다."""
    h = html("index.html")
    order = ["btn-reset", "btn-bringup", "btn-node",
             "btn-start", "btn-stop", "btn-estop"]
    pos = [h.index(f'id="{i}"') for i in order]
    assert pos == sorted(pos), "초기화가 맨 앞, 긴급 정지가 맨 뒤"


def test_초기화는_순서를_스스로_정하지_않는다():
    """프로그램 이름을 프론트에 늘어놓으면 실습이 하나 늘 때 한쪽만 낡는다.
    서버의 `_RESET_ORDER` 하나가 정한다."""
    js = app_js()
    i = js.index('bind("btn-reset"')
    body = js[i:js.index("\n});", i)]
    assert "/api/proc/reset" in body
    for name in ("practice1", '"bringup"', '"node"'):
        assert name not in body, f"{name} 을 프론트가 알 필요가 없다"
    assert "procBusy" not in body, (
        "검사 중 정지 여부는 서버가 판단하고 안전 정지까지 한 요청에서 수행한다")
    assert "window.confirm" in body
