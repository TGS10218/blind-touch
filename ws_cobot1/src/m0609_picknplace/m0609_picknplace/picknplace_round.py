#!/usr/bin/env python3
"""실습3 - 왕복. 갈 때는 절대좌표, 올 때는 상대좌표.

실습1과 실습2를 한 프로그램에 이어붙인 것이다.

    1구간  기어 플레이트 -> 조립 플레이트   절대좌표 (실습1 방식)
    2구간  조립 플레이트 -> 기어 플레이트   기준 자세 + 상대 오프셋 (실습2 방식)

같은 자리를 두 가지 방법으로 지정해보고, 두 방법이 정말 같은 곳으로 가는지
눈으로 확인하는 것이 이 실습의 목적이다. 1구간에서 옮겨놓은 기어를 2구간에서
제자리로 되돌리므로, 한 사이클이 끝나면 상태가 처음과 같아진다. 그래서
CYCLES 를 올려서 계속 돌려도 된다.

순서
----
두 플레이트 모두 4번이 중심 기어이고 1·2·3번이 그 둘레에 있다(poses.py 참고).
중심 기어만 바깥 셋과 동시에 맞물리므로, **어느 쪽으로 옮기든 넣는 순서는
1 -> 2 -> 3 -> 4 이고 마지막 4번에만 detacting() 이 붙는다.** 빼는 것은 핀에서
수직으로 들어올리는 것이라 순서에 제약이 없다.

2구간은 집는 곳과 놓는 곳이 1구간과 반대이므로 기준 자세도 맞바꿔 쓴다.

    1구간  pick = PICK_ANCHOR 쪽,   place = PLACE_ANCHOR 쪽
    2구간  pick = PLACE_ANCHOR 쪽,  place = PICK_ANCHOR 쪽
"""

import rclpy

from m0609_picknplace import poses
from m0609_picknplace.dsr_task import setup_robot_task

CYCLES = 1  # 왕복이라 상태가 복원된다. 올려서 반복 실행해도 된다.


def main(args=None):
    node, ops = setup_robot_task("m0609_picknplace_round", args=args)
    if not node:
        return

    log = node.get_logger()
    last = poses.LAST_GEAR

    def outbound():
        """1구간 - 기어 플레이트에서 조립 플레이트로. 좌표 8개를 전부 절대값으로."""
        log.info("[1구간] 기어 -> 조립 플레이트 (절대좌표)")
        for idx, (pick_pose, place_pose) in enumerate(
            zip(poses.PICK_POSES, poses.PLACE_POSES), start=1
        ):
            log.info(f"  [{idx}/{last}] {'중심 기어 - detacting' if idx == last else '바깥 기어'}")
            ops.pick(pick_pose)
            if idx == last:
                ops.place_with_detach(place_pose)
            else:
                ops.place(place_pose)

    def inbound():
        """2구간 - 조립 플레이트에서 기어 플레이트로. 기준 자세 2개 + 오프셋으로.

        집는 쪽이 조립 플레이트라 pick 에 PLACE_ANCHOR/PLACE_OFFSETS 가,
        놓는 쪽이 기어 플레이트라 place 에 PICK_ANCHOR/PICK_OFFSETS 가 들어간다.
        1구간과 짝이 뒤바뀐 것이지 오프셋 값 자체는 그대로다.
        """
        log.info("[2구간] 조립 -> 기어 플레이트 (상대좌표)")
        for idx, (pick_offset, place_offset) in enumerate(
            zip(poses.PLACE_OFFSETS, poses.PICK_OFFSETS), start=1
        ):
            log.info(f"  [{idx}/{last}] {'중심 기어 - detacting' if idx == last else '바깥 기어'}")
            ops.pick(poses.PLACE_ANCHOR, offset=pick_offset)
            if idx == last:
                ops.place_with_detach(poses.PICK_ANCHOR, offset=place_offset)
            else:
                ops.place(poses.PICK_ANCHOR, offset=place_offset)


    try:
        for cycle in range(CYCLES):
            log.info(f"사이클 {cycle + 1}/{CYCLES} 시작")

            ops.go_home()
            ops.release()

            outbound()
            inbound()

            ops.go_home()

        log.info("작업 완료 - 기어가 처음 자리로 돌아왔습니다")
    except KeyboardInterrupt:
        log.warn("사용자 중단")
    finally:
        # Ctrl+C 로 끊었더라도 힘·순응 제어가 켜진 채 남지 않게 한다.
        # 웹의 실습 정지·긴급 정지도 결국 여기로 C-c 를 보낸다.
        ops.release_ctrl()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
