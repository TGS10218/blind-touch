#!/usr/bin/env python3
"""마우스 텔레옵 계산부 테스트. ROS 없이 돈다.

    cd backend && .venv/bin/python -m pytest tests/test_teleop.py -v

체이스 스텝·클램프·수렴만 본다. 서비스 호출·데드맨 타이밍은 ROS 가
필요하므로 마스터 PC 에서 virtual 브링업으로 확인한다.
"""

import math

from app.teleop_math import (DEADBAND_MM, JOINT_LIMITS_DEG, RANGE_MM,
                             RANGE_Z_MM, STEP_DOWN_MM, STEP_MM, chase_step,
                             clamp_target, joint_limit_alert)


def _len(step):
    return math.sqrt(sum(v * v for v in step))


def test_clamp_target_cuts_to_range():
    assert clamp_target(1000, -1000) == (RANGE_MM, -RANGE_MM, 0.0)
    assert clamp_target(10.5, -3.2) == (10.5, -3.2, 0.0)


def test_clamp_z_is_much_tighter_than_xy():
    """Z 아래는 작업대·지그·주사기다. XY 와 같은 범위를 주면 안 된다."""
    assert RANGE_Z_MM < RANGE_MM
    assert clamp_target(0, 0, 1000)[2] == RANGE_Z_MM
    assert clamp_target(0, 0, -1000)[2] == -RANGE_Z_MM
    assert clamp_target(0, 0, 5.5)[2] == 5.5


def test_step_never_exceeds_step_mm():
    step = chase_step([0, 0, 0], [100, 0, 0])
    assert step is not None
    assert _len(step) <= STEP_MM + 1e-9


def test_step_heads_toward_target():
    dx, dy, dz = chase_step([10, -5, 0], [40, -45, 0])
    assert dx > 0 and dy < 0


def test_inside_deadband_returns_none():
    assert chase_step([0, 0, 0], [DEADBAND_MM / 2, 0, 0]) is None


def test_short_distance_goes_exactly_there():
    assert chase_step([0, 0, 0], [3.0, 4.0, 0.0]) == (3.0, 4.0, 0.0)


def test_2요소_입력도_받는다():
    """예전 호출부(XY 만)가 있어도 터지지 않아야 한다."""
    step = chase_step([0, 0], [10, 0])
    assert step is not None and len(step) == 3 and step[2] == 0.0


def test_z가_섞여도_스텝_길이를_지킨다():
    step = chase_step([0, 0, 0], [100, 100, 100])
    assert _len(step) <= STEP_MM + 1e-9


def test_내려가는_스텝은_더_짧게_자른다():
    """한 스텝이 끝나야 힘을 다시 본다 — 아래로 갈 때 길면 늦게 안다.
    베이스 기준 -Z 가 아래다 (조그 버튼은 TOOL 기준이라 반대)."""
    down = chase_step([0, 0, 0], [0, 0, -100])
    assert down is not None
    assert abs(down[2]) <= STEP_DOWN_MM + 1e-9, down
    # 올라가는 쪽은 평소 스텝 그대로
    up = chase_step([0, 0, 0], [0, 0, 100])
    assert abs(up[2]) > STEP_DOWN_MM
    assert _len(up) <= STEP_MM + 1e-9


def test_비스듬히_내려가도_수직성분이_제한된다():
    step = chase_step([0, 0, 0], [100, 0, -100])
    assert abs(step[2]) <= STEP_DOWN_MM + 1e-9, step


def test_chase_converges():
    """최신 목표를 향해 소스텝을 반복하면 데드밴드 안까지 간다."""
    cmd, target = [0.0, 0.0, 0.0], (57.3, -21.8, -12.4)
    for _ in range(400):
        step = chase_step(cmd, target)
        if step is None:
            break
        cmd = [cmd[i] + step[i] for i in range(3)]
    else:
        raise AssertionError("400 스텝 안에 수렴하지 않음")
    assert _len([target[i] - cmd[i] for i in range(3)]) <= DEADBAND_MM


# ── 관절 한계 가드 — 컨트롤러 보호 정지가 걸리기 전에 웹이 먼저 선다 ──

SAFE_J = [0.0, 10.0, 90.0, 0.0, 80.0, 0.0]


def test_joint_alert_none_when_safe():
    assert joint_limit_alert(SAFE_J) is None


def test_joint_alert_names_the_joint():
    j = list(SAFE_J)
    j[1] = 88.0                       # J2 한계 ±95°, 여유 10° 침범
    alert = joint_limit_alert(j)
    assert alert is not None and alert.startswith("J2")


def test_joint_alert_negative_side_too():
    j = list(SAFE_J)
    j[4] = -128.0                     # J5 한계 ±135°
    alert = joint_limit_alert(j)
    assert alert is not None and alert.startswith("J5")


def test_joint_alert_respects_custom_margin_and_limits():
    j = list(SAFE_J)
    j[1] = 80.0
    assert joint_limit_alert(j, JOINT_LIMITS_DEG, margin=5.0) is None
    assert joint_limit_alert(j, limits=(360, 82, 135, 360, 135, 360),
                             margin=5.0).startswith("J2")


def test_joint_alert_empty_is_none():
    """수신 없음(빈 목록)은 여기서 판단하지 않는다 — 신선도는 호출 쪽 몫."""
    assert joint_limit_alert(None) is None
    assert joint_limit_alert([]) is None
