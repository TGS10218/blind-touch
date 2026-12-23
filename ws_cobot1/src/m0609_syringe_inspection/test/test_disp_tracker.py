#!/usr/bin/env python3
"""변위 축(`disp`) 추적 테스트 — 판정이 지표를 자르는 x 축. ROS 없이 돈다.

    cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q

여기서 잠그는 것은 두 가지다.

1. **끄면 예전과 정확히 같아야 한다.** `disp_read_hz = 0` 이 예전 동작과 조금이라도
   다르면, 켜고 끄는 것이 판정 경로를 두 벌로 만든다 (CLAUDE.md §2).
2. **걸려서 안 내려가는 동안 축이 앞서 나가지 않아야 한다.** 2026-08-26 실측
   결합불량은 6.4mm 만 내려갔는데 추정 축은 16.1mm 를 가리켰다 (+150%).
"""

import pytest

from m0609_syringe_inspection.descent import DispTracker


PRESS_SPEED = 20.0   # mm/s — yaml 기본값


# ── 1. 끄면 예전 그대로 ─────────────────────────────────────────────

def test_읽기가_없으면_정확히_시간_곱하기_속도다():
    """추정 경로와 실측 경로가 **같은 식**을 쓴다는 것을 못 박는다."""
    t = DispTracker(press_speed_mms=PRESS_SPEED)   # read_z 없음
    t.start(t0=0.0)
    for i in range(200):
        cur_t = i * 0.01
        assert t.update(cur_t) == pytest.approx(cur_t * PRESS_SPEED, abs=1e-9)
    assert t.source == "estimated"


def test_from_hz_0_은_읽지_않는다():
    """`disp_read_hz: 0.0` 이 '끔' 이라는 계약."""
    calls = []

    def read_z():
        calls.append(1)
        return 300.0

    t = DispTracker.from_hz(PRESS_SPEED, read_hz=0.0, read_z=read_z)
    t.start(t0=0.0)
    for i in range(100):
        t.update(i * 0.01)
    assert not calls, "꺼져 있는데 Z 를 읽었다"
    assert t.source == "estimated"


# ── 2. 켜면 실측 Z 를 따라간다 ──────────────────────────────────────

def _tracker_over(z_of_t, read_hz=20.0, start_z=300.0):
    """`z_of_t(t)` 로 움직이는 가상 로봇에 붙인 트래커."""
    state = {"t": 0.0}

    def read_z():
        return z_of_t(state["t"])

    tr = DispTracker.from_hz(PRESS_SPEED, read_hz=read_hz, read_z=read_z)
    tr.start(t0=0.0)
    return tr, state


def test_실제로_내려간_만큼을_돌려준다():
    # 절반 속도(10mm/s)로 내려가는 로봇 — 추정 축은 두 배로 앞서 나간다
    tr, state = _tracker_over(lambda t: 300.0 - 10.0 * t)
    disp = 0.0
    for i in range(300):
        state["t"] = i * 0.01
        disp = tr.update(state["t"])

    assert tr.source == "measured"
    assert disp == pytest.approx(10.0 * 2.99, abs=1.0)     # 실측 ≈ 30mm
    assert disp < 2.99 * PRESS_SPEED - 10.0                # 추정 ≈ 60mm 와는 확실히 다르다


def test_걸려서_안_내려가면_축도_멈춘다():
    """결합불량이 그 경우다 — 6.4mm 에서 멈췄는데 축은 16.1mm 를 가리켰다.

    읽기 사이는 공칭 속도로 이으므로 **주기 × 속도** 만큼은 앞서 나간다.
    그게 오차 상한이다 (20Hz · 20mm/s -> 1mm). 지금의 10~37mm 와 비교할 것.
    """
    def z_of_t(t):
        return 300.0 - 10.0 * min(t, 0.5)   # 0.5초(5mm)에서 걸려 멈춘다

    tr, state = _tracker_over(z_of_t, read_hz=20.0)
    disp = 0.0
    for i in range(300):
        state["t"] = i * 0.01
        disp = tr.update(state["t"])

    bound = 5.0 + (1.0 / 20.0) * PRESS_SPEED   # 실제 5mm + 읽기 주기 한 칸
    assert disp <= bound + 0.01, f"걸렸는데 축이 {disp:.2f}mm 까지 갔다 (상한 {bound:.2f})"


def test_축은_되감기지_않는다():
    """지표 창이 disp 로 자르므로 뒤로 가면 같은 구간을 두 번 본다."""
    # 눌렸다 튕겨 올라오는 로봇 (순응 제어에서 실제로 생긴다)
    def z_of_t(t):
        return 300.0 - (10.0 * t if t < 0.5 else 5.0 - 8.0 * (t - 0.5))

    tr, state = _tracker_over(z_of_t)
    prev = -1.0
    for i in range(200):
        state["t"] = i * 0.01
        cur = tr.update(state["t"])
        assert cur >= prev, f"축이 뒤로 갔다: {prev:.3f} -> {cur:.3f}"
        prev = cur


# ── 3. 못 읽어도 하강은 계속된다 ────────────────────────────────────

def test_시작_읽기_실패면_추정_축으로_돈다():
    """Z 를 못 읽는다고 가압을 멈추지는 않는다 — 축만 예전 것으로 돌아간다."""
    def read_z():
        raise RuntimeError("get_current_posx 타임아웃")

    tr = DispTracker.from_hz(PRESS_SPEED, read_hz=20.0, read_z=read_z)
    assert tr.start(t0=0.0) is False
    assert tr.source == "estimated"
    assert tr.update(1.0) == pytest.approx(PRESS_SPEED)
    assert tr.gave_up == "start_read_failed"


def test_한_번_튀는_것으로는_축을_바꾸지_않는다():
    """서비스가 한 번 타임아웃 났다고 판정 축을 통째로 갈면 재현이 안 된다."""
    state = {"t": 0.0, "calls": 0}

    def read_z():
        state["calls"] += 1
        if state["calls"] == 4:          # 네 번째 읽기만 실패한다
            raise RuntimeError("일시적 실패")
        return 300.0 - 10.0 * state["t"]

    tr = DispTracker.from_hz(PRESS_SPEED, read_hz=20.0, read_z=read_z)
    tr.start(t0=0.0)
    for i in range(100):
        state["t"] = i * 0.01
        tr.update(state["t"])

    assert tr.source == "measured", "한 번 실패로 추정 축으로 떨어졌다"
    assert tr.fail_count >= 1


def test_계속_못_읽으면_값이_튀지_않고_추정으로_이어진다():
    """물러설 때 disp 가 점프하면 그 자리에서 지표 창이 어긋난다."""
    state = {"t": 0.0, "alive": True}

    def read_z():
        if not state["alive"]:
            raise RuntimeError("죽음")
        return 300.0 - 10.0 * state["t"]

    tr = DispTracker.from_hz(PRESS_SPEED, read_hz=20.0, read_z=read_z)
    tr.start(t0=0.0)

    last = 0.0
    jumps = []
    for i in range(200):
        state["t"] = i * 0.01
        if state["t"] >= 0.5:
            state["alive"] = False
        cur = tr.update(state["t"])
        jumps.append(cur - last)
        last = cur

    assert tr.gave_up == "read_failed"
    # 한 샘플(10ms)에 공칭 속도로 갈 수 있는 거리 이상 튀지 않는다
    assert max(jumps) <= 0.01 * PRESS_SPEED + 1e-6, f"축이 {max(jumps):.3f}mm 점프했다"


def test_요약이_어느_축이었는지_남긴다():
    """곡선만 남고 축이 안 남으면 두 축의 곡선이 나중에 섞인다."""
    tr = DispTracker(press_speed_mms=PRESS_SPEED)
    tr.start()
    s = tr.summary()
    assert s["disp_source"] == "estimated"
    assert set(s) >= {"disp_source", "disp_reads", "disp_read_failures", "disp_gave_up"}
