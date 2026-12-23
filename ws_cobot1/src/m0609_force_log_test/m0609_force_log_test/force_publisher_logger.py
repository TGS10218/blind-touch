#!/usr/bin/env python3
"""두산 M0609 Z축 비동기 하강/복귀 모션 연동 외력 수집, CSV 저장, 실시간 토픽 발행 및 외력 감지 긴급 정지/복귀 노드."""

import csv
from datetime import datetime
import math
import os
import threading
import time

from dsr_msgs2.srv import GetToolForce, MoveStop
from geometry_msgs.msg import WrenchStamped
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node

from m0609_force_log_test.dsr_helper import (
    ROBOT_ID,
    DsrImportError,
    create_robot_node,
    get_dsr,
    wait_for_controller,
)

# ── m0609_syringe_inspection 판정 연동 ──
# 관리한계·yaml 로더·판정 호출은 전부 inspection_bridge 한 곳에 있습니다.
# 전에는 이 파일과 force_plotter.py 가 각자 사본을 들고 있었는데, 사본이
# 갈리면 같은 실린지에 온라인 판정과 오프라인 판정이 달라집니다.
from m0609_force_log_test import inspection_bridge as bridge
from m0609_force_log_test.inspection_bridge import (
    APPROACH_SPEED,
    FORCE_LIMIT_Z_N,
    FORCE_STALE_S,
    INSPECTION_LIMITS,
    LIFT_SPEED,
    PRESS_SPEED,
)

# 순응 제어 강성 [N/m, N/m, N/m, Nm/rad, Nm/rad, Nm/rad]
# inspection_node.STIFFNESS 와 같은 값이어야 곡선이 비교 가능합니다.
# Z 를 1000 으로 올린 근거는 그쪽 주석에 있습니다 (뒤쳐짐 23.14mm 실측).
# **한쪽만 바꾸면 도구로 맞춘 곡선과 노드가 내는 곡선이 갈립니다.**
STIFFNESS = [500.0, 500.0, 1000.0, 200.0, 200.0, 200.0]

# 툴 무게 및 TCP 설정 (그리퍼 무게 보상 및 툴 좌표계 설정)
TOOL_NAME = "Tool Weight_1"
TCP_NAME = "GripperDA_v1"

# --- 안전 홈 관절 위치 (posj [deg]) — poses.yaml 의 standby_posj 와 같은 값 ---
# 프로그램 시작 시 한 번 여기로 정렬한 뒤, Run 마다 검사 슬롯 상공으로 갑니다.
STANDBY_POSJ = (4.62828949e-02, 2.75082922e+00, 6.68925781e+01, -6.17855638e-02, 1.10178551e+02, 4.14482951e-02)

# 그리퍼 디지털 출력 배선. inspection_node 와 같은 값이어야 한다.
#   CLOSE = (DO1=1, DO2=0) · OPEN = (DO1=0, DO2=1)
GRIPPER_CLOSE = ((1, 1), (2, 0))
GRIPPER_OPEN = ((1, 0), (2, 1))
#: 그리퍼가 실제로 닫히기까지 기다리는 시간 (s). 노드와 같다.
GRIPPER_SETTLE_S = 1.0

#: 어느 검사 슬롯에서 측정할지. **0 = 1행 1열** (poses.yaml inspect_tray 기준).
#:
#: 하강 시작점을 검사 노드와 같은 좌표로 맞추기 위한 것입니다. 전에는 standby
#: 자세에서 내려가서, metrics 의 지표 창(break-loose 0.2~4.0mm ·
#: glide 4.0~18.0mm)이 스트로크의 다른 구간을 봤습니다 — 그러면 여기서 맞춘
#: 관리한계가 실제 검사에서 그대로 재현되지 않습니다.
#: 좌표는 poses.calc_slot_pose 가 계산하므로 재티칭하면 자동으로 따라갑니다.
INSPECT_SLOT_IDX = 0

#: 슬롯 상공에 실제로 도달했는지 확인하는 허용오차 (mm).
#: 명령한 접근 Z 와 실측 Z 가 이보다 벌어지면 하강 시작점이 다른 것이다.
START_Z_TOL_MM = 2.5

# --- 상대 이동 계산값 (mm) ---
DELTA_Z_DOWN = -127.69     # 하강 순응 이동 거리 (mm)

# 모션 속도/가속도 파라미터 (inspection_params.yaml과 동일하게 동기화)
VEL_J, ACC_J = 30.0, 40.0    # 관절 속도/가속도 (deg/s, deg/s^2)
VEL_X, ACC_X = PRESS_SPEED, 30.0  # 병진 속도/가속도 (mm/s, mm/s^2)

#: 하강 감시 루프 상한 (s). inspection_node 와 같은 값.
#: check_motion() 이 IDLE 을 안 주고(컨트롤러 BUSY) 힘도 임계에 안 닿으면
#: 순응 제어가 켜진 채로 루프가 영원히 돈다.
DESCENT_TIMEOUT_S = 15.0


class ContinuousForcePublisherLogger:
    """외력을 상시 100Hz로 수집/발행하며, 최신 외력 상태를 메인 스레드에 제공하고 CSV 녹화를 수행하는 로거."""

    def __init__(self, force_node: Node, dr_tool: int, rate_hz: float = 100.0, topic_name: str = "/m0609/tool_force", output_dir: str = "data"):
        self.node = force_node
        self.dr_tool = dr_tool
        self.rate_hz = max(1.0, rate_hz)
        self.topic_name = topic_name
        self.output_dir = output_dir

        os.makedirs(self.output_dir, exist_ok=True)

        # 독립 Executor 생성 (DSR 메인 모션 스레드와의 충돌 방지)
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)

        # 로봇 ID 를 박아두면 네임스페이스가 바뀔 때 클라이언트가 조용히 안 붙는다.
        ctrl = f"/{ROBOT_ID}/dsr_controller2"
        self.client_get_tool_force = self.node.create_client(
            GetToolForce, f"{ctrl}/aux_control/get_tool_force"
        )
        self.client_move_stop = self.node.create_client(
            MoveStop, f"{ctrl}/motion/move_stop"
        )
        self.publisher_ = self.node.create_publisher(
            WrenchStamped, self.topic_name, qos_profile=10
        )

        self._running = False
        self._thread = None
        self._lock = threading.Lock()

        # 최신 외력 데이터 캐시 (fx, fy, fz, f_mag, tx, ty, tz, t_mag)
        self._latest_force = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._have_force = False   # 실측이 한 번이라도 들어왔는가
        self._t_last_valid = 0.0   # 마지막으로 서비스가 유효한 값을 준 시각

        # 녹화(CSV 기록) 상태 관리
        self._recording = False
        self.csv_file = None
        self.csv_writer = None
        self.csv_filename = None
        self.rec_start_time = 0.0
        self.rec_sample_count = 0
        self.rec_max_f_mag = 0.0
        self.rec_max_t_mag = 0.0
        self.stop_z_posx = None

    def force_age(self) -> float:
        """마지막 유효 수신 이후 지난 시간 [s]. 한 번도 못 받았으면 무한대."""
        with self._lock:
            if self._t_last_valid <= 0.0:
                return float("inf")
            return time.time() - self._t_last_valid

    def get_latest_force_z(self) -> float:
        """스레드-세이프하게 최신 Z축 외력 [N] 반환."""
        with self._lock:
            return self._latest_force[2]

    def wait_for_services(self, timeout_sec: float = 5.0) -> bool:
        """get_tool_force 및 move_stop 서비스 연결 확인."""
        self.node.get_logger().info("서비스 서버 연결 확인 중 (get_tool_force, move_stop)...")
        if not self.client_get_tool_force.wait_for_service(timeout_sec=timeout_sec):
            self.node.get_logger().error("get_tool_force 서비스 응답 없음.")
            return False
        if not self.client_move_stop.wait_for_service(timeout_sec=timeout_sec):
            self.node.get_logger().error("move_stop 서비스 응답 없음.")
            return False
        self.node.get_logger().info("컨트롤러 서비스 연결 확인 완료.")
        return True

    def start_streaming(self):
        """백그라운드에서 상시 100Hz 토픽 발행 루프 시작."""
        self._running = True
        self._thread = threading.Thread(target=self._streaming_loop, daemon=True)
        self._thread.start()
        self.node.get_logger().info(f"외력 실시간 토픽 발행 시작 -> 토픽: {self.topic_name} ({self.rate_hz:.1f}Hz)")

    def get_latest_force(self):
        """스레드-세이프하게 최신 외력 튜플 (fx, fy, fz, f_mag, tx, ty, tz, t_mag)을 반환."""
        with self._lock:
            return self._latest_force

    def wait_for_force(self, timeout_sec: float = 2.0) -> bool:
        """실측 외력이 한 번이라도 들어올 때까지 기다린다.

        영점(Tare)을 0 으로 잡으면 임계치 기준이 통째로 어긋난다. 툴 무게만
        해도 수 N 이라, 실측 전 0 을 기준으로 삼으면 시작하자마자 접촉으로
        오인하거나 반대로 영영 감지하지 못한다.
        """
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            with self._lock:
                if self._have_force:
                    return True
            time.sleep(0.01)
        return False

    def set_stop_z_posx(self, z_val: float):
        """복귀 시작 지점(하강 도달 위치)의 Z posx 값 설정."""
        self.stop_z_posx = float(z_val)

    def call_move_stop(self, stop_mode: int = 1, timeout_sec: float = 0.3):
        """로봇 모션 즉시 정지 (stop_mode: 1=Quick stop, 2=Soft stop).

        **여기서 executor 를 돌리지 않는다.** 이 함수는 메인(모션) 스레드에서
        불리는데, 같은 SingleThreadedExecutor 를 스트리밍 스레드가 100Hz 로
        이미 돌리고 있다. jazzy 의 `Executor._enter_spin()` 은 이미 spin 중이면
        `RuntimeError('Executor is already spinning')` 을 던진다.

        누가 먼저 들어가느냐에 달린 경합이라 매번 터지지는 않는다. 문제는 진
        쪽이다 — 스트리밍 루프가 지면 `_get_tool_force_safe` 가 예외를 삼키고
        None 을 돌려주고, 마지막 유효값(Zero-Order Hold)이 최대 0.15초 동안
        얼어붙은 채 CSV 에 실측처럼 기록된다. 하필 긴급 정지하는 그 구간이다.

        응답은 스트리밍 스레드가 처리하니 여기서는 future 만 기다리면 된다.
        정지 요청 자체는 call_async 시점에 이미 나가므로, 타임아웃이 나도
        로봇은 멈춘다. 여기서 기다리는 것은 "정말 멈췄는지" 확인일 뿐이다.
        """
        req = MoveStop.Request()
        req.stop_mode = int(stop_mode)
        try:
            future = self.client_move_stop.call_async(req)
            deadline = time.monotonic() + timeout_sec
            while not future.done() and time.monotonic() < deadline:
                time.sleep(0.005)
            if future.done():
                res = future.result()
                return bool(res.success) if res else False
            self.node.get_logger().warn(
                f"MoveStop 응답 없음 ({timeout_sec:.2f}s) — 정지 요청은 이미 나갔다."
            )
        except Exception as exc:
            self.node.get_logger().error(f"MoveStop 호출 에러: {exc}")
        return False

    def start_recording(self, run_index: int = 1):
        """새로운 모션 구간에 대한 CSV 파일 녹화 시작."""
        now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.csv_filename = os.path.join(
            self.output_dir, f"tool_force_DR_TOOL_{now_str}_run{run_index:02d}.csv"
        )
        self.csv_file = open(self.csv_filename, mode="w", newline="", encoding="utf-8")
        self.csv_writer = csv.writer(self.csv_file)
        self.csv_writer.writerow(
            [
                "timestamp",
                "elapsed_time",
                "fx",
                "fy",
                "fz",
                "tx",
                "ty",
                "tz",
                "f_mag",
                "t_mag",
                "z_posx",
            ]
        )
        self.csv_file.flush()

        self.rec_sample_count = 0
        self.rec_max_f_mag = 0.0
        self.rec_max_t_mag = 0.0
        self.stop_z_posx = None
        self.rec_start_time = time.time()
        self._recording = True
        self.node.get_logger().info(f"외력 녹화 시작 -> {os.path.basename(self.csv_filename)}")

    def _get_tool_force_safe(self, timeout_sec: float = 0.15):
        """독립 Executor를 통한 안전한 타임아웃 서비스 호출."""
        req = GetToolForce.Request()
        req.ref = int(self.dr_tool)

        try:
            future = self.client_get_tool_force.call_async(req)
            self.executor.spin_until_future_complete(future, timeout_sec=timeout_sec)

            if future.done():
                res = future.result()
                if res and res.success:
                    return list(res.tool_force)
        except Exception:
            pass
        return None

    def _streaming_loop(self):
        """100Hz 상시 수집 및 토픽 발행 루프 (Zero-Order Hold 결손 방지 적용)."""
        interval = 1.0 / self.rate_hz
        # None 으로 시작한다. 0 튜플로 두면 첫 응답이 오기 전의 0 이 실측처럼
        # 발행되고, 그 값으로 영점(Tare)이 잡히면 임계치 기준이 통째로 어긋난다.
        last_valid_force = None

        while self._running and rclpy.ok():
            loop_start = time.time()

            raw_force = self._get_tool_force_safe(timeout_sec=0.15)
            if raw_force is not None and len(raw_force) >= 6:
                last_valid_force = tuple(float(v) for v in raw_force[:6])
                with self._lock:
                    self._t_last_valid = time.time()

            # 유효한 최신 외력이 있으면 토픽 발행 및 CSV 기록 진행
            if last_valid_force is not None:
                fx, fy, fz, tx, ty, tz = last_valid_force
                f_mag = math.sqrt(fx * fx + fy * fy + fz * fz)
                t_mag = math.sqrt(tx * tx + ty * ty + tz * tz)

                with self._lock:
                    self._latest_force = (fx, fy, fz, f_mag, tx, ty, tz, t_mag)
                    self._have_force = True

                # 1. 상시 WrenchStamped 토픽 발행
                msg = WrenchStamped()
                msg.header.stamp = self.node.get_clock().now().to_msg()
                msg.header.frame_id = "tool"
                msg.wrench.force.x = fx
                msg.wrench.force.y = fy
                msg.wrench.force.z = fz
                msg.wrench.torque.x = tx
                msg.wrench.torque.y = ty
                msg.wrench.torque.z = tz
                self.publisher_.publish(msg)

                # 2. 녹화 중일 경우 CSV 기록
                if self._recording and self.csv_file and not self.csv_file.closed:
                    elapsed = loop_start - self.rec_start_time
                    if f_mag > self.rec_max_f_mag:
                        self.rec_max_f_mag = f_mag
                    if t_mag > self.rec_max_t_mag:
                        self.rec_max_t_mag = t_mag

                    z_str = f"{self.stop_z_posx:.3f}" if self.stop_z_posx is not None else ""

                    self.csv_writer.writerow(
                        [
                            f"{loop_start:.4f}",
                            f"{elapsed:.4f}",
                            f"{fx:.4f}",
                            f"{fy:.4f}",
                            f"{fz:.4f}",
                            f"{tx:.4f}",
                            f"{ty:.4f}",
                            f"{tz:.4f}",
                            f"{f_mag:.4f}",
                            f"{t_mag:.4f}",
                            z_str,
                        ]
                    )
                    self.csv_file.flush()
                    self.rec_sample_count += 1

            elapsed_loop = time.time() - loop_start
            sleep_time = interval - elapsed_loop
            if sleep_time > 0:
                time.sleep(sleep_time)

    def stop_recording(self, stop_z_posx: float = None):
        """CSV 파일 녹화 중지 및 파일 닫기."""
        self._recording = False
        if stop_z_posx is not None:
            self.stop_z_posx = float(stop_z_posx)

        if self.csv_file and not self.csv_file.closed:
            self.csv_file.flush()
            self.csv_file.close()

        z_info = f" | 복귀 Z posx: {self.stop_z_posx:.3f} mm" if self.stop_z_posx is not None else ""
        self.node.get_logger().info(
            f"녹화 완료: 총 {self.rec_sample_count}개 샘플 저장 | Max |F|: {self.rec_max_f_mag:.2f}N | Max |T|: {self.rec_max_t_mag:.2f}Nm{z_info}"
        )
        self.node.get_logger().info(f"저장 파일: {self.csv_filename}")

    def shutdown(self):
        """전체 스트리밍 루프 종료."""
        self._recording = False
        self._running = False
        if self.csv_file and not self.csv_file.closed:
            self.csv_file.close()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        try:
            self.executor.shutdown()
        except Exception:
            pass


def set_gripper(dsr, log, state=GRIPPER_CLOSE, settle_sec: float = GRIPPER_SETTLE_S) -> bool:
    """그리퍼를 열거나 닫는다.

    **가압 검사는 닫힌 그리퍼를 누르는 면으로 쓴다.** 열린 채로 누르면 접촉
    면적과 강성이 달라져 곡선이 통째로 달라진다 — 관리한계를 여기서 맞춰도
    실제 검사에서 재현되지 않는다. inspection_node 가 1단계 직전에 같은 값으로
    닫는다 (`set_digital_output(1, 1)` / `(2, 0)`).
    """
    try:
        for pin, value in state:
            dsr.set_digital_output(pin, value)
    except Exception as exc:
        log.error(f"그리퍼 제어 실패: {exc}")
        return False
    time.sleep(settle_sec)   # DO 는 즉시 돌아온다. 실제로 닫히는 데는 시간이 걸린다
    return True


def wait_motion_idle(dsr, log, timeout_sec: float = 3.0, spinup_sec: float = 0.1) -> bool:
    """컨트롤러의 모션이 **실제로 끝날 때까지** 기다린다.

    `move_stop` 은 감속 '요청'이고 호출 즉시 돌아온다. 감속이 끝나기 전에
    `get_current_posx` 를 읽으면 그건 '움직이는 중'의 좌표라 **실제보다 얕게**
    기록되고, 그 값이 그대로 `stop_z` 판정(-105mm 경계)에 들어간다.
    inspection_node._wait_motion_idle 과 같은 판정이다.
    """
    time.sleep(spinup_sec)   # 명령 직후에는 아직 모션을 시작하지 않아 IDLE 로 읽힌다
    start_t = time.time()
    while rclpy.ok():
        try:
            if dsr.check_motion() == dsr.DR_STATE_IDLE:
                return True
        except Exception as exc:
            log.warn(f"check_motion() 확인 실패: {exc}")
            time.sleep(0.05)
        if time.time() - start_t > timeout_sec:
            log.warn(f"모션 종료 대기 타임아웃 ({timeout_sec:.1f}s 초과)")
            return False
        time.sleep(0.01)
    return False


def initialize_robot_standby_pose(robot_node: Node, dsr, posj):
    """
    1. 툴 무게 및 TCP 설정 (Tool Weight_1, GripperDA_v1)
    2. 사용자 지정 시작 관절 위치(STANDBY_POSJ)로 1회 movej 이동하여 준비 위치 정렬.
    """
    log = robot_node.get_logger()
    log.info("--- 로봇 툴 설정 및 초기 시작 위치(STANDBY_POSJ) 정렬 시작 ---")

    # 1. 툴 무게 및 TCP 적용
    log.info(f"툴/TCP 설정 적용: Tool='{TOOL_NAME}', TCP='{TCP_NAME}'...")
    try:
        dsr.set_tool(TOOL_NAME)
        dsr.set_tcp(TCP_NAME)
    except Exception as exc:
        log.warn(f"툴/TCP 설정 중 경고 (제어기 등록 명칭 확인 필요): {exc}")

    # 2. 관절 및 태스크 속도 설정
    dsr.set_velj(VEL_J)
    dsr.set_accj(ACC_J)
    dsr.set_velx(VEL_X, 20.0)
    dsr.set_accx(ACC_X, 30.0)

    # 3. 시작 위치 이동
    standby_j = posj(*STANDBY_POSJ)
    log.info(f"시작 준비 위치로 이동 (movej: {list(STANDBY_POSJ)})...")
    dsr.movej(standby_j, radius=0.0)
    wait_motion_idle(dsr, log, timeout_sec=20.0)

    # 그리퍼를 닫아 누르는 면을 만든다. 노드가 1단계 직전에 하는 것과 같다.
    log.info("그리퍼 닫는 중 (가압 면 정렬)...")
    if set_gripper(dsr, log, GRIPPER_CLOSE):
        log.info("그리퍼 닫기 완료.")

    log.info("로봇 시작 준비 위치 정렬 완료.\n")


def execute_z_motion_sequence(robot_node: Node, dsr, posx, logger: ContinuousForcePublisherLogger, run_index: int):
    """
    검사 슬롯 상공에서 시작하는 Z축 하강 측정 시퀀스.

    **하강 시작점이 검사 노드와 같아야 한다.** 노드는 poses.yaml 의
    inspect_tray 슬롯 상공(1행 1열 = [476.0, -118.0, 315.5])에서 -127.69mm 를
    내려간다. 여기도 같은 좌표에서 같은 거리를 내려가야, 여기서 맞춘 관리한계가
    실제 검사에서 그대로 재현된다.

    0. 검사 슬롯 상공으로 이동 (movel — 노드와 같은 직선 접근)
    1. 외력 녹화 시작 및 초기 외력(Tare/Zeroing) 측정
    2. 순응 제어 ON (Compliance ON)
    3. amovel로 비동기 Z 하강 시작
    4. 100Hz 루프로 외력 변화량(|ΔFz| >= FORCE_LIMIT_Z_N) 및 도달 감시 -> 초과 시 MoveStop 즉각 제동
    5. 순응 제어 OFF (Compliance OFF)
    6. 슬롯 상공으로 안전 복귀 (movel — 노드와 같다)
    7. 외력 녹화 중지, 곡선 저장, 판정
    """
    log = robot_node.get_logger()
    log.info(f"=== [Run #{run_index:02d}] Z축 비동기 하강 및 외력 감지 시퀀스 시작 ===")

    # 0. 검사 슬롯 상공으로 이동 — **노드와 같은 하강 시작점**.
    #    좌표는 poses.yaml 을 poses.calc_slot_pose 로 푼 것이라 재티칭하면
    #    자동으로 따라간다. 못 읽으면 **로봇을 아무데도 보내지 않는다** —
    #    엉뚱한 곳에서 내려가면 판정이 조용히 무의미해진다.
    approach_pose = bridge.inspect_slot_pose(INSPECT_SLOT_IDX)
    if approach_pose is None:
        log.error(
            f"검사 슬롯 상공 좌표를 읽지 못했습니다 (slot_idx={INSPECT_SLOT_IDX}). "
            "m0609_syringe_inspection 의 config/poses.yaml 을 확인하세요."
        )
        log.error(bridge.describe_poses_source())
        return

    slot_name = bridge.describe_slot(INSPECT_SLOT_IDX)
    log.info(
        f"0) 검사 슬롯 {slot_name} 상공으로 이동 "
        f"(X={approach_pose[0]:.1f}, Y={approach_pose[1]:.1f}, Z={approach_pose[2]:.1f}, "
        f"속도: {APPROACH_SPEED:.0f} mm/s)..."
    )
    p_app = posx(*approach_pose)
    dsr.movel(p_app, vel=APPROACH_SPEED, acc=100.0)
    # 도달을 기다리지 않으면 이어지는 하강이 수평 이동에 블렌딩되어
    # 대각선으로 슬롯에 꽂힌다 (inspection_node 가 같은 이유로 기다린다).
    if not wait_motion_idle(dsr, log, timeout_sec=5.0):
        log.error("슬롯 상공 도달을 확인하지 못했습니다. 이번 Run 을 건너뜁니다.")
        return

    # 그리퍼가 닫혀 있어야 노드와 같은 면으로 누른다. Run 사이에 사람이 실린지를
    # 갈아끼우며 열었을 수 있으므로 매번 확인한다.
    set_gripper(dsr, log, GRIPPER_CLOSE)

    # 속도 및 가속도 설정 (부드러운 정밀 모션)
    dsr.set_velx(VEL_X, 20.0)
    dsr.set_accx(ACC_X, 30.0)
    dsr.set_velj(VEL_J)
    dsr.set_accj(ACC_J)

    # 1. CSV 녹화 시작
    logger.start_recording(run_index=run_index)
    # inspection_node 는 여기서 1.0초를 기다린다. tare 를 재는 시점의 진동이
    # 다르면 ΔFz 기준선이 통째로 밀리므로 같은 값으로 맞춘다.
    time.sleep(1.0)  # 이동 후 로봇 진동 안정화

    # 하강 직전 초기 외력(영점) 측정. 실측이 들어온 뒤에 잡아야 한다.
    if not logger.wait_for_force(timeout_sec=2.0):
        log.error("외력 실측이 들어오지 않아 영점을 잡을 수 없습니다. 하강을 건너뜁니다.")
        log.error("브링업과 get_tool_force 서비스가 살아 있는지 확인하세요.")
        logger.stop_recording()
        return
    init_f = logger.get_latest_force()
    fx0, fy0, fz0 = init_f[0], init_f[1], init_f[2]
    log.info(f"초기 외력 영점(Tare): Fz={fz0:+.2f}N (정지 기준치: |ΔFz| >= {FORCE_LIMIT_Z_N:.1f}N)")

    stopped_by_force = False
    aborted_stale = False       # 외력 수신이 끊겨 중단됐나 (판정하면 안 되는 데이터)
    timed_out = False
    peak_delta_fz = 0.0
    samples = []
    start_z_abs = None

    try:
        # 2. 순응 제어 활성화 (Compliance ON)
        log.info(f"1) 순응 제어(Compliance) 활성화 (Stiffness: {STIFFNESS})...")
        dsr.task_compliance_ctrl()
        dsr.set_stiffnessx(STIFFNESS, time=0.0)

        # 3-0. 하강 시작 절대 Z 캡처.
        #
        #      **판정의 기준점이다.** judgment 의 z_bottom_threshold(-105mm)는
        #      하강 시작 높이 대비 **상대 변위** 기준이라 (inspection_node 의
        #      `stop_z = stop_z_abs - approach_pose[2]`), 이 값이 없으면 절대
        #      좌표를 넣게 되고 그러면 항상 Code 3(조기 정지)이 된다.
        try:
            cur_posx, _ = dsr.get_current_posx(ref=dsr.DR_BASE)
            if cur_posx is not None and len(cur_posx) >= 3:
                start_z_abs = float(cur_posx[2])
        except Exception as exc:
            log.warn(f"하강 시작 위치 Posx 측정 실패: {exc}")

        if start_z_abs is None:
            log.error("하강 시작 절대 Z 를 못 읽어 stop_z 를 상대값으로 만들 수 없습니다. "
                      "하강은 진행하되 판정은 건너뜁니다.")
        else:
            gap = abs(start_z_abs - approach_pose[2])
            log.info(
                f"📍 [하강 시작 높이] 절대 Z: {start_z_abs:.3f} mm "
                f"(슬롯 {slot_name} 상공 명령값 {approach_pose[2]:.1f} mm, 오차 {gap:+.2f} mm)"
            )
            if gap > START_Z_TOL_MM:
                # metrics 의 지표 창(break-loose 0.2~4.0mm, glide 4.0~18.0mm)은
                # 하강 시작점이 원점이다. 시작 높이가 다르면 같은 창이 스트로크의
                # 다른 물리 구간을 본다.
                log.warn(
                    f"⚠ 슬롯 상공에 도달하지 못한 채 하강합니다 (오차 {gap:.2f}mm > "
                    f"{START_Z_TOL_MM:.1f}mm). break-loose/glide 지표 창이 노드와 다른 구간을 "
                    "보므로, 이 판정을 노드 판정과 직접 비교하지 마세요."
                )

        # 3. 비동기 Z축 하강 시작 (amovel)
        log.info(f"2) Z축 {DELTA_Z_DOWN:+.2f}mm 비동기 하강 시작 (amovel, 속도: {PRESS_SPEED} mm/s)...")
        down_offset = posx(0.0, 0.0, DELTA_Z_DOWN, 0.0, 0.0, 0.0)
        dsr.amovel(down_offset, vel=PRESS_SPEED, acc=40.0, radius=0.0, ref=dsr.DR_BASE, mod=dsr.DR_MV_MOD_REL)

        # 4. 100Hz 실시간 Z축 외력 및 모션 감시 루프
        #    변위 축은 노드와 **같은 계산**을 쓴다 (bridge.make_disp_tracker).
        #    bridge.DISP_READ_HZ = 0 이면 지금까지처럼 t x PRESS_SPEED 다.
        def _read_tcp_z():
            cur, _ = dsr.get_current_posx(ref=dsr.DR_BASE)
            if cur is None or len(cur) < 3:
                return None
            return float(cur[2])

        disp_tracker = bridge.make_disp_tracker(read_z=_read_tcp_z)
        motion_start_time = time.time()
        if disp_tracker is not None:
            disp_tracker.start(t0=0.0)   # amovel 직후가 축의 원점이다
        time.sleep(0.05)  # 모션 시작 약간 대기

        # check_motion() 은 매번 서비스 왕복이다. 힘 감시(100Hz)까지 같은
        # 주기로 부르면 스트리밍 100Hz 위에 100Hz 가 더 얹힌다. 빨라야 하는
        # 것은 힘 체크지 도달 확인이 아니므로 이쪽만 10Hz 로 죽인다.
        MOTION_CHECK_PERIOD = 0.1
        last_motion_check = 0.0

        while rclpy.ok():
            # 외력 수신 신선도 감시 (수신 끊김 시 안전 제동)
            if logger.force_age() > FORCE_STALE_S:
                log.error(
                    f"🚨 [외력 수신 끊김] 마지막 유효 수신 이후 {FORCE_STALE_S:.1f}초 초과 "
                    "-> 하강 중단. get_tool_force 서비스 상태를 확인하세요."
                )
                logger.call_move_stop(stop_mode=1)
                # 이 구간의 |ΔFz| 는 마지막 값이 고정된 상수라 지표가 전부 가짜다.
                # inspection_node 는 같은 상황에서 STATE_ERROR 로 중단하고 판정을
                # 하지 않는다 — stopped_by_force 와 구분해서 아래 판정을 건너뛴다.
                aborted_stale = True
                break

            cur_f = logger.get_latest_force()
            cur_fz = cur_f[2]

            # 초기 영점 대비 Z축 외력 변화량(Delta Fz)
            dfz = cur_fz - fz0
            delta_fz_abs = abs(dfz)

            if delta_fz_abs > peak_delta_fz:
                peak_delta_fz = delta_fz_abs

            cur_t = time.time() - motion_start_time
            disp = (disp_tracker.update(cur_t) if disp_tracker is not None
                    else cur_t * PRESS_SPEED)
            samples.append(bridge.pack(cur_t, disp, delta_fz_abs))

            # Z축 외력 한계 감지 (|ΔFz| >= FORCE_LIMIT_Z_N)
            # 단, 초기 하강 시 관성력에 의한 거짓 정지를 막기 위해 0.3초간은 제동하지 않음 (Blind Time)
            if delta_fz_abs >= FORCE_LIMIT_Z_N:
                if cur_t < 0.3:
                    pass
                else:
                    log.warn(
                        f"🚨 [Z축 접촉 감지!] Z축 외력 변화량 |ΔFz|={delta_fz_abs:.2f}N (현재 Fz={cur_fz:+.2f}N, 기준={fz0:+.2f}N) >= 기준치 {FORCE_LIMIT_Z_N:.1f}N -> 하강 즉시 정지!"
                    )
                    logger.call_move_stop(stop_mode=1)  # Quick stop 즉각 제동
                    stopped_by_force = True
                    break

            # 타임아웃 안전 장치. 127mm 를 20mm/s 로 가면 6.4초다.
            # check_motion() 이 IDLE 을 안 주고(컨트롤러 BUSY) 힘도 임계에 안
            # 닿으면, 이게 없으면 순응 제어가 켜진 채로 루프가 영원히 돈다.
            if cur_t > DESCENT_TIMEOUT_S:
                log.warn(
                    f"🚨 하강 시간 타임아웃({DESCENT_TIMEOUT_S:.0f}초 초과)! "
                    "제어기가 BUSY 에 빠졌을 수 있습니다. 강제 정지합니다."
                )
                logger.call_move_stop(stop_mode=1)
                timed_out = True
                break

            # 목표 지점 도달 여부 확인
            now = time.time()
            if now - last_motion_check >= MOTION_CHECK_PERIOD:
                last_motion_check = now
                if dsr.check_motion() == dsr.DR_STATE_IDLE and (
                        now - motion_start_time > 0.3):
                    log.info("목표 깊이까지 정상 하강 도달 완료.")
                    break

            time.sleep(0.01)  # 100Hz 모니터링 간격

    except Exception as exc:
        log.warn(f"하강 시퀀스 예외: {exc}")
    finally:
        # 5-0. 컨트롤러 모션이 실제로 끝날 때까지 대기.
        #      call_move_stop 은 감속 '요청'만 하고 즉시 돌아온다. 이걸 안
        #      기다리면 아래 stop_z_posx 가 감속 중 좌표가 되어 **실제보다 얕게**
        #      기록되고, 그 값이 그대로 -105mm 판정 경계에 들어간다.
        #      (inspection_node 가 같은 이유로 _wait_motion_idle 을 둔다.)
        wait_motion_idle(dsr, log, timeout_sec=3.0)

        # 5. 복귀 시작 지점(최대 하강 도달 위치)의 TCP Posx 및 Z 좌표 측정 및 출력
        stop_z_posx = None
        try:
            cur_posx, _ = dsr.get_current_posx(ref=dsr.DR_BASE)
            if cur_posx is not None and len(cur_posx) >= 3:
                stop_z_posx = float(cur_posx[2])
                logger.set_stop_z_posx(stop_z_posx)
                log.info(f"📍 [복귀 시작 위치 (하강 도달점)] Z posx: {stop_z_posx:.3f} mm (전체 Posx: {[round(v, 2) for v in cur_posx]})")
        except Exception as exc:
            log.warn(f"복귀 시작 위치 Posx 측정 실패: {exc}")

        # 6. 순응 제어 해제 (Compliance OFF)
        log.info("3) 순응 제어(Compliance) 해제...")
        try:
            dsr.release_compliance_ctrl()
        except Exception as exc:
            log.warn(f"순응 제어 해제 중 경고: {exc}")

        # 정지 후 제어기 모션 안정화 대기
        time.sleep(0.2)

    # 7. 슬롯 상공으로 안전 복귀 (movel — inspection_node 와 같다).
    #    복귀가 실패해도 녹화는 반드시 닫는다. 안 그러면 CSV 가 열린 채 남아
    #    다음 Run 이 그 위에 쓴다.
    try:
        log.info(f"4) 슬롯 {slot_name} 상공으로 안전 복귀 (속도: {LIFT_SPEED:.0f} mm/s)...")
        dsr.movel(p_app, vel=LIFT_SPEED, acc=100.0)
        wait_motion_idle(dsr, log, timeout_sec=5.0)
        log.info("상공 복귀 완료.")
    finally:
        # 8. 복귀 모션 데이터 최종 플러시 대기 후 녹화 중지 (Z posx 저장)
        time.sleep(0.35)
        logger.stop_recording(stop_z_posx=stop_z_posx)

    # 9. 판정 입력 만들기 — **여기가 노드와 갈리던 지점이다.**
    #    judgment 의 z_bottom_threshold 는 하강 시작 높이 대비 **상대 변위**
    #    기준이다. 절대 Z 를 넣으면 200mm 대 값이 들어가 항상 Code 3 이 된다.
    stop_z_rel = None
    if stop_z_posx is not None and start_z_abs is not None:
        stop_z_rel = bridge.relative_stop_z(stop_z_posx, start_z_abs)
        log.info(
            f"📏 [판정 입력] stop_z = {stop_z_posx:.3f} - {start_z_abs:.3f} = "
            f"{stop_z_rel:+.3f} mm (상대 변위, 기준: <= {INSPECTION_LIMITS.get('z_bottom_threshold', -105.0):.1f} mm)"
        )

    # 10. 판정에 쓴 곡선을 contract 포맷으로 따로 저장.
    #     원본 외력 CSV 는 fx..tz 6축이라 replay_node 가 못 읽는다. 같은 곡선을
    #     다른 관리한계로 다시 돌려보려면 [t_s, disp_mm, force_n] 이 필요하다.
    if samples and logger.csv_filename:
        curve_path = bridge.curve_path_for(logger.csv_filename)
        try:
            meta = {
                "run_index": run_index,
                "press_speed_mms": PRESS_SPEED,
                "tare_fz0_n": round(fz0, 4),
                "start_z_abs_mm": round(start_z_abs, 3) if start_z_abs is not None else "",
                "stop_z_abs_mm": round(stop_z_posx, 3) if stop_z_posx is not None else "",
                "stop_z_mm": round(stop_z_rel, 3) if stop_z_rel is not None else "",
                "stopped_by_force": int(stopped_by_force),
                "aborted_stale": int(aborted_stale),
                "timed_out": int(timed_out),
                "peak_delta_fz_n": round(peak_delta_fz, 3),
            }
            # 변위 축을 무엇으로 만들었는지 — **판정 창의 x 축이다.**
            # 추정 축(t x press_speed)과 실측 축은 같은 곡선을 다르게 자른다.
            # 어느 쪽이었는지가 안 남으면 나중에 두 축의 곡선이 섞인다.
            if disp_tracker is not None:
                meta.update(disp_tracker.summary())
            else:
                meta["disp_source"] = "estimated"
            # 판정 지표도 같이 남긴다. 곡선만 있으면 다시 계산할 수는 있지만,
            # **그때 어떤 값으로 판정했는지**가 남아야 나중에 되짚을 수 있다
            # (관리한계를 조정하면 같은 곡선에서 다른 값이 나온다).
            if bridge.HAVE_JUDGMENT:
                from m0609_syringe_inspection import metrics as _metrics
                from m0609_syringe_inspection import judgment as _judgment
                # **판정과 같은 지표 창으로 뽑는다.** 인자 없이 부르면 yaml 을
                # 아무리 고쳐도 메타에는 코드 기본값으로 뽑힌 지표가 남는다.
                _kw = _judgment.metric_kwargs(bridge.INSPECTION_WINDOWS or None)
                for key, value in _metrics.extract_metrics(samples, **_kw).items():
                    meta[f"metric_{key}"] = value
            if bridge.save_curve_csv(curve_path, samples, meta):
                log.info(f"판정용 곡선 저장: {os.path.basename(curve_path)} ({len(samples)} 샘플)")
        except Exception as exc:
            log.warn(f"곡선 CSV 저장 실패: {exc}")

    # 11. 5대 품질 판정 — 노드와 같은 evaluate_inspection 을 같은 관리한계로.
    if not bridge.HAVE_JUDGMENT:
        log.warn(f"m0609_syringe_inspection 을 import 할 수 없어 판정을 건너뜁니다 ({bridge.IMPORT_ERROR})")
    elif aborted_stale:
        # 힘을 못 보는 구간의 |ΔFz| 는 상수다. 그 데이터로 낸 판정은 거짓이다.
        log.error("외력 수신이 끊겨 중단된 Run 입니다 — 지표가 실측이 아니므로 판정하지 않습니다.")
    elif timed_out:
        log.error("하강이 타임아웃으로 중단된 Run 입니다 — 판정하지 않습니다.")
    elif stop_z_rel is None:
        log.warn("시작/도달 절대 Z 를 못 읽어 stop_z 를 상대값으로 만들 수 없습니다 — 판정하지 않습니다.")
    else:
        try:
            result = bridge.judge(samples, stop_z_rel)
            if result is None:
                log.warn("샘플이 없어 판정하지 않습니다.")
            else:
                print(f"\n[Run #{run_index:02d}] " + bridge.describe_param_source())
                print(bridge.format_verdict(result, stop_z_rel))
                # 지표 창이 접촉 전 허공을 보고 있으면 판정 숫자가 의미 없다.
                # 조용히 넘어가면 관리한계를 아무리 조정해도 재현되지 않는다.
                warning = bridge.diagnose_metric_windows(samples)
                if warning:
                    log.warn(warning)
        except Exception as exc:
            log.warn(f"품질 판정 실행 중 예외: {exc}")

    z_str = ""
    if stop_z_posx is not None:
        z_str = f" | 도달 Z: 절대 {stop_z_posx:.3f}mm"
        if stop_z_rel is not None:
            z_str += f" / 상대 {stop_z_rel:+.3f}mm"

    if aborted_stale:
        log.error(f"=== [Run #{run_index:02d}] 외력 수신 끊김으로 중단 (판정 없음){z_str} ===")
    elif timed_out:
        log.error(f"=== [Run #{run_index:02d}] 하강 타임아웃으로 중단 (판정 없음){z_str} ===")
    elif stopped_by_force:
        log.warn(f"=== [Run #{run_index:02d}] Z축 외력 감지(최대 |ΔFz|: {peak_delta_fz:.2f}N)로 정지 후 복귀 완료{z_str} ===")
    else:
        log.info(f"=== [Run #{run_index:02d}] 정상 하강/복귀 완료 (최대 |ΔFz|: {peak_delta_fz:.2f}N){z_str} ===")


def main(args=None):
    rclpy.init(args=args)

    # 1. 로봇 제어용 노드 생성
    robot_node = create_robot_node("force_motion_node")

    # 2. 외력 수집 전용 독립 노드 생성 (스레드 충돌 방지)
    force_node = rclpy.create_node("force_logger_node", namespace=ROBOT_ID)

    try:
        dsr, dr_tool, dr_base, dr_world, posx, posj = get_dsr()
    except DsrImportError as exc:
        robot_node.get_logger().error(f"{exc}")
        robot_node.get_logger().error("DSR 환경(doosan-robot2 / dsr_common2)이 활성화되어 있는지 확인하세요.")
        rclpy.shutdown()
        return

    # 3. 컨트롤러 서비스 확인
    if not wait_for_controller(robot_node, timeout=10.0):
        robot_node.destroy_node()
        force_node.destroy_node()
        rclpy.shutdown()
        return

    # 4. 백그라운드 상시 로거 초기화 및 스트리밍 시작 (100Hz)
    logger = ContinuousForcePublisherLogger(
        force_node=force_node,
        dr_tool=dr_tool,
        rate_hz=100.0,
        topic_name="/m0609/tool_force",
        output_dir=os.path.join(os.getcwd(), "data"),
    )

    if not logger.wait_for_services(timeout_sec=5.0):
        robot_node.destroy_node()
        force_node.destroy_node()
        rclpy.shutdown()
        return

    # 상시 토픽 스트리밍 시작 (visualizer에서 즉시 확인 가능)
    logger.start_streaming()

    # 5. 지정된 관절 위치(STANDBY_POSJ)로 초기 정렬 이동
    initialize_robot_standby_pose(robot_node, dsr, posj)

    slot_pose = bridge.inspect_slot_pose(INSPECT_SLOT_IDX)
    slot_name = bridge.describe_slot(INSPECT_SLOT_IDX)

    print("\n" + "=" * 70)
    print(" [ 두산 M0609 Z축 비동기 하강 순응제어 & 품질 검사 테스트 시스템 ]")
    if slot_pose is None:
        print(f" - ❌ 검사 슬롯 좌표를 읽지 못했습니다 — {bridge.describe_poses_source()}")
        print("      m0609_syringe_inspection 의 config/poses.yaml 을 확인하세요.")
    else:
        print(f" - 측정 슬롯       : {slot_name} (slot_idx={INSPECT_SLOT_IDX}) "
              f"X={slot_pose[0]:.1f}, Y={slot_pose[1]:.1f}, Z={slot_pose[2]:.1f}")
        print(f" - {bridge.describe_poses_source()}")
    print(f" - 하강 목표 거리   : {DELTA_Z_DOWN:.2f} mm (속도: {PRESS_SPEED:.1f} mm/s)")
    print(f" - Z축 제동 임계치  : |ΔFz| >= {FORCE_LIMIT_Z_N:.1f} N (외력 감시 {FORCE_STALE_S:.1f}s 타임아웃)")
    if bridge.HAVE_JUDGMENT:
        print(f" - 정상 착좌 임계치 : stop_z <= {INSPECTION_LIMITS['z_bottom_threshold']:.1f} mm "
              "(하강 시작점 대비 상대 변위)")
        print(f" - {bridge.describe_param_source()}")
        print(" - [Enter] 키       : 슬롯 상공 이동 -> 하강 -> 접촉/정지 후 5대 품질 판정")
    else:
        print(f" - ⚠ 판정 비활성   : m0609_syringe_inspection import 실패 ({bridge.IMPORT_ERROR})")
        print(" - [Enter] 키       : 하강 순응제어 시작 -> 외력 로깅만 수행")
    print(" - 'q' 입력         : 프로그램 종료")
    print(" - 실시간 토픽      : /m0609/tool_force (상시 100Hz 스트리밍 중)")
    print("=" * 70 + "\n")

    run_count = 0

    try:
        while rclpy.ok():
            try:
                user_input = input(f"[Run #{run_count+1:02d}] Enter를 누르면 동작 시작 ('q' 종료): ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if user_input.lower() in ["q", "quit", "exit"]:
                print("사용자에 의해 프로그램을 종료합니다.")
                break

            run_count += 1
            execute_z_motion_sequence(
                robot_node=robot_node,
                dsr=dsr,
                posx=posx,
                logger=logger,
                run_index=run_count,
            )
            print()

    except KeyboardInterrupt:
        robot_node.get_logger().warn("사용자 중단 (Ctrl+C)")
    finally:
        # 비상 시 순응 제어 안전 해제
        try:
            dsr.release_compliance_ctrl()
        except Exception:
            pass

        logger.shutdown()
        force_node.destroy_node()
        robot_node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
