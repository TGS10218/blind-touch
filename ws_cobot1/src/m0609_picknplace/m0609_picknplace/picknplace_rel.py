#!/usr/bin/env python3
"""실습2 - 상대좌표판.

`reference/m0609_task_20260818_picknplace_2abs.drl` 을 ROS 2 노드로 이식한 것.

실습1과 집는 순서·동작은 완전히 같고, **좌표를 지정하는 방법만 다르다.**
절대좌표로 티칭한 자세는 4번 기어의 pick/place 한 쌍뿐이고, 나머지 1~3번은
그 기준 자세에서 얼마나 떨어져 있는지(오프셋)로 표현한다.

    movel(PICK_ANCHOR, mod=ABS)   # 기준 자세로 간다
    movel(offset,      mod=REL)   # 거기서 오프셋만큼 더 간다

플레이트가 통째로 옮겨지거나 다시 세팅되면 기준 자세 2개만 다시 티칭하면
되고, 기어끼리의 상대 배치(오프셋)는 그대로 쓸 수 있다는 것이 이 방식의 요점.

주의 - 오프셋은 회전 성분까지 티칭펜던트가 **성분별로 뺀 값**이다
(예: PICK_ANCHOR 의 rz 23.27 에 6.47 을 더하면 실습1의 Global_pick1 rz 29.74).
`movel(..., mod=DR_MV_MOD_REL, ref=DR_BASE)` 의 자세 합성 방식이 그 가정과
다르면 실습1과 도달 자세가 어긋날 수 있으니, 처음 돌릴 때 실습1과 같은 곳에
가는지 확인할 것. 원본 DRL도 같은 값을 쓰므로 티칭펜던트에서의 동작과는 같다.

공통 동작(grasp/release/detacting, pick·place 블록)은 dsr_task.RobotOps 에 있다.

DRL 과의 대응:
    Global_pick4 / Global_place4   -> PICK_ANCHOR / PLACE_ANCHOR
    각 블록의 두 번째 movel(REL)   -> PICK_OFFSETS / PLACE_OFFSETS
    4번 기어(오프셋 없는 블록)     -> 오프셋 None
    gLoop... while 루프            -> CYCLES
"""

import rclpy

from m0609_picknplace import poses
from m0609_picknplace.dsr_task import setup_robot_task

CYCLES = 1  # DRL: while gLoop... < 1

# 유일하게 절대좌표로 티칭한 기준 자세 = 중심 기어(4번)의 접근 자세.
# 기준 자세에서의 오프셋. 4번은 기준 자세 그 자체라 상대 이동이 없다(None).
# 원본 DRL도 4번 블록에는 두 번째 movel(REL) 이 없고, 0짜리 movel 은
# 컨트롤러가 거부할 수 있어 그대로 생략한다. 실제 값은 poses.py 에 있다.
PICK_ANCHOR = poses.PICK_ANCHOR      # Global_pick4
PLACE_ANCHOR = poses.PLACE_ANCHOR    # Global_place4
PICK_OFFSETS = poses.PICK_OFFSETS
PLACE_OFFSETS = poses.PLACE_OFFSETS


def main(args=None):
    node, ops = setup_robot_task("m0609_picknplace_rel", args=args)
    if not node:
        return

    last = poses.LAST_GEAR


    try:
        for cycle in range(CYCLES):
            node.get_logger().info(f"사이클 {cycle + 1}/{CYCLES} 시작")

            ops.go_home()
            ops.release()

            for idx, (pick_offset, place_offset) in enumerate(
                zip(PICK_OFFSETS, PLACE_OFFSETS), start=1
            ):
                node.get_logger().info(f"  [{idx}/{last}] pick -> place (상대 오프셋)")
                ops.pick(PICK_ANCHOR, offset=pick_offset)
                if idx == last:
                    ops.place_with_detach(PLACE_ANCHOR, offset=place_offset)
                else:
                    ops.place(PLACE_ANCHOR, offset=place_offset)

            ops.go_home()

        node.get_logger().info("작업 완료")
    except KeyboardInterrupt:
        node.get_logger().warn("사용자 중단")
    finally:
        # Ctrl+C 로 끊었더라도 힘·순응 제어가 켜진 채 남지 않게 한다.
        # 웹의 실습 정지·긴급 정지도 결국 여기로 C-c 를 보낸다.
        ops.release_ctrl()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
