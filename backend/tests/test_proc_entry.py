#!/usr/bin/env python3
"""운전 패널이 "지금 무엇이 돌고 있나" 를 한 줄로 띄우는 데 쓰는 진입점.

    cd backend && python3 -m pytest tests/test_proc_entry.py -q

tmux 가 없어도 돈다 — `_entry` 는 cmd 문자열만 본다. 그래서 test_supervisor.py
(tmux 없으면 통째로 skip)가 아니라 여기 둔다.

여기서 지키는 것: **모르면 비운다.** 화면은 이 값이 없으면 줄을 안 띄운다.
없는 것을 지어내면 조작자가 "저게 돌고 있구나" 로 읽는다.
"""

from app.supervisor import Supervisor


def sup(tmp_path, cmds, modes=()):
    return Supervisor(log_dir=tmp_path, programs={
        "p": {"title": "t", "cmd": lambda mode, params=None: list(cmds),
              "modes": modes, "phases": ()},
    })


def entry(tmp_path, cmds, modes=()):
    return sup(tmp_path, cmds, modes).status()["programs"]["p"]["entry"]


def test_launch_파일을_뽑는다(tmp_path):
    assert entry(tmp_path, [
        "source /opt/ros/jazzy/setup.bash",
        "ros2 launch m0609_syringe_inspection inspection.launch.py",
    ]) == "inspection.launch.py"


def test_launch_py_가_통째로_나온다(tmp_path):
    """`launch.py` 만 잘려 나오면 어느 패키지인지 알 수 없다.

    `[\\w.-]+` 가 점을 먹어서, `.launch.py` 를 먼저 보지 않으면 이렇게 된다.
    """
    got = entry(tmp_path, ["ros2 launch pkg bringup.launch.py"])
    assert got == "bringup.launch.py"
    assert got != "launch.py"


def test_ros2_run_은_실행파일_이름으로_떨어진다(tmp_path):
    """entry_points 로 등록된 이름이라 파일명이 명령줄에 없다.

    setup.py 를 되짚어 `picknplace.py` 라고 **지어내지 않는다** — 등록 이름과
    파일명이 다를 수 있고, 화면은 이 값을 사실로 보여준다.
    """
    assert entry(tmp_path, [
        "source /x/setup.bash",
        "ros2 run m0609_picknplace picknplace_round --ros-args -p speed:=20",
    ]) == "picknplace_round"


def test_py_가_먼저면_그게_이긴다(tmp_path):
    """launch 줄이 run 줄보다 먼저 나오면 launch 를 쓴다."""
    assert entry(tmp_path, [
        "ros2 launch pkg a.launch.py",
        "ros2 run pkg b",
    ]) == "a.launch.py"


def test_뽑을_게_없으면_None(tmp_path):
    assert entry(tmp_path, ["source /x/setup.bash", "echo hi"]) is None


def test_cmd_가_터져도_None_으로_넘어간다(tmp_path):
    """여기서 예외가 새면 /api/proc 이 500 이 되고 운전 패널이 통째로 안 뜬다."""
    s = Supervisor(log_dir=tmp_path, programs={
        "p": {"title": "t", "phases": (), "modes": (),
              "cmd": lambda mode, params=None: (_ for _ in ()).throw(RuntimeError("boom"))},
    })
    assert s.status()["programs"]["p"]["entry"] is None


def test_모드가_있으면_첫_모드로_부른다(tmp_path):
    """브링업은 (virtual, real) 을 받는다. 모드 없이 부르면 터지는 cmd 도 있다."""
    seen = []

    def cmd(mode, params=None):
        seen.append(mode)
        return [f"ros2 launch pkg {mode}.launch.py"]

    s = Supervisor(log_dir=tmp_path, programs={
        "p": {"title": "t", "cmd": cmd, "modes": ("virtual", "real"), "phases": ()},
    })
    assert s.status()["programs"]["p"]["entry"] == "virtual.launch.py"
    assert seen[0] == "virtual"


def test_기본_프로그램들의_진입점(tmp_path):
    """실제로 화면에 뜨는 값이다. 바뀌면 이 테스트가 먼저 깨져야 한다."""
    progs = Supervisor(log_dir=tmp_path).status()["programs"]
    assert progs["node"]["entry"] == "inspection.launch.py"
    assert progs["bringup"]["entry"] == "bringup.launch.py"
    assert progs["practice3"]["entry"] == "picknplace_round"
