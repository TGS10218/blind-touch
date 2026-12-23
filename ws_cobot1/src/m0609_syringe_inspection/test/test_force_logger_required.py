#!/usr/bin/env python3
"""외력 로거 없이 가압에 들어가지 않는지.

    cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q

2026-08-27 실기에서 브링업 없이 검사 노드만 떠 있었습니다.

    [ERROR] get_tool_force 서비스 응답 없음.
    [WARN]  외력 로거 서비스 연결 시간 초과. (모의 센싱으로 대체될 수 있습니다)

그러면 `set_force_logger` 가 안 불려 `self.force_logger` 가 None 으로 남습니다.
그 상태로 가압에 들어가면 힘 읽기가 전부 `(0.0, 0.0, 0.0)` 으로 떨어져
**`dfz` 가 항상 0** 이 됩니다 — `force_limit_z`(30N) 제동이 한 번도 안 걸리고
15초 타임아웃만 남습니다. 판정 지표도 전부 0 이라 결과가 통째로 가짜입니다.

하강 루프의 신선도 가드가 `if self.force_logger and ...` 로 시작해서
**로거가 있을 때만** 돌았던 것이 사각지대였습니다.

`rclpy` 를 import 하지 않습니다 — ROS 를 소싱하지 않은 CI 에서도 돌아야
합니다. `inspection_node` 는 rclpy 에 의존하므로 소스를 읽어서 확인합니다
(`test_stop_z_unmeasured.py` 와 같은 방식).
"""

import pathlib
import re

SRC = (pathlib.Path(__file__).resolve().parents[1]
       / "m0609_syringe_inspection" / "inspection_node.py")


def source():
    return SRC.read_text(encoding="utf-8")


def test_로거가_없으면_검사를_시작하지_않는다():
    """`_on_start` 가 거절해야 한다. 여기서 끊으면 웹 헤더에 이유가 뜬다."""
    s = source()
    i = s.index("def _on_start")
    body = s[i:s.index("\n    def ", i + 10)]
    assert "_attach_force_logger()" in body, (
        "거절하기 전에 한 번 더 붙어봐야 한다 — 안 그러면 빠져나올 길이 없다")
    assert "self.dry_run" in body, "dry_run 은 하드웨어 없이 도는 모드라 예외다"
    assert "response.success = False" in body


def test_기동_때_못_붙은_로거를_버리지_않는다():
    """브링업보다 검사 노드가 먼저 뜨면 `get_tool_force` 가 아직 없다.

    예전에는 그러면 **영영 None** 이라 노드를 다시 띄우는 수밖에 없었다.
    화면에는 "브링업 ON · 검사 노드 ON · 로봇 연결됨" 인데 검사만 거절당하는,
    빠져나올 길이 없는 상태가 된다. 객체를 들고 있다가 시작 때 다시 붙는다.
    """
    s = source()
    assert "set_pending_force_logger" in s
    i = s.index("def _attach_force_logger")
    body = s[i:s.index("\n    def ", i + 10)]
    assert "wait_for_services" in body and "start_streaming" in body
    assert "self.set_force_logger(lg)" in body


def test_재연결_대기가_웹_타임아웃보다_짧다():
    """`/inspection/start` 콜백 안에서 돈다. 웹은 3초에 포기하므로
    (`backend/app/ros_bridge.py` 의 `call(timeout=3.0)`) 그보다 짧아야
    거절 문구가 화면까지 간다."""
    line = next(l for l in source().split("\n")
                if l.lstrip().startswith("def _attach_force_logger"))
    assert "timeout_sec: float = 2.0" in line, f"기본 2초여야 한다: {line.strip()}"


def test_신선도_가드가_로거_없음도_잡는다():
    """`and` 로 시작하면 로거가 없을 때 가드가 통째로 건너뛰어진다."""
    s = source()
    stale = re.findall(r"force_age\(\) > self\.force_stale_s", s)
    assert stale, "신선도 가드가 사라졌습니다"
    # 각 가드가 `is None` 과 짝지어 있어야 한다
    assert not re.search(
        r"if self\.force_logger and self\.force_logger\.force_age\(\)", s), (
        "`and` 형태가 남아 있습니다 — 로거가 없으면 이 가드가 안 돕니다")
    assert s.count("self.force_logger is None\n") >= len(stale), (
        "신선도 가드마다 `is None` 이 짝지어 있어야 합니다")


def test_가드_안에서_없는_로거를_부르지_않는다():
    """가드를 넓히면 그 안에서 None 을 역참조할 수 있다.

    `force_age` 가드가 걸린 뒤 `self.force_logger.call_move_stop()` 을 그냥
    부르면, **로거가 없어서 여기 온 경우** AttributeError 로 죽는다.
    """
    lines = source().split("\n")
    for i, ln in enumerate(lines):
        if "self.force_logger is None" not in ln:
            continue
        indent = len(ln) - len(ln.lstrip())
        for j in range(i + 2, min(i + 20, len(lines))):
            cur = lines[j]
            if cur.strip() and (len(cur) - len(cur.lstrip())) <= indent:
                break
            call = cur.strip()
            if call.startswith("self.force_logger."):
                # 바로 위에서 존재를 확인했어야 한다
                guard = lines[j - 1].strip()
                assert guard == "if self.force_logger:", (
                    f"{j + 1}번째 줄 `{call}` 앞에 존재 확인이 없습니다")


def test_힘을_못_읽으면_0으로_때우는_자리가_남아_있다():
    """이 기본값 자체는 남겨둔다 — dry_run 과 초기화 경로가 쓴다.

    다만 **그 값으로 가압까지 가면 안 된다.** 위 두 테스트가 그 길을 막는다.
    이 테스트는 기본값이 사라지면 위 설명이 낡았다는 신호로 남긴다.
    """
    assert "else (0.0, 0.0, 0.0)" in source()
