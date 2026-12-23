#!/usr/bin/env python3
"""안전 경로 회귀 테스트 — 2026-08-22 코드 리뷰 🔴 항목의 재발 방지.

가장 위험한 경로일수록 테스트가 없다는 역설이 리뷰 §2.8 의 지적이었다.
여기 있는 것들은 전부 **로봇도 ROS 도 없이** 확인할 수 있는 것만 골랐다.
rclpy 에 묶인 판단부(_teleop_abort_reason 등)는 소스를 읽어서 확인한다 —
test_stream.py 의 rt_topic 회귀와 같은 방식이다.
"""

import pathlib
import re
import subprocess

import pytest

from app.source import SyntheticSource

_REPO = pathlib.Path(__file__).resolve().parents[2]


def _code(path):
    """주석과 독스트링을 걷어낸 소스. 설명글이 검사에 걸리지 않게."""
    src = re.sub(r'"""[\s\S]*?"""', "", path.read_text())
    return "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("#"))


# ── §1.6 합성 모드에서 긴급 정지가 헛돌던 것 ──────────────────────────
def test_합성_소스의_긴급정지는_성공으로_보고하지_않는다():
    """move_stop 이 컨트롤러에 안 나갔는데 ok=True 면 조작자가 세워졌다고 믿는다.

    실기 브링업이 떠 있는데 백엔드가 (소싱 실수로) 합성으로 떨어진 상태가
    실제 위험 구간이다 — 08/21 사고의 사촌.
    """
    ok, msg = SyntheticSource().estop()
    assert ok is False, "합성 모드 긴급 정지가 성공으로 보고된다"
    assert "E-Stop" in msg, "무엇을 해야 하는지(물리 E-Stop) 가 메시지에 없다"


def test_ROS_미연결이면_실기_기동을_막는다():
    """mode != 'ros' 면 웹 긴급 정지가 없는 것과 같다 — 실기 기동을 거부한다."""
    pytest.importorskip("fastapi")
    pytest.importorskip("dotenv")
    from app import main as appmain

    assert appmain.mode != "ros", "이 테스트는 ROS 없이 도는 것을 전제한다"
    blocked = appmain._no_software_estop()
    assert blocked and "긴급 정지" in blocked


# ── §1.10 start/stop 이 이벤트 루프를 얼리던 것 ───────────────────────
def test_start_stop_이_이벤트_루프에서_직접_돌지_않는다():
    """ROS 모드에서 source.start() 는 wait_for_service(3초)+폴링 3초가 된다.

    async 핸들러에서 직접 부르면 그동안 /api/estop 요청조차 디스패치되지
    못한다. 다른 로봇 명령은 전부 to_thread 인데 이 둘만 예외였다.
    """
    main_src = _code(_REPO / "backend" / "app" / "main.py")
    lifecycle_src = _code(
        _REPO / "backend" / "app" / "inspection_lifecycle.py")
    assert "source.start()" not in main_src, (
        "main.py 가 source.start() 를 직접 부른다 (to_thread 필요)")
    assert "source.stop()" not in main_src, (
        "main.py 가 stop 오케스트레이션을 다시 소유한다")
    assert "asyncio.to_thread(source.start)" in main_src
    assert "source.stop()" not in lifecycle_src, (
        "lifecycle 서비스가 source.stop() 을 이벤트 루프에서 직접 부른다")
    assert "asyncio.to_thread(source.stop)" in lifecycle_src


# ── §1.8 힘이 없으면 접촉 가드가 조용히 사라지던 것 ───────────────────
def test_외력_신선도로_텔레옵_가드를_건다():
    """`if f and ...` 는 힘이 없으면 그냥 거짓이 된다 — 가드가 사라진 줄 모른다."""
    src = (_REPO / "backend" / "app" / "ros_bridge.py").read_text()
    assert "def force_stale_reason" in src
    assert src.count("self.force_stale_reason()") >= 2, \
        "시작(teleop_start)과 세션 중(_teleop_abort_reason) 둘 다에서 봐야 한다"
    assert "TELEOP_FORCE_STALE_S" in src

    # 타임스탬프 없는 캐시로 안전 판단을 하던 것이 여러 가드의 공통 뿌리였다.
    srcp = (_REPO / "backend" / "app" / "source.py").read_text()
    assert "latest_force_at" in srcp, "외력 수신 시각을 남기지 않는다"


# ── §1.3 · §1.4 텔레옵 프론트 ─────────────────────────────────────────
def test_mousemove_가_휠_Z_목표를_지우지_않는다():
    """tpEvtMm 은 [x, y] 두 개다. 통째로 대입하면 휠로 넣은 Z 가 사라진다."""
    js = (_REPO / "frontend" / "public" / "app.js").read_text()
    assert "tpTarget = tpEvtMm(e);" not in js, \
        "mousemove 가 목표 배열을 통째로 교체한다 (Z 유실)"
    assert "tpTarget = [x, y, tpTarget[2] || 0];" in js


def test_시작_응답_대기_중_mouseup_을_놓치지_않는다():
    """짧게 클릭했다 떼면 응답이 늦게 와서 세션이 뒤늦게 켜지던 문제."""
    js = (_REPO / "frontend" / "public" / "app.js").read_text()
    assert "tpPressed" in js and "tpStarting" in js
    assert "if (!tpPressed) {" in js, "응답 후 버튼이 아직 눌려 있는지 확인하지 않는다"


# ── §1.5 스크립트가 set -u 아래 소싱에서 즉사하던 것 ──────────────────
def test_소싱_헬퍼가_set_u_아래에서_살아남는다(tmp_path):
    """colcon setup.bash 는 미정의 변수를 참조한다 — 그대로 source 하면 즉사."""
    fake = tmp_path / "setup.bash"
    fake.write_text("echo \"[$COLCON_TRACE]\"\n")     # 미정의 변수 참조
    helper = _REPO / "scripts" / "ros_source.sh"
    r = subprocess.run(
        ["bash", "-c", f'set -euo pipefail; source "{helper}"; '
                       f'ros_source "{fake}"; echo DONE'],
        capture_output=True, text=True)
    assert r.returncode == 0 and "DONE" in r.stdout, r.stderr


def test_스크립트들이_setup_bash_를_직접_소싱하지_않는다():
    for name in ("run_replay.sh", "session_check.sh", "run_web.sh"):
        src = (_REPO / "scripts" / name).read_text()
        assert "\nsource install/setup.bash" not in src, \
            f"{name} 이 set -u 아래에서 그대로 소싱한다"
        assert "ros_source" in src, f"{name} 이 공용 소싱 헬퍼를 안 쓴다"


# ── §1.9 인증 없는 로봇 제어 API 가 0.0.0.0 에 바인딩되던 것 ───────────
def test_기본_바인딩이_전체_인터페이스가_아니다():
    src = (_REPO / "scripts" / "run_web.sh").read_text()
    assert '"${HOST:-0.0.0.0}"' not in src, "기본 바인딩이 0.0.0.0 이다"
    assert "tailscale ip -4" in src, "tailnet 주소로 좁히지 않는다"
    env = (_REPO / "backend" / ".env.example").read_text()
    assert "\nHOST=0.0.0.0" not in env, ".env.example 이 0.0.0.0 을 권한다"


# ── §1.7 Ctrl+C 하면 압입이 지속되던 것 ───────────────────────────────
def test_실습_패키지가_힘_순응_해제를_finally_로_지킨다():
    """Ctrl+C 는 이 프로그램의 공식 정지 수단이고, 웹 실습 정지도 C-c 를 보낸다."""
    pkg = _REPO / "ws_cobot1" / "src" / "m0609_picknplace" / "m0609_picknplace"
    task = (pkg / "dsr_task.py").read_text()
    assert "def release_ctrl" in task
    assert task.count("finally:") >= 3, "detacting·pick·place 셋 다 보호해야 한다"
    for name in ("picknplace.py", "picknplace_rel.py", "picknplace_round.py"):
        assert "ops.release_ctrl()" in (pkg / name).read_text(), \
            f"{name} 의 main finally 에 복구 경로가 없다"


# ── §1.1 · §1.2 검사 노드 ─────────────────────────────────────────────
def test_검사_노드가_사이클_사이에_rt_캐시를_비운다():
    """안 비우면 지난 검사의 가압 종료 힘(~8N)으로 즉시 접촉이 선언된다."""
    node = (_REPO / "ws_cobot1" / "src" / "syringe_inspection"
            / "syringe_inspection" / "inspection_node.py").read_text()
    assert "def _rt_clear" in node and "self._rt_clear()" in node
    # 영점(Tare) — contract 는 delta_fz_n 을 영점 대비로 정의한다
    assert "def _tare" in node and "def delta_fz" in node
    assert "abs(self._force_z) >= CONTACT_N" not in node, \
        "원시 |Fz| 를 임계치와 그대로 비교한다 (영점 미반영)"


# ── 웹 화면 — 검사 화면에서 팔이 움직이면 안 된다 ────────────────────
def test_키보드_조그는_운전_패널이_보일_때만_먹는다():
    """로봇 상태 표시가 검사 화면에도 생기면서 `showTelemetry` 에서
    `opsHidden()` 가드를 걷어냈다. 조그 쪽 가드까지 같이 지워지면
    **검사 화면에서 화살표만 눌러도 팔이 간다.**

    검사 화면에는 `#ops` 가 없어서 `opsHidden()` 이 항상 참이고, 그게
    이 가드가 남아 있어야 하는 이유다.
    """
    js = (_REPO / "frontend" / "public" / "app.js").read_text()
    assert "if (!jog || e.repeat || motionBusy || opsHidden()) return;" in js, \
        "키보드 조그의 운전 패널 가드가 사라졌다"
    assert "if (!t || opsHidden()) return;" not in js, \
        "텔레메트리가 아직 운전 패널에 묶여 있다 (검사 화면에서 로봇 상태가 안 돈다)"
