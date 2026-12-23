#!/usr/bin/env python3
"""`execute_z_motion_sequence` 가 판정에 넘기는 값이 맞는지 — 하강 루프 자체를 돌린다.

ae2746a 의 결함 다섯 개가 전부 이 함수 안에 있었다. 그래서 가짜 로봇으로 실제로
루프를 돌리고, **판정 함수에 무엇이 들어갔는지**를 본다. 로봇도 ROS 통신도 없다.
"""

import types

import pytest

from m0609_force_log_test import force_publisher_logger as fpl
from m0609_force_log_test import inspection_bridge as bridge


# 하강 시작점은 검사 노드와 같은 슬롯 상공이어야 한다 (1행 1열).
# 값을 여기 박지 않고 poses.yaml 에서 푼다 — 재티칭하면 테스트도 같이 따라간다.
SLOT_POSE = bridge.inspect_slot_pose(fpl.INSPECT_SLOT_IDX)
APPROACH_Z = SLOT_POSE[2]


# ── 가짜들 ──────────────────────────────────────────────────────────
class FakeClock:
    """time 모듈 대역. sleep 이 시계를 앞으로 돌린다 (테스트가 실시간을 안 쓴다)."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def sleep(self, sec):
        self.now += max(0.0, float(sec))


class FakeLog:
    def __init__(self):
        self.records = []

    def _add(self, level, msg):
        self.records.append((level, str(msg)))

    def info(self, m):
        self._add("info", m)

    def warn(self, m):
        self._add("warn", m)

    def error(self, m):
        self._add("error", m)

    def text(self):
        return "\n".join(m for _lvl, m in self.records)


class FakeNode:
    def __init__(self):
        self._log = FakeLog()

    def get_logger(self):
        return self._log


class FakeDsr:
    """가압 하강을 흉내내는 컨트롤러.

    **이동에 시간이 걸린다.** movel 도 감속도 즉시 끝나지 않는다. 즉시 끝나는
    것으로 흉내내면 "도달/정지 완료를 안 기다리는" 결함을 테스트가 못 잡는다.
    """

    DR_BASE = 0
    DR_MV_MOD_REL = 1
    DR_STATE_IDLE = 0
    DR_STATE_MOVING = 1

    HOME_Z = 400.0

    def __init__(self, clock, approach_error_mm=0.0, idle_after=None,
                 decel_mm=0.0, decel_time=0.15, move_time=0.4):
        self.clock = clock
        self.z = self.HOME_Z
        # movel 이 명령 좌표에서 이만큼 어긋난 곳에 선다 (도달 실패를 흉내낸다)
        self.approach_error_mm = approach_error_mm
        self.move_time = move_time
        self.idle_after = idle_after      # 이 시각(하강 시작 후 초)부터 IDLE
        # 감속은 시간이 걸린다. move_stop 요청 뒤 decel_time 동안 decel_mm 를
        # 더 내려간 다음에야 IDLE 이 된다.
        self.decel_mm = decel_mm
        self.decel_time = decel_time

        self._move = None                 # 진행 중인 movel
        self.descending = False
        self.t0 = None                    # amovel 시작 시각
        self.descend_from_z = None
        self.stopped_at = None            # move_stop 을 요청한 시각 (하강 시작 후 초)
        self.calls = []
        self.z_reads = []                 # get_current_posx 가 돌려준 Z 들
        self.movel_targets = []           # movel 로 명령한 좌표들 (접근, 복귀)
        self.digital_out = {}             # 그리퍼 DO 현재값
        self.do_history = []              # (pin, value) 순서
        #: 수평 이동이 끝나기 전에 하강이 나갔나. 실기에서는 두 모션이 블렌딩되어
        #: **대각선으로 슬롯에 꽂힌다** (inspection_node 주석의 그 사고다).
        self.blended = False

    # -- 설정류 (기록만) --
    def set_velx(self, *a, **k): self.calls.append("set_velx")
    def set_accx(self, *a, **k): self.calls.append("set_accx")
    def set_velj(self, *a, **k): self.calls.append("set_velj")
    def set_accj(self, *a, **k): self.calls.append("set_accj")
    def set_tool(self, *a, **k): self.calls.append("set_tool")
    def set_tcp(self, *a, **k): self.calls.append("set_tcp")
    def task_compliance_ctrl(self, *a, **k): self.calls.append("compliance_on")
    def set_stiffnessx(self, *a, **k): self.calls.append("stiffness")
    def release_compliance_ctrl(self, *a, **k): self.calls.append("compliance_off")
    def movej(self, *a, **k): self.calls.append("movej")

    def set_digital_output(self, pin, value):
        self.calls.append("set_digital_output")
        self.digital_out[int(pin)] = int(value)
        self.do_history.append((int(pin), int(value)))

    # -- 이동 --
    def movel(self, target, **k):
        self.calls.append("movel")
        self.movel_targets.append(list(target))
        self._settle()
        self.descending = False           # 하강은 끝났다
        now = self.clock.time()
        self._move = {
            "from_z": self.current_z(),
            "to_z": float(target[2]) + self.approach_error_mm,
            "t_start": now,
            "t_end": now + self.move_time,
        }

    def amovel(self, *a, **k):
        self.calls.append("amovel")
        self._settle()
        if self._move:
            self.blended = True
        self.descend_from_z = self.current_z()
        self.descending = True
        self.t0 = self.clock.time()

    def _settle(self):
        if self._move and self.clock.time() >= self._move["t_end"]:
            self.z = self._move["to_z"]
            self._move = None

    def _elapsed(self):
        return 0.0 if self.t0 is None else self.clock.time() - self.t0

    def current_z(self):
        self._settle()
        if self._move:
            m = self._move
            span = m["t_end"] - m["t_start"]
            frac = 1.0 if span <= 0 else min(
                1.0, max(0.0, (self.clock.time() - m["t_start"]) / span))
            return m["from_z"] + (m["to_z"] - m["from_z"]) * frac
        if self.descending and self.descend_from_z is not None:
            e = self._elapsed()
            if self.stopped_at is None:
                travel = fpl.PRESS_SPEED * e
            else:
                # 정지 요청 시점까지의 주행 + 감속 구간을 진행률만큼
                if self.decel_time > 0:
                    frac = min(1.0, max(0.0, (e - self.stopped_at) / self.decel_time))
                else:
                    frac = 1.0
                travel = fpl.PRESS_SPEED * self.stopped_at + self.decel_mm * frac
            return self.descend_from_z - travel
        return self.z

    def get_current_posx(self, ref=None):
        self.calls.append("get_current_posx")
        z = self.current_z()
        self.z_reads.append(z)
        return [400.0, -118.0, z, 0.0, 180.0, 0.0], 0

    def check_motion(self):
        self.calls.append("check_motion")
        self._settle()
        if self._move:
            return self.DR_STATE_MOVING
        if not self.descending:
            return self.DR_STATE_IDLE
        if self.stopped_at is not None:
            # 감속이 끝나기 전에는 아직 MOVING 이다
            if self._elapsed() >= self.stopped_at + self.decel_time:
                return self.DR_STATE_IDLE
            return self.DR_STATE_MOVING
        if self.idle_after is not None and self._elapsed() >= self.idle_after:
            return self.DR_STATE_IDLE
        return self.DR_STATE_MOVING

    def do_stop(self):
        if self.stopped_at is None and self.descending:
            self.stopped_at = self._elapsed()


class FakeLogger:
    """ContinuousForcePublisherLogger 대역. 힘 곡선과 신선도를 시나리오로 준다."""

    def __init__(self, clock, dsr, fz0=-3.0, contact_at=5.0, stale_at=None):
        self.clock = clock
        self.dsr = dsr
        self.fz0 = fz0
        self.contact_at = contact_at    # 하강 시작 후 이 시각부터 힘이 오른다
        self.stale_at = stale_at        # 이 시각부터 외력 수신이 끊긴 것으로 본다
        self.csv_filename = None
        self.stop_z_posx = None
        self.recording = False
        self.stopped = False

    def start_recording(self, run_index=1):
        self.recording = True
        self.csv_filename = f"{self.out_dir}/tool_force_DR_TOOL_20260826_120000_run{run_index:02d}.csv"

    def wait_for_force(self, timeout_sec=2.0):
        return True

    def force_age(self):
        t = self.dsr._elapsed()
        if self.stale_at is not None and t >= self.stale_at:
            return fpl.FORCE_STALE_S + 1.0
        return 0.0

    def get_latest_force(self):
        t = self.dsr._elapsed()
        # 접촉 전에는 영점 근처, 접촉 후에는 30N/s 로 상승
        dfz = 0.0 if t < self.contact_at else (t - self.contact_at) * 30.0
        fz = self.fz0 - dfz
        return (0.0, 0.0, fz, abs(fz), 0.0, 0.0, 0.0, 0.0)

    def call_move_stop(self, stop_mode=1):
        self.dsr.do_stop()
        self.stopped = True
        return True

    def set_stop_z_posx(self, z):
        self.stop_z_posx = float(z)

    def stop_recording(self, stop_z_posx=None):
        self.recording = False


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """가짜 시계·로봇·로거를 물리고, bridge.judge 로 들어간 인자를 기록한다."""
    clock = FakeClock()
    monkeypatch.setattr(fpl, "time", clock)
    # 실제 ROS 컨텍스트 없이 감시 루프를 돌린다. rclpy.init() 을 안 하면
    # rclpy.ok() 가 False 라 `while rclpy.ok():` 가 한 바퀴도 돌지 않는다.
    monkeypatch.setattr(fpl, "rclpy", types.SimpleNamespace(ok=lambda: True))

    calls = []
    real_judge = bridge.judge

    def spy_judge(samples, stop_z, limits=None):
        calls.append({"samples": list(samples), "stop_z": stop_z})
        return real_judge(samples, stop_z, limits)

    monkeypatch.setattr(fpl.bridge, "judge", spy_judge)

    def build(**kw):
        dsr = FakeDsr(clock, **{k: v for k, v in kw.items()
                                if k in ("approach_error_mm", "idle_after", "decel_mm",
                                 "decel_time", "move_time")})
        logger = FakeLogger(clock, dsr, **{k: v for k, v in kw.items()
                                           if k in ("contact_at", "stale_at")})
        logger.out_dir = str(tmp_path)
        node = FakeNode()
        return node, dsr, logger

    build.clock = clock
    build.judge_calls = calls
    return build


def run_sequence(node, dsr, logger, run_index=1):
    fpl.execute_z_motion_sequence(
        robot_node=node,
        dsr=dsr,
        posx=lambda *a: list(a),
        logger=logger,
        run_index=run_index,
    )


# ── 1. stop_z 는 상대 변위로 넘어가야 한다 ────────────────────────────
def test_judgment_receives_relative_stop_z(rig):
    """절대 base Z 가 아니라 `stop_z_abs - start_z_abs` 가 들어가야 한다."""
    node, dsr, logger = rig(contact_at=4.65, idle_after=None)
    run_sequence(node, dsr, logger)

    assert len(rig.judge_calls) == 1, "판정이 정확히 한 번 불려야 한다"
    stop_z = rig.judge_calls[0]["stop_z"]

    # 접촉이 5.5초 -> 약 110mm 하강. 상대값이므로 음수여야 한다.
    assert stop_z < 0, f"stop_z 가 절대 좌표로 넘어갔다: {stop_z}"
    assert stop_z == pytest.approx(dsr.z_reads[-1] - APPROACH_Z, abs=1e-6)
    assert -120.0 < stop_z < -100.0


def test_judgment_stop_z_would_have_been_absolute_before(rig):
    """회귀 방지 — 넘어간 값이 절대 Z(양수, 200mm 대)면 안 된다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)
    assert rig.judge_calls[0]["stop_z"] < 0


# ── 2. 감속이 끝난 뒤에 도달점을 읽어야 한다 ──────────────────────────
def test_waits_for_motion_idle_before_reading_stop_z(rig):
    """move_stop 직후의 좌표를 읽으면 실제보다 얕게 기록된다.

    가짜 로봇은 move_stop 후 3mm 를 더 내려간다(감속). 그 3mm 를 반영한 값이
    판정에 들어가야 한다 — 즉 정지 요청 시점의 Z 가 아니어야 한다.
    """
    node, dsr, logger = rig(contact_at=4.65, decel_mm=3.0, decel_time=0.15)
    run_sequence(node, dsr, logger)

    stop_z = rig.judge_calls[0]["stop_z"]
    z_at_request = -fpl.PRESS_SPEED * dsr.stopped_at        # 감속을 무시했을 때의 상대값
    assert stop_z < z_at_request - 2.9, (
        f"감속 3mm 가 빠져 실제보다 얕게 기록됐다 (읽은 값 {stop_z:.3f}, "
        f"정지 요청 시점 {z_at_request:.3f})"
    )
    assert stop_z == pytest.approx(z_at_request - 3.0, abs=1e-6)

    # 도달점 Posx 를 읽기 전에 check_motion 으로 정지를 확인했어야 한다
    idx_posx = [i for i, c in enumerate(dsr.calls) if c == "get_current_posx"]
    idx_check = [i for i, c in enumerate(dsr.calls) if c == "check_motion"]
    assert len(idx_posx) >= 2, "시작 Z 와 도달 Z 를 각각 읽어야 한다"
    assert any(i < idx_posx[-1] for i in idx_check)


def test_captures_start_z_before_descending(rig):
    """하강 **전에** 시작 절대 Z 를 읽어야 상대 변위를 만들 수 있다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    assert dsr.calls.index("get_current_posx") < dsr.calls.index("amovel")
    assert "하강 시작 높이" in node.get_logger().text()


# ── 3. 힘을 못 본 Run 은 판정하지 않는다 ──────────────────────────────
def test_stale_force_aborts_without_judging(rig):
    """외력 수신이 끊기면 |ΔFz| 가 상수가 된다 — 그 데이터로 판정하면 거짓이다."""
    node, dsr, logger = rig(contact_at=99.0, stale_at=1.0)
    run_sequence(node, dsr, logger)

    assert rig.judge_calls == [], "끊긴 데이터로 판정했다"
    assert logger.stopped, "정지 요청을 보내지 않았다"
    text = node.get_logger().text()
    assert "외력 수신 끊김" in text
    assert "판정하지 않습니다" in text


# ── 4. 타임아웃 안전장치 ─────────────────────────────────────────────
def test_descent_times_out_without_judging(rig, monkeypatch):
    """컨트롤러가 BUSY 에 빠져 IDLE 을 안 주고 힘도 안 오르면 루프가 끝나야 한다."""
    monkeypatch.setattr(fpl, "DESCENT_TIMEOUT_S", 2.0)
    node, dsr, logger = rig(contact_at=99.0, idle_after=None)
    run_sequence(node, dsr, logger)

    assert logger.stopped, "타임아웃인데 정지 요청을 안 보냈다"
    assert rig.judge_calls == [], "타임아웃 Run 을 판정했다"
    assert "타임아웃" in node.get_logger().text()
    # 무한 루프였다면 여기까지 오지 못한다. 타임아웃 직후에 멈춰야 한다.
    assert dsr.stopped_at == pytest.approx(2.0, abs=0.05)


# ── 5. 곡선 CSV — 판정에 쓴 그 곡선이 저장돼야 한다 ────────────────────
def test_curve_csv_saved_with_relative_stop_z(rig, tmp_path):
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    curve_path = bridge.curve_path_for(logger.csv_filename)
    samples, meta = bridge.load_curve_csv(curve_path)

    assert len(samples) == len(rig.judge_calls[0]["samples"])
    assert float(meta["stop_z_mm"]) == pytest.approx(rig.judge_calls[0]["stop_z"], abs=1e-3)
    assert float(meta["start_z_abs_mm"]) == pytest.approx(APPROACH_Z, abs=1e-6)
    assert meta["aborted_stale"] == "0" and meta["timed_out"] == "0"
    assert meta["stopped_by_force"] == "1"


def test_curve_csv_marks_a_stale_run_unjudgeable(rig):
    node, dsr, logger = rig(contact_at=99.0, stale_at=1.0)
    run_sequence(node, dsr, logger)

    _samples, meta = bridge.load_curve_csv(bridge.curve_path_for(logger.csv_filename))
    assert meta["aborted_stale"] == "1"


# ── 6. disp 축 — 하강 시작이 0 이어야 한다 ────────────────────────────
def test_sample_disp_origin_is_the_descent_start(rig):
    """metrics 의 지표 창은 하강 시작을 원점으로 잡는다.

    녹화 시작(안정화 1.0초 + tare 포함)을 원점으로 잡으면 20mm/s 에서 20mm 넘게
    밀려 break-loose/glide 창이 다른 구간을 본다.
    """
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    samples = rig.judge_calls[0]["samples"]
    assert samples[0][0] == pytest.approx(0.05, abs=0.02), "첫 샘플의 t 가 0 근처여야 한다"
    assert samples[0][1] == pytest.approx(samples[0][0] * fpl.PRESS_SPEED, abs=1e-6)
    # disp 는 t * press_speed 로 단조 증가한다
    for s in samples:
        assert s[1] == pytest.approx(s[0] * fpl.PRESS_SPEED, abs=1e-6)


# ── 7. 하강 시작점이 검사 노드와 같은 슬롯이어야 한다 ──────────────────
def test_approaches_the_inspect_slot_before_descending(rig):
    """poses.yaml 의 1행 1열 상공으로 먼저 가고, 거기서 내려가야 한다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    assert dsr.movel_targets, "슬롯 상공으로 이동하지 않았다"
    assert dsr.movel_targets[0] == pytest.approx(SLOT_POSE)
    assert dsr.calls.index("movel") < dsr.calls.index("amovel")
    assert "1행 1열" in node.get_logger().text()


def test_slot_pose_comes_from_the_inspection_package(rig):
    """좌표를 이 패키지가 다시 계산하지 않는다 — poses.calc_slot_pose 그대로."""
    from m0609_syringe_inspection import poses as node_poses
    cfg = bridge.POSES_YAML["inspect_tray"]
    expected = node_poses.calc_slot_pose(
        cfg["origin_pose"], slot_idx=fpl.INSPECT_SLOT_IDX,
        cols=cfg["cols"], dx=cfg["dx"], dy=cfg["dy"],
    )
    assert SLOT_POSE == pytest.approx(expected)
    assert SLOT_POSE[:2] == pytest.approx(cfg["origin_pose"][:2]), "1행 1열은 원점이다"


def test_returns_to_the_slot_approach_not_to_standby(rig):
    """복귀도 노드와 같아야 한다 — 슬롯 상공으로 movel."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    assert len(dsr.movel_targets) >= 2, "복귀 이동이 없다"
    assert dsr.movel_targets[-1] == pytest.approx(SLOT_POSE)
    assert "movej" not in dsr.calls, "복귀를 관절 공간으로 하고 있다"


def test_warns_when_the_slot_approach_was_not_reached(rig):
    """상공에 못 간 채 내려가면 지표 창이 다른 구간을 본다 — 조용히 넘어가면 안 된다."""
    node, dsr, logger = rig(contact_at=4.65, approach_error_mm=-40.0)
    run_sequence(node, dsr, logger)
    assert "슬롯 상공에 도달하지 못한" in node.get_logger().text()


def test_no_warning_when_the_slot_approach_was_reached(rig):
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)
    assert "슬롯 상공에 도달하지 못한" not in node.get_logger().text()


def test_skips_the_run_when_the_slot_pose_is_unavailable(rig, monkeypatch):
    """좌표를 못 읽으면 **로봇을 아무데도 보내지 않는다.**"""
    monkeypatch.setattr(fpl.bridge, "inspect_slot_pose", lambda idx=0: None)
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    assert dsr.calls == [], "좌표를 못 읽었는데 로봇을 움직였다"
    assert rig.judge_calls == []
    assert "좌표를 읽지 못했습니다" in node.get_logger().text()


def test_descent_does_not_blend_into_the_approach_move(rig):
    """수평 이동이 끝나기 전에 하강이 나가면 대각선으로 슬롯에 꽂힌다.

    고정 sleep 만으로는 못 막는다 — 이동이 그보다 오래 걸리면 그대로 겹친다.
    그래서 접근 뒤에 `wait_motion_idle` 로 **도달을 확인**해야 한다.
    여기서는 이동 시간을 안정화 대기(1.0초)보다 길게 잡아 그 상황을 만든다.
    """
    node, dsr, logger = rig(contact_at=4.65, move_time=2.0)
    run_sequence(node, dsr, logger)

    assert not dsr.blended, "수평 이동 중에 하강이 나갔다 (대각선 삽입)"
    assert dsr.calls.index("movel") < dsr.calls.index("amovel")


def test_run_is_skipped_when_the_slot_is_never_reached(rig):
    """도달 확인이 타임아웃되면 하강하지 않는다."""
    node, dsr, logger = rig(contact_at=4.65, move_time=60.0)
    run_sequence(node, dsr, logger)

    assert "amovel" not in dsr.calls, "도달을 확인 못했는데 하강했다"
    assert rig.judge_calls == []
    assert "도달을 확인하지 못했습니다" in node.get_logger().text()


# ── 8. 그리퍼 — 닫힌 면으로 눌러야 노드와 같은 곡선이 나온다 ────────────
def gripper_closed(dsr):
    """inspection_node 와 같은 배선: CLOSE = (DO1=1, DO2=0)."""
    return dsr.digital_out.get(1) == 1 and dsr.digital_out.get(2) == 0


def test_gripper_is_closed_before_pressing(rig):
    """열린 그리퍼로 누르면 접촉 면적·강성이 달라 곡선이 통째로 달라진다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    assert gripper_closed(dsr), f"그리퍼가 안 닫혔다: {dsr.digital_out}"
    assert dsr.calls.index("set_digital_output") < dsr.calls.index("amovel")


def test_gripper_wiring_matches_the_inspection_node(rig):
    """DO 배선이 노드와 다르면 반대로 열린다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)
    assert (1, 1) in dsr.do_history and (2, 0) in dsr.do_history


def test_gripper_is_reclosed_every_run(rig):
    """Run 사이에 사람이 실린지를 갈아끼우며 열었을 수 있다."""
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)
    first = len([c for c in dsr.calls if c == "set_digital_output"])

    dsr.digital_out = {1: 0, 2: 1}          # 사람이 열어둔 상태
    dsr.t0 = None
    dsr.descending = False
    dsr.stopped_at = None
    run_sequence(node, dsr, logger, run_index=2)

    assert gripper_closed(dsr), "두 번째 Run 에서 그리퍼를 다시 닫지 않았다"
    assert len([c for c in dsr.calls if c == "set_digital_output"]) > first


def test_homing_closes_the_gripper(rig):
    """프로그램 시작 시 홈 정렬에서도 노드와 같은 순서로 닫는다."""
    node, dsr, logger = rig(contact_at=4.65)
    fpl.initialize_robot_standby_pose(node, dsr, posj=lambda *a: list(a))

    assert gripper_closed(dsr)
    assert dsr.calls.index("movej") < dsr.calls.index("set_digital_output")
    assert "그리퍼 닫기 완료" in node.get_logger().text()


# ── 9. 곡선 CSV 에 판정 지표가 남아야 한다 ─────────────────────────────
def test_curve_csv_records_the_metrics_used_for_the_verdict(rig):
    """관리한계를 조정하면 같은 곡선에서 다른 값이 나온다.

    **그때 어떤 값으로 판정했는지**가 남아야 나중에 "왜 이게 NG 였나" 를 되짚는다.
    """
    node, dsr, logger = rig(contact_at=4.65)
    run_sequence(node, dsr, logger)

    _samples, meta = bridge.load_curve_csv(bridge.curve_path_for(logger.csv_filename))

    for key in ("bump_prominence_n", "break_loose_n", "glide_mean_n",
                "ripple_pp_n", "max_force_n", "contact_disp_mm"):
        assert f"metric_{key}" in meta, f"{key} 가 곡선 메타에 없다"
        float(meta[f"metric_{key}"])      # 숫자로 읽혀야 한다

    # 판정에 넘긴 것과 같은 곡선에서 나온 값이어야 한다
    from m0609_syringe_inspection import metrics
    expected = metrics.extract_metrics(rig.judge_calls[0]["samples"])
    assert float(meta["metric_bump_prominence_n"]) == pytest.approx(
        expected["bump_prominence_n"], abs=1e-3)
