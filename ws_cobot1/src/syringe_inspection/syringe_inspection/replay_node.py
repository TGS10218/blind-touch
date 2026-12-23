#!/usr/bin/env python3
"""저장된 곡선 CSV 를 실제 검사인 것처럼 토픽으로 흘려보낸다.

두 가지 목적이 있다.

    1. 로봇 없이 개발한다. 웹·판정·이력은 이 노드만 있으면 만들 수 있다.
       실기와 계약(contract.py)이 같으므로 나중에 소스만 바꾸면 된다.
    2. 발표 백업. 당일 로봇이 말을 안 들어도 화면 시연은 그대로 된다.

CSV 가 없어도 돈다. --ros-args -p csv:= 를 비우면 합성 곡선을 만들어 쓴다.

    ros2 run syringe_inspection replay_node
    ros2 run syringe_inspection replay_node --ros-args -p csv:=/tmp/capture.csv -p loop:=true
"""

import os
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, String
from std_srvs.srv import Trigger

from syringe_inspection import contract, curves, metrics


class ReplayNode(Node):
    def __init__(self):
        super().__init__("inspection_replay")
        self.declare_parameter("csv", "")
        self.declare_parameter("rate_hz", 100.0)
        self.declare_parameter("loop", True)
        self.declare_parameter("gap_sec", 2.0)
        self.declare_parameter("autostart", True)

        self.csv_path = str(self.get_parameter("csv").value)
        self.rate_hz = max(1.0, float(self.get_parameter("rate_hz").value))
        self.loop = bool(self.get_parameter("loop").value)
        self.gap_sec = float(self.get_parameter("gap_sec").value)

        self.pub_sample = self.create_publisher(
            Float32MultiArray, contract.TOPIC_SAMPLE, 50)
        self.pub_state = self.create_publisher(String, contract.TOPIC_STATE, 10)
        self.pub_result = self.create_publisher(String, contract.TOPIC_RESULT, 10)

        self.create_service(Trigger, contract.SRV_START, self._on_start)
        self.create_service(Trigger, contract.SRV_STOP, self._on_stop)

        self.running = bool(self.get_parameter("autostart").value)
        self.index = 0
        self.limits = None

        self._load()

    # ── 소스 준비 ─────────────────────────────────────────────────────
    def _load(self):
        log = self.get_logger()
        if self.csv_path:
            if not os.path.exists(self.csv_path):
                log.error(f"CSV 를 찾을 수 없습니다: {self.csv_path}")
                log.error("경로를 비우면 합성 곡선으로 돕니다.")
                self.curves = []
                return
            rows, meta = contract.read_csv(self.csv_path)
            log.info(f"CSV {len(rows)} 샘플 로드 — {self.csv_path}")
            if meta:
                log.info(f"  meta: {meta}")
            self.curves = [("실측", rows)]
        else:
            log.warn("CSV 가 지정되지 않아 **합성 곡선**으로 돕니다.")
            log.warn("실측 데이터가 생기면 -p csv:=<경로> 로 바꾸세요.")
            self.curves = [(name, curves.synth(**kw)) for name, kw in curves.DEMO_SET]

        # 정상으로 표시된 곡선들로 관리한계를 세운다.
        normals = [metrics.compute(c) for name, c in self.curves if name == "정상"]
        if len(normals) >= 2:
            self.limits = metrics.build_limits(normals)
            log.info(f"관리한계 수립 — 정상 {len(normals)}개 기준")
        else:
            log.warn("정상 곡선이 2개 미만이라 판정을 건너뜁니다 (곡선만 발행).")

        log.info(f"발행 주기 {self.rate_hz:.0f} Hz · 곡선 {len(self.curves)}개 · "
                 f"loop={self.loop}")

    # ── 서비스 ────────────────────────────────────────────────────────
    def _on_start(self, req, res):
        self.running = True
        res.success, res.message = True, "리플레이 시작"
        self.get_logger().info(res.message)
        return res

    def _on_stop(self, req, res):
        self.running = False
        self._state("idle")
        res.success, res.message = True, "리플레이 정지"
        self.get_logger().info(res.message)
        return res

    # ── 발행 ──────────────────────────────────────────────────────────
    def _state(self, state, message=""):
        self.pub_state.publish(
            String(data=contract.pack_state(state, self.index, message)))

    def spin_forever(self):
        log = self.get_logger()
        if not self.curves:
            log.error("발행할 곡선이 없습니다.")
            return

        dt = 1.0 / self.rate_hz
        while rclpy.ok():
            if not self.running:
                rclpy.spin_once(self, timeout_sec=0.1)
                continue

            label, curve = self.curves[self.index % len(self.curves)]
            log.info(f"[{self.index}] {label} 곡선 재생 ({len(curve)} 샘플)")

            self._state("pressing", label)
            for row in curve:
                if not rclpy.ok() or not self.running:
                    break
                self.pub_sample.publish(Float32MultiArray(data=row))
                rclpy.spin_once(self, timeout_sec=0.0)
                time.sleep(dt)

            if self.running:
                self._publish_result(curve, label)

            self.index += 1
            if not self.loop and self.index >= len(self.curves):
                log.info("모든 곡선 재생 완료")
                self._state("idle")
                return

            end = time.monotonic() + self.gap_sec
            while rclpy.ok() and time.monotonic() < end:
                rclpy.spin_once(self, timeout_sec=0.05)

    def _publish_result(self, curve, label):
        log = self.get_logger()
        self._state("judging", label)
        try:
            m = metrics.compute(curve)
        except metrics.NotEnoughData as exc:
            log.warn(f"지표 산출 실패: {exc}")
            self._state("error", str(exc))
            return

        if self.limits:
            verdict, reasons = metrics.judge(m, self.limits)
        else:
            verdict, reasons = "ok", ["관리한계 없음 — 판정 생략"]

        self.pub_result.publish(String(data=contract.pack_result(
            index=self.index,
            break_loose_n=round(m["break_loose_n"], 3),
            glide_mean_n=round(m["glide_mean_n"], 3),
            ripple_pp_n=round(m["ripple_pp_n"], 3),
            verdict=verdict,
            reasons=reasons,
            limits=self.limits,
            csv_path=self.csv_path or f"synthetic:{label}",
        )))
        log.info(f"    ① {m['break_loose_n']:.2f} N  ② {m['glide_mean_n']:.2f} N  "
                 f"③ {m['ripple_pp_n']:.2f} N  →  {verdict.upper()}")
        for r in reasons:
            log.info(f"       {r}")


def main(args=None):
    rclpy.init(args=args)
    node = ReplayNode()
    try:
        node.spin_forever()
    except KeyboardInterrupt:
        node.get_logger().warn("사용자 중단")
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
