#!/usr/bin/env python3
"""검사 곡선 리플레이 및 테스트 시뮬레이션 노드 (replay_node).

CSV 파일에 저장된 촉각 검사 데이터를 100Hz로 `/inspection/sample` 토픽에 재생하여
웹 대시보드 그래프 및 판정 알고리즘을 테스트할 때 사용합니다.
"""

import os
import time
from typing import List

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, String
from std_srvs.srv import Trigger

from m0609_syringe_inspection import contract


class ReplayNode(Node):
    """CSV 가압 데이터 리플레이어."""

    def __init__(self):
        super().__init__("replay_node")
        self.declare_parameter("csv_path", "")
        self.declare_parameter("playback_rate", 100.0)  # Hz
        self.declare_parameter("loop", False)

        self.csv_path = str(self.get_parameter("csv_path").value)
        self.rate = float(self.get_parameter("playback_rate").value)
        self.loop = bool(self.get_parameter("loop").value)

        self.pub_sample = self.create_publisher(Float32MultiArray, contract.TOPIC_SAMPLE, 100)
        self.pub_state = self.create_publisher(String, contract.TOPIC_STATE, 10)
        self.srv_start = self.create_service(Trigger, "/replay/start", self._on_start)

        self.samples: List[List[float]] = []
        if self.csv_path and os.path.exists(self.csv_path):
            self.samples, _ = contract.read_csv(self.csv_path)
            self.get_logger().info(f"CSV 로드 완료: {len(self.samples)} 개 샘플 ({self.csv_path})")

    def _on_start(self, request, response):
        if not self.samples:
            response.success = False
            response.message = "재생할 샘플 데이터가 없습니다."
            return response

        self.get_logger().info("리플레이 시작...")
        dt = 1.0 / self.rate
        for s in self.samples:
            msg = Float32MultiArray()
            msg.data = s
            self.pub_sample.publish(msg)
            time.sleep(dt)

        response.success = True
        response.message = f"리플레이 완료 (총 {len(self.samples)} 샘플)"
        return response


def main(args=None):
    rclpy.init(args=args)
    node = ReplayNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
