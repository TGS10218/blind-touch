#!/usr/bin/env python3
"""두산 M0609 외력 토픽(/m0609/tool_force) 실시간 Matplotlib 시각화 노드."""

from collections import deque
import math
import signal
import threading
import time

from geometry_msgs.msg import WrenchStamped
import matplotlib.animation as animation
import matplotlib.pyplot as plt
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node


class ForceVisualizer(Node):
    """/m0609/tool_force 토픽을 수신하여 큐에 저장하는 ROS 2 Subscriber 노드."""

    def __init__(self):
        super().__init__("force_visualizer")

        # 파라미터 선언 (기본 렌더링 속도: 30.0 FPS)
        self.declare_parameter("render_rate", 30.0)
        self.declare_parameter("window_size", 10.0)
        self.declare_parameter("topic_name", "/m0609/tool_force")

        self.render_rate = float(self.get_parameter("render_rate").value)
        self.window_size = float(self.get_parameter("window_size").value)
        self.topic_name = str(self.get_parameter("topic_name").value)

        if self.render_rate <= 0.0:
            self.render_rate = 30.0
        if self.window_size <= 1.0:
            self.window_size = 10.0

        # 데이터 버퍼 (최대 5000개 보관, 100Hz 기준 50초 분량)
        self.lock = threading.Lock()
        self.times = deque(maxlen=5000)
        self.fx_data = deque(maxlen=5000)
        self.fy_data = deque(maxlen=5000)
        self.fz_data = deque(maxlen=5000)
        self.f_mag_data = deque(maxlen=5000)

        self.tx_data = deque(maxlen=5000)
        self.ty_data = deque(maxlen=5000)
        self.tz_data = deque(maxlen=5000)
        self.t_mag_data = deque(maxlen=5000)

        self.start_time = time.time()
        self.msg_count = 0
        self.latest_force = (0.0, 0.0, 0.0, 0.0)  # fx, fy, fz, f_mag
        self.latest_torque = (0.0, 0.0, 0.0, 0.0)  # tx, ty, tz, t_mag
        self.max_f_mag = 0.0
        self.max_t_mag = 0.0
        self.is_closing = False

        # Subscriber 생성
        self.sub = self.create_subscription(
            WrenchStamped, self.topic_name, self._topic_callback, qos_profile=10
        )

        self.get_logger().info("=== Force Visualizer 노드 시작 ===")
        self.get_logger().info(f" - 구독 토픽: {self.topic_name}")
        self.get_logger().info(f" - 렌더링 주기: {self.render_rate:.1f} FPS (인터벌 {1000.0/self.render_rate:.1f} ms)")
        self.get_logger().info(f" - 슬라이딩 윈도우: 최근 {self.window_size:.1f} 초")

    def _topic_callback(self, msg: WrenchStamped):
        if self.is_closing:
            return

        now = time.time()
        t_rel = now - self.start_time

        fx = float(msg.wrench.force.x)
        fy = float(msg.wrench.force.y)
        fz = float(msg.wrench.force.z)
        f_mag = math.sqrt(fx * fx + fy * fy + fz * fz)

        tx = float(msg.wrench.torque.x)
        ty = float(msg.wrench.torque.y)
        tz = float(msg.wrench.torque.z)
        t_mag = math.sqrt(tx * tx + ty * ty + tz * tz)

        with self.lock:
            self.msg_count += 1
            self.times.append(t_rel)
            self.fx_data.append(fx)
            self.fy_data.append(fy)
            self.fz_data.append(fz)
            self.f_mag_data.append(f_mag)

            self.tx_data.append(tx)
            self.ty_data.append(ty)
            self.tz_data.append(tz)
            self.t_mag_data.append(t_mag)

            self.latest_force = (fx, fy, fz, f_mag)
            self.latest_torque = (tx, ty, tz, t_mag)
            if f_mag > self.max_f_mag:
                self.max_f_mag = f_mag
            if t_mag > self.max_t_mag:
                self.max_t_mag = t_mag


def run_visualizer_gui(node: ForceVisualizer):
    """메인 스레드에서 Matplotlib 실시간 애니메이션 UI를 구동한다."""
    plt.style.use("seaborn-v0_8-whitegrid" if "seaborn-v0_8-whitegrid" in plt.style.available else "default")
    fig, (ax_force, ax_torque) = plt.subplots(2, 1, figsize=(11, 8), sharex=True)
    fig.canvas.manager.set_window_title("Doosan M0609 Tool Force & Torque Realtime Monitor")

    # 상단 Force 라인 정의
    (line_fx,) = ax_force.plot([], [], label="Fx (N)", color="#e74c3c", lw=1.8, alpha=0.9)
    (line_fy,) = ax_force.plot([], [], label="Fy (N)", color="#2ecc71", lw=1.8, alpha=0.9)
    (line_fz,) = ax_force.plot([], [], label="Fz (N)", color="#3498db", lw=1.8, alpha=0.9)
    (line_fmag,) = ax_force.plot(
        [], [], label="|F| Total (N)", color="#e67e22", lw=2.2, ls="--"
    )

    ax_force.set_title("Tool Force (ref: DR_TOOL)", fontsize=13, fontweight="bold")
    ax_force.set_ylabel("Force [N]", fontsize=11)
    ax_force.set_ylim(-15.0, 15.0)
    ax_force.legend(loc="upper right", framealpha=0.9, fontsize=9)
    ax_force.grid(True, linestyle=":", alpha=0.6)

    # 하단 Torque 라인 정의
    (line_tx,) = ax_torque.plot([], [], label="Tx (Nm)", color="#9b59b6", lw=1.8, alpha=0.9)
    (line_ty,) = ax_torque.plot([], [], label="Ty (Nm)", color="#1abc9c", lw=1.8, alpha=0.9)
    (line_tz,) = ax_torque.plot([], [], label="Tz (Nm)", color="#f39c12", lw=1.8, alpha=0.9)
    (line_tmag,) = ax_torque.plot(
        [], [], label="|T| Total (Nm)", color="#d35400", lw=2.2, ls="--"
    )

    ax_torque.set_title("Tool Torque (ref: DR_TOOL)", fontsize=13, fontweight="bold")
    ax_torque.set_xlabel("Elapsed Time [s]", fontsize=11)
    ax_torque.set_ylabel("Torque [Nm]", fontsize=11)
    ax_torque.set_ylim(-3.0, 3.0)
    ax_torque.legend(loc="upper right", framealpha=0.9, fontsize=9)
    ax_torque.grid(True, linestyle=":", alpha=0.6)

    # 하단 상태 대시보드 텍스트 박스
    text_info = fig.text(
        0.02,
        0.015,
        "Waiting for /m0609/tool_force topic streaming...",
        fontsize=9.5,
        family="monospace",
        bbox=dict(boxstyle="round,pad=0.5", facecolor="#f8f9f9", edgecolor="#bdc3c7", alpha=0.95),
    )

    fig.tight_layout(rect=[0, 0.06, 1, 0.98])

    interval_ms = max(15, int(1000.0 / node.render_rate))

    # 창 닫기 이벤트 핸들러
    def on_close(event):
        node.is_closing = True
        plt.close("all")

    fig.canvas.mpl_connect("close_event", on_close)

    # Ctrl+C 시그널 핸들러 (Tkinter 콜백 에러 방지)
    def handle_sigint(signum, frame):
        node.is_closing = True
        plt.close("all")

    signal.signal(signal.SIGINT, handle_sigint)

    def update_plot(frame):
        if node.is_closing or not plt.fignum_exists(fig.number):
            return line_fx, line_fy, line_fz, line_fmag, line_tx, line_ty, line_tz, line_tmag

        with node.lock:
            if not node.times:
                return line_fx, line_fy, line_fz, line_fmag, line_tx, line_ty, line_tz, line_tmag

            t_list = list(node.times)
            fx_list = list(node.fx_data)
            fy_list = list(node.fy_data)
            fz_list = list(node.fz_data)
            fmag_list = list(node.f_mag_data)

            tx_list = list(node.tx_data)
            ty_list = list(node.ty_data)
            tz_list = list(node.tz_data)
            tmag_list = list(node.t_mag_data)

            cur_fx, cur_fy, cur_fz, cur_fmag = node.latest_force
            cur_tx, cur_ty, cur_tz, cur_tmag = node.latest_torque
            max_f = node.max_f_mag
            max_t = node.max_t_mag
            total_msgs = node.msg_count

        current_t = t_list[-1]
        t_min = max(0.0, current_t - node.window_size)
        t_max = max(node.window_size, current_t + 0.5)

        start_idx = 0
        for i, t in enumerate(t_list):
            if t >= t_min:
                start_idx = i
                break

        w_t = t_list[start_idx:]
        w_fx = fx_list[start_idx:]
        w_fy = fy_list[start_idx:]
        w_fz = fz_list[start_idx:]
        w_fmag = fmag_list[start_idx:]

        w_tx = tx_list[start_idx:]
        w_ty = ty_list[start_idx:]
        w_tz = tz_list[start_idx:]
        w_tmag = tmag_list[start_idx:]

        # 라인 데이터 업데이트
        line_fx.set_data(w_t, w_fx)
        line_fy.set_data(w_t, w_fy)
        line_fz.set_data(w_t, w_fz)
        line_fmag.set_data(w_t, w_fmag)

        line_tx.set_data(w_t, w_tx)
        line_ty.set_data(w_t, w_ty)
        line_tz.set_data(w_t, w_tz)
        line_tmag.set_data(w_t, w_tmag)

        # 축 범위 갱신
        ax_force.set_xlim(t_min, t_max)
        ax_torque.set_xlim(t_min, t_max)

        if w_fmag:
            min_val_f = min(min(w_fx), min(w_fy), min(w_fz), -15.0)
            max_val_f = max(max(w_fx), max(w_fy), max(w_fz), max(w_fmag), 15.0)
            margin_f = max(2.0, (max_val_f - min_val_f) * 0.1)
            ax_force.set_ylim(min_val_f - margin_f, max_val_f + margin_f)

        if w_tmag:
            min_val_t = min(min(w_tx), min(w_ty), min(w_tz), -3.0)
            max_val_t = max(max(w_tx), max(w_ty), max(w_tz), max(w_tmag), 3.0)
            margin_t = max(0.5, (max_val_t - min_val_t) * 0.1)
            ax_torque.set_ylim(min_val_t - margin_t, max_val_t + margin_t)

        text_info.set_text(
            f" [STATUS: Streaming #{total_msgs:,}]  t={current_t:.1f}s\n"
            f" Force  : [Fx: {cur_fx:+6.2f}, Fy: {cur_fy:+6.2f}, Fz: {cur_fz:+6.2f}] |F|: {cur_fmag:5.2f} N  (Max Peak: {max_f:5.2f} N)\n"
            f" Torque : [Tx: {cur_tx:+5.2f}, Ty: {cur_ty:+5.2f}, Tz: {cur_tz:+5.2f}] |T|: {cur_tmag:5.2f} Nm (Max Peak: {max_t:5.2f} Nm)"
        )

        return line_fx, line_fy, line_fz, line_fmag, line_tx, line_ty, line_tz, line_tmag

    ani = animation.FuncAnimation(
        fig, update_plot, interval=interval_ms, blit=False, cache_frame_data=False
    )

    try:
        plt.show()
    except (KeyboardInterrupt, Exception):
        pass


def main(args=None):
    rclpy.init(args=args)
    visualizer_node = ForceVisualizer()

    def _spin_worker():
        try:
            rclpy.spin(visualizer_node)
        except (ExternalShutdownException, KeyboardInterrupt, Exception):
            pass

    spin_thread = threading.Thread(target=_spin_worker, daemon=True)
    spin_thread.start()

    try:
        run_visualizer_gui(visualizer_node)
    except KeyboardInterrupt:
        pass
    finally:
        visualizer_node.is_closing = True
        try:
            visualizer_node.destroy_node()
        except Exception:
            pass
        if rclpy.ok():
            try:
                rclpy.shutdown()
            except Exception:
                pass


if __name__ == "__main__":
    main()
