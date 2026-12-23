#!/usr/bin/env python3
"""tmux 슈퍼바이저 테스트. tmux 가 없는 환경에서는 건너뛴다.

    cd backend && .venv/bin/python -m pytest tests/ -v

실제 브링업 대신 더미 명령을 등록해서 세션 수명·로그 캡처·단계 판정만 본다.
ros2 는 여기서 검증할 수 없다 — 그건 마스터 PC 에서 실기로 확인한다.
"""

import time

import pytest

from app.supervisor import OPERATOR_MAX, Supervisor, clean_operator

pytestmark = pytest.mark.skipif(
    not Supervisor.available(), reason="tmux 가 없습니다")


def make_sup(tmp_path, cmds, phases=(), modes=()):
    return Supervisor(log_dir=tmp_path, programs={
        "dummy": {"title": "더미", "cmd": lambda mode, params=None: list(cmds),
                  "modes": modes, "phases": phases},
    })


def wait_for(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


@pytest.fixture
def cleanup():
    sups = []
    yield sups
    for s in sups:
        if s._alive("dummy"):
            s._tmux("kill-session", "-t", "=" + s._session("dummy"))


def test_start_status_stop(tmp_path, cleanup):
    sup = make_sup(tmp_path, ["echo marker-online", "sleep 30"],
                   phases=(("ready", "marker-online"),))
    cleanup.append(sup)

    ok, msg = sup.start("dummy")
    assert ok, msg
    assert wait_for(lambda: sup._alive("dummy"))
    # 로그가 파일로 흘러나오고, 마커로 단계가 잡힌다
    assert wait_for(lambda: sup.status()["programs"]["dummy"]["phase"] == "ready")
    assert "marker-online" in sup.read_log("dummy")["text"]

    # 이미 실행 중이면 이중 기동 거부
    ok2, _ = sup.start("dummy")
    assert not ok2

    ok3, _ = sup.stop("dummy")
    assert ok3
    assert wait_for(lambda: not sup._alive("dummy"))
    assert sup.status()["programs"]["dummy"]["phase"] == "stopped"


def test_session_dies_when_command_ends(tmp_path, cleanup):
    sup = make_sup(tmp_path, ["echo done-quick"])
    cleanup.append(sup)
    ok, _ = sup.start("dummy")
    assert ok
    # 명령이 끝나면 세션도 사라진다 — "세션이 있다 = 돌고 있다"
    assert wait_for(lambda: not sup._alive("dummy"))
    assert "done-quick" in sup.read_log("dummy")["text"]


def test_real_mode_requires_operator(tmp_path, cleanup):
    sup = make_sup(tmp_path, ["sleep 30"], modes=("virtual", "real"))
    cleanup.append(sup)
    ok, msg = sup.start("dummy", mode="real", operator="")
    assert not ok and "조작자" in msg
    ok, msg = sup.start("dummy", mode="hover")
    assert not ok
    ok, msg = sup.start("dummy", mode="real", operator="임재범")
    assert ok, msg
    meta = sup.status()["programs"]["dummy"]
    assert meta["operator"] == "임재범" and meta["mode"] == "real"
    sup.stop("dummy")


def test_unknown_program(tmp_path):
    sup = make_sup(tmp_path, ["true"])
    ok, _ = sup.start("nope")
    assert not ok
    assert sup.read_log("nope") is None


def test_log_offset_tailing(tmp_path, cleanup):
    sup = make_sup(tmp_path, ["echo one", "sleep 1", "echo two", "sleep 30"])
    cleanup.append(sup)
    sup.start("dummy")
    assert wait_for(lambda: "one" in sup.read_log("dummy")["text"])
    first = sup.read_log("dummy")
    # offset 이후로는 새로 쌓인 것만 온다
    assert wait_for(lambda: "two" in sup.read_log("dummy", first["offset"])["text"], 8)
    sup.stop("dummy")


def test_watchdog_auto_stops_on_link_loss(tmp_path, monkeypatch):
    """real 브링업 중 로봇 연결이 연속 실패하면 자동 정지하고 사유를 남긴다.

    **링크 점검을 즉시 실패시킨다.** 예전에는 도달 불가 주소(TEST-NET)로
    진짜 ping 과 TCP 연결을 시켰는데, 한 바퀴가 ping 1초 + TCP 1.5초 +
    폴링 0.3초 ≈ 2.8초라 두 번 실패하는 데만 5.6초가 걸렸다. 거기에
    stop() 의 유예까지 붙으면 부하에 따라 20초 제한을 넘겨 **간헐적으로**
    깨졌다 (실제로 CI 아닌 로컬에서도 났다).

    네트워크가 어떻게 거절하느냐(무응답 vs 즉시 거부)에 따라 시간이
    달라지는 것도 문제였다. 여기서 검증할 것은 "연결이 끊기면 자동
    정지하는가" 이지 ping 이 몇 초 걸리는가가 아니다.

    link_poll 이 0.3 이 아니라 0.6 인 이유도 시간 때문이다. 0.3 이면
    워치독이 기동 0.6초 만에 정지를 거는데, 그때는 tmux 판이 아직 명령을
    시작하기 전이라 C-c 가 끊을 대상이 없다. 그러면 stop() 이 유예 8초를
    다 쓰고 kill-session 으로 끝나서 테스트 하나가 9초를 먹었다.
    (실제 운영에서도 기동 직후 정지를 누르면 같은 일이 일어난다 — 다만
    그때는 브링업이 아직 안 떴으니 강제 종료로 잃을 것이 없다.)
    """
    import app.supervisor as sup_mod

    # ping 만 없는 것처럼 만든다. shutil.which 를 통째로 막으면
    # Supervisor.available() 의 tmux 탐지까지 같이 죽는다.
    real_which = sup_mod.shutil.which
    monkeypatch.setattr(sup_mod.shutil, "which",
                        lambda name: None if name == "ping" else real_which(name))

    def _refuse(*a, **kw):
        raise OSError("링크 없음 (테스트)")

    monkeypatch.setattr(sup_mod.socket, "create_connection", _refuse)

    monkeypatch.setenv("ROBOT_HOST", "192.0.2.1")   # TEST-NET
    sup = Supervisor(log_dir=tmp_path, programs={
        "bringup": {"title": "더미 브링업", "cmd": lambda m, p=None: ["sleep 60"],
                    "modes": ("virtual", "real"), "phases": ()},
    }, link_poll=0.6, link_fails=2)
    try:
        ok, msg = sup.start("bringup", mode="real", operator="테스트")
        assert ok, msg
        assert wait_for(lambda: not sup._alive("bringup"), timeout=20)
        st = sup.status()["programs"]["bringup"]
        assert st["auto_stopped"], st
        assert "watchdog" in sup.read_log("bringup")["text"]
    finally:
        if sup._alive("bringup"):
            sup._tmux("kill-session", "-t", "=" + sup._session("bringup"))


# ── 조작자 이름이 단계 판정을 속이지 못하게 ────────────────────────────
#
# "준비 완료" 는 프로세스 생존이 아니라 로그의 성공 마커로 판정한다
# (remote-access.md §4-1). 그 마커를 조작자 이름으로 위조할 수 있으면,
# 브링업이 컨트롤러에 못 붙었는데도 화면은 초록불이 된다. 사람은 그걸 보고
# "붙었다" 고 판단하므로 위험하다.


def test_조작자_이름으로_단계_마커를_위조할_수_없다(tmp_path, cleanup):
    marker = "Connected to DRCF"
    sup = make_sup(tmp_path, ["sleep 30"],
                   phases=(("connected", marker),), modes=("virtual", "real"))
    cleanup.append(sup)

    ok, msg = sup.start("dummy", mode="real", operator=f"홍길동 {marker}")
    assert ok, msg
    assert wait_for(lambda: sup._alive("dummy"))
    # 이름은 로그에 남지만(감사용), 단계는 여전히 starting 이어야 한다.
    time.sleep(0.5)
    assert marker in sup.read_log("dummy")["text"]
    assert sup.status()["programs"]["dummy"]["phase"] == "starting"


def test_이름의_개행은_지운다(tmp_path, cleanup):
    """개행이 남으면 위조된 마커가 supervisor 줄 밖으로 빠져나간다."""
    marker = "Connected to DRCF"
    sup = make_sup(tmp_path, ["sleep 30"],
                   phases=(("connected", marker),), modes=("virtual", "real"))
    cleanup.append(sup)

    ok, msg = sup.start("dummy", mode="real", operator=f"홍길동\n{marker}")
    assert ok, msg
    assert wait_for(lambda: sup._alive("dummy"))
    time.sleep(0.5)
    assert sup.status()["programs"]["dummy"]["phase"] == "starting"


def test_이름_정리():
    assert clean_operator("  홍길동  ") == "홍길동"
    assert clean_operator("홍\n길\t동") == "홍 길 동"
    assert clean_operator("가" * 200) == "가" * OPERATOR_MAX
    assert clean_operator(None) == ""
    assert clean_operator("   ") == ""


def test_공백뿐인_이름은_실기_기동을_막는다(tmp_path):
    sup = make_sup(tmp_path, ["sleep 30"], modes=("virtual", "real"))
    ok, msg = sup.start("dummy", mode="real", operator="  \n ")
    assert not ok and "조작자 이름" in msg
