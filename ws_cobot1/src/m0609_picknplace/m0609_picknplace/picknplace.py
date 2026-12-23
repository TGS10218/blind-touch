#!/usr/bin/env python3
"""실습1 - 절대좌표판.

`reference/m0609_task_20260818_picknplace.drl` 을 ROS 2 (doosan-robot2) 노드로
이식한 것. pick 4곳과 place 4곳을 전부 따로 티칭해서 절대좌표로 들고 있다.

원본 DRL은 4개의 pick/place 쌍을 같은 동작으로 반복하면서 코드를 4번 복사해
두었다. 여기서는 좌표만 리스트로 두고 하나의 루프로 처리한다. 마지막
4번째 place 에서만 detacting() 이 추가로 호출되는데, 그 부분만 분기한다.

공통 동작(grasp/release/detacting, pick·place 블록)은 dsr_task.RobotOps 에 있다.

DRL 과의 대응:
    Global_pick1..4 / Global_place1..4  -> PICK_POSES / PLACE_POSES
    grasp() / release()                 -> ops.grasp() / ops.release()
    detacting()                         -> ops.detacting()
    gLoop... while 루프                 -> CYCLES
"""

import rclpy

from m0609_picknplace import poses
from m0609_picknplace.dsr_task import setup_robot_task

CYCLES = 1  # DRL: while gLoop... < 1

# DRL 의 Global_pick1..4 / Global_place1..4. 실제 값은 poses.py 에 있다.
PICK_POSES = poses.PICK_POSES
PLACE_POSES = poses.PLACE_POSES


def main(args=None):
    node, ops = setup_robot_task("m0609_picknplace", args=args)
    if not node:
        return

    last = poses.LAST_GEAR


    try:
        for cycle in range(CYCLES):
            node.get_logger().info(f"사이클 {cycle + 1}/{CYCLES} 시작")

            ops.go_home()
            ops.release()

            for idx, (pick_pose, place_pose) in enumerate(
                zip(PICK_POSES, PLACE_POSES), start=1
            ):
                node.get_logger().info(f"  [{idx}/{last}] pick -> place")
                ops.pick(pick_pose)
                if idx == last:
                    ops.place_with_detach(place_pose)
                else:
                    ops.place(place_pose)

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
