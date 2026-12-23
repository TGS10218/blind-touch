#!/usr/bin/env python3
"""5대 품질 판정(Judgment) 노드 및 판정 엔진.

판정 기준:
- Code 0 (OK): 전 구간 정상 마찰력 및 정상 바닥 도달
- Code 1 (Recycle): 실리콘 코팅 부족/불균일 (Glide 저항 또는 Ripple 불량)
- Code 2 (Recycle): 초기 정지마찰 이상 (Break-loose Peak 불량)
- Code 3 (Discard): 내부 이물질 혼입 / 조기 정지 (stop_z > z_bottom_threshold)
- Code 4 (Discard): 배럴 크랙/파손/변형 또는 위험 과하중

테스트 지원:
- `mock_random=True` 설정 시 5대 코드(0~4) 중 랜덤한 결과를 생성하여 반환
"""

from typing import List

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, String

# 판정 로직은 judgment.py 에 있다 — rclpy 없이 import 되어야 해서 떼어냈다.
# 여기서 다시 내보내므로 예전 import 경로(judgment_node.evaluate_inspection,
# judgment_node.DEFAULT_LIMITS)도 여전히 동작한다. 다만 **새 코드는 judgment 를
# 직접 import 할 것** — 이 파일을 거치면 rclpy 가 딸려오고, 이 파일을 고칠 때
# 부르는 쪽이 같이 죽는다. inspection_node 와 웹은 이미 직접 읽는다.
#
# 이 노드 자체는 지금 판정을 하지 않는다. 샘플을 버퍼에 쌓고 슬롯이 바뀌면
# 비울 뿐이고, `pub_result` 와 `limits` 는 만들어만 두고 쓰지 않는다. 실제
# 판정은 inspection_node 가 자기 프로세스에서 evaluate_inspection 을 부른다.
# (알고리즘_순서도.md 는 이 노드가 판정을 발행하는 그림인데 아직 그렇지 않다.)
from m0609_syringe_inspection import contract
from m0609_syringe_inspection.judgment import (  # noqa: F401
    DEFAULT_LIMITS,
    evaluate_inspection,
)


class JudgmentNode(Node):
    """실시간 가압 곡선 수신 및 품질 판정 노드."""

    def __init__(self):
        super().__init__("judgment_node")
        self.declare_parameter("mock_random", False)
        self.declare_parameter("z_bottom_threshold", DEFAULT_LIMITS["z_bottom_threshold"])
        self.declare_parameter("break_loose_min", DEFAULT_LIMITS["break_loose_min"])
        self.declare_parameter("break_loose_max", DEFAULT_LIMITS["break_loose_max"])
        self.declare_parameter("glide_mean_min", DEFAULT_LIMITS["glide_mean_min"])
        self.declare_parameter("glide_mean_max", DEFAULT_LIMITS["glide_mean_max"])
        self.declare_parameter("ripple_pp_max", DEFAULT_LIMITS["ripple_pp_max"])
        self.declare_parameter("force_damage_limit", DEFAULT_LIMITS["force_damage_limit"])

        self.mock_random = bool(self.get_parameter("mock_random").value)
        self.limits = {
            "z_bottom_threshold": float(self.get_parameter("z_bottom_threshold").value),
            "break_loose_min": float(self.get_parameter("break_loose_min").value),
            "break_loose_max": float(self.get_parameter("break_loose_max").value),
            "glide_mean_min": float(self.get_parameter("glide_mean_min").value),
            "glide_mean_max": float(self.get_parameter("glide_mean_max").value),
            "ripple_pp_max": float(self.get_parameter("ripple_pp_max").value),
            "force_damage_limit": float(self.get_parameter("force_damage_limit").value),
        }

        self.current_samples: List[List[float]] = []
        self.current_slot: int = 0

        self.sub_sample = self.create_subscription(
            Float32MultiArray, contract.TOPIC_SAMPLE, self._on_sample, 100
        )
        self.sub_state = self.create_subscription(
            String, contract.TOPIC_STATE, self._on_state, 10
        )
        self.pub_result = self.create_publisher(
            String, contract.TOPIC_RESULT, 10
        )

        if self.mock_random:
            self.get_logger().warn("judgment_node 가 [랜덤 테스트 모드(mock_random=True)]로 동작합니다.")
        else:
            self.get_logger().info("judgment_node 가 초기화되었습니다.")

    def _on_sample(self, msg: Float32MultiArray):
        if len(msg.data) >= 3:
            self.current_samples.append([float(msg.data[0]), float(msg.data[1]), float(msg.data[2])])

    def _on_state(self, msg: String):
        try:
            import json
            data = json.loads(msg.data)
            state = data.get("state")
            slot_idx = data.get("slot_idx", 0)

            # 새 슬롯 검사 시작 시 샘플 버퍼 초기화
            if state == contract.STATE_INSPECTING and slot_idx != self.current_slot:
                self.current_slot = slot_idx
                self.current_samples.clear()
        except Exception:
            pass


def main(args=None):
    rclpy.init(args=args)
    node = JudgmentNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
