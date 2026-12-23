"""두산 M0609 독립 외력 수집, 실시간 토픽 발행 및 MoveStop 제동 헬퍼 모듈.

m0609_force_log_test의 ContinuousForcePublisherLogger 구조를 기반으로
DSR 메인 모션 스레드와의 데드락을 원천 차단하고 상시 100Hz로 외력을 수집합니다.
(rt_topic 대신 GetToolForce 서비스 폴링 방식을 사용합니다.)
"""

import math
import threading
import time
from typing import Tuple

from geometry_msgs.msg import WrenchStamped
from dsr_msgs2.srv import MoveStop, GetToolForce
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node


class ContinuousForcePublisherLogger:
    """외력을 상시 100Hz로 수집/발행하며, 최신 외력 상태를 메인 스레드에 제공하는 비차단 로거."""

    def __init__(
        self,
        force_node: Node,
        dr_tool: int = 1,
        rate_hz: float = 100.0,
        topic_name: str = "/m0609/tool_force",
    ):
        self.node = force_node
        self.dr_tool = dr_tool
        self.rate_hz = max(1.0, rate_hz)
        self.topic_name = topic_name

        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)

        # Get namespace which is already '/dsr01'
        ns = self.node.get_namespace()
        if ns == "/":
            ns = "/dsr01"
        ctrl_prefix = f"{ns}/dsr_controller2"
        self.client_get_tool_force = self.node.create_client(
            GetToolForce, f"{ctrl_prefix}/aux_control/get_tool_force"
        )
        self.client_move_stop = self.node.create_client(
            MoveStop, f"{ctrl_prefix}/motion/move_stop"
        )
        self.publisher_ = self.node.create_publisher(
            WrenchStamped, self.topic_name, qos_profile=10
        )

        self._running = False
        self._thread = None
        self._lock = threading.Lock()

        # 최신 외력 데이터 캐시 (fx, fy, fz, f_mag, tx, ty, tz, t_mag)
        self._latest_force: Tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self._have_force = False
        #: 마지막으로 **서비스가 실제로 값을 준** 시각. 캐시가 갱신된 시각이
        #: 아니다 — 폴링이 죽어도 캐시는 계속 재발행되기 때문이다.
        self._t_last_valid: float = 0.0

    def wait_for_services(self, timeout_sec: float = 5.0) -> bool:
        """서비스 연결 확인."""
        self.node.get_logger().info("서비스 서버 연결 확인 중 (get_tool_force, move_stop)...")
        if not self.client_get_tool_force.wait_for_service(timeout_sec=timeout_sec):
            self.node.get_logger().error("get_tool_force 서비스 응답 없음.")
            return False
        if not self.client_move_stop.wait_for_service(timeout_sec=timeout_sec):
            self.node.get_logger().error("move_stop 서비스 응답 없음.")
            return False
        self.node.get_logger().info("컨트롤러 서비스 연결 확인 완료.")
        return True

    def wait_for_force(self, timeout_sec: float = 2.0) -> bool:
        """실측 외력이 한 번이라도 들어올 때까지 기다린다."""
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            with self._lock:
                if self._have_force:
                    return True
            time.sleep(0.01)
        return False

    def start_streaming(self):
        """백그라운드에서 상시 100Hz 서비스 폴링 및 토픽 발행 루프 시작."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._streaming_loop, daemon=True)
        self._thread.start()
        self.node.get_logger().info(f"외력 실시간 수집 준비 (GetToolForce) -> {self.topic_name}")

    def stop_streaming(self):
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def get_latest_force(self) -> Tuple[float, ...]:
        """스레드-세이프하게 최신 외력 튜플 (fx, fy, fz, f_mag, tx, ty, tz, t_mag)을 반환."""
        with self._lock:
            return self._latest_force

    def get_latest_force_z(self) -> float:
        """스레드-세이프하게 최신 Z축 외력 [N] 반환."""
        with self._lock:
            return self._latest_force[2]

    def force_age(self) -> float:
        """마지막 **유효 수신** 이후 지난 시간 [s]. 한 번도 못 받았으면 무한대.

        왜 필요한가
        -----------
        `_streaming_loop` 은 `get_tool_force` 가 실패해도 마지막 값을 100Hz 로
        계속 캐시·발행한다 (WrenchStamped 의 타임스탬프까지 새로 찍는다).
        그래서 서비스가 얼어붙으면 `get_latest_force()` 는 살아 있는 값처럼
        보이고, |ΔFz| 는 상수가 되어 **접촉·과하중 감지가 조용히 무력화된다.**
        힘을 못 보면서 내려가면 안 되므로, 호출부가 이 나이를 보고 멈춘다.
        """
        with self._lock:
            if self._t_last_valid <= 0.0:
                return float("inf")
            return time.time() - self._t_last_valid

    def call_move_stop(self, stop_mode: int = 1) -> bool:
        """로봇 모션 즉시 정지 서비스 비동기 호출 (메인 스레드 블로킹 없음)."""
        req = MoveStop.Request()
        req.stop_mode = int(stop_mode)
        try:
            self.client_move_stop.call_async(req)
            return True
        except Exception as exc:
            self.node.get_logger().error(f"MoveStop 호출 에러: {exc}")
        return False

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
        """100Hz 상시 수집 및 토픽 발행 루프."""
        interval = 1.0 / self.rate_hz
        last_valid_force = None

        while self._running and rclpy.ok():
            loop_start = time.time()

            raw_force = self._get_tool_force_safe(timeout_sec=0.15)
            if raw_force is not None and len(raw_force) >= 6:
                last_valid_force = tuple(float(v) for v in raw_force[:6])
                with self._lock:
                    self._t_last_valid = time.time()

            # 유효한 최신 외력이 있으면 캐시 업데이트 및 토픽 발행
            if last_valid_force is not None:
                fx, fy, fz, tx, ty, tz = last_valid_force
                f_mag = math.sqrt(fx * fx + fy * fy + fz * fz)
                t_mag = math.sqrt(tx * tx + ty * ty + tz * tz)

                with self._lock:
                    self._latest_force = (fx, fy, fz, f_mag, tx, ty, tz, t_mag)
                    self._have_force = True

                try:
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
                except Exception:
                    pass

            elapsed_loop = time.time() - loop_start
            sleep_time = interval - elapsed_loop
            if sleep_time > 0:
                time.sleep(sleep_time)
