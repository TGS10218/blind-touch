#!/usr/bin/env python3
"""그리퍼의 **실제** 개폐를 컨트롤러 DO 되읽기로 판단한다.

왜 필요한가
    지금까지 웹은 **자기가 보낸 명령**만 알았다 (`ros_bridge.gripper_state`).
    그런데 실습·검사 노드는 웹을 거치지 않고 컨트롤러로 곧장 보낸다
    (`m0609_picknplace/dsr_task.py` grasp/release → `set_digital_output`).
    그래서 로봇이 아무리 열고 닫아도 화면은 미동도 안 했다 — 누가 웹 버튼을
    마지막에 눌러둔 값이 실습 내내 박혀 있었다.

    `GetCtrlBoxDigitalOutput` 은 **누가 시켰든** 지금 나가고 있는 신호를
    돌려준다. 그게 이 모듈이 보는 값이다.

왜 극성을 하드코딩하지 않는가
    두산 srv 문서는 `0 : ON, 1 : OFF` 라고 적고 있는데, 우리 코드는 정반대로
    쓰고 있다:

        dsr_task.py:79          ON, OFF = 1, 0        (DRL 관례)
        ros_bridge.gripper()    닫기 → DO1=1, DO2=0   (서비스 직접 호출)

    `dsr_task` 는 DRL 래퍼(`d.set_digital_output`)를 거치므로 래퍼가 안에서
    뒤집을 수 있고, `ros_bridge` 는 서비스를 직접 부른다. **둘 중 하나는
    틀렸는데 문서만으로는 못 가린다.**

    로봇 옆에서 조작자에게 정반대를 보여주는 것은 아무것도 안 보여주는 것보다
    나쁘다. 그래서 극성이 확정되기 전에는 **"모름"** 으로 둔다 — 이 레포가
    지켜온 규칙 그대로다 (CLAUDE.md, "모르는 것은 모른다고 그린다").

    확정하는 법은 §극성 확정 참고. 한 번 정하면 `GRIPPER_DO_CLOSED` 에
    적어두면 된다.

극성 확정 — 실기에서 한 번, 30초
    사람이 그리퍼를 눈으로 보면서 값을 읽으면 끝난다. 브링업이 떠 있는
    상태에서:

        # 1) 그리퍼를 **닫힌** 상태로 만든다 (펜던트든 웹 버튼이든)
        # 2) 그 상태에서 두 포트를 읽는다
        ros2 service call /dsr01/dsr_controller2/io/get_ctrl_box_digital_output \
            dsr_msgs2/srv/GetCtrlBoxDigitalOutput "{index: 1}"
        ros2 service call /dsr01/dsr_controller2/io/get_ctrl_box_digital_output \
            dsr_msgs2/srv/GetCtrlBoxDigitalOutput "{index: 2}"

    나온 두 `value` 를 순서대로 `backend/.env` 에 적는다:

        GRIPPER_DO_CLOSED=1,0        # ← 닫혔을 때 읽힌 값 그대로

    웹 화면 운전 패널에도 지금 읽히는 값이 그대로 뜨므로, 서비스를 직접
    부르지 않고 화면만 봐도 된다.

    **같이 확인할 것**: 웹의 그리퍼 버튼이 실제로 그 방향으로 움직이는가.
    `ros_bridge.gripper()` 가 서비스에 1=ON 으로 보내는데 두산 문서는
    0=ON 이라고 적고 있어서, 버튼이 반대로 동작할 수 있다. 닫기를 눌러
    실제로 닫히면 문제없고, 열리면 그 함수의 pattern 을 뒤집어야 한다.

ROS 를 import 하지 않는다
    그래야 테스트가 로봇도 ROS 도 없이 돈다. `ros_bridge` 가 이 함수들을
    부른다 — `motion_log.pick_pose` 를 순수 함수로 뺀 것과 같은 이유다.
"""

import os

#: 그리퍼를 물리는 두 신호. `dsr_task.py` grasp/release 와 같은 포트다.
DO_INDEX_A = 1
DO_INDEX_B = 2

#: 폴링 주기 [초]. 실제 개폐에 ~1초 걸리므로 이 정도면 전이를 놓치지 않는다.
#: 컨트롤러에 서비스 호출이 초당 2회 * 2포트 = 4회 늘어난다.
POLL_S = float(os.environ.get("GRIPPER_DO_POLL_S", "0.5"))

#: 읽은 값이 이 시간[초]보다 낡으면 "지금 값" 으로 치지 않는다.
STALE_S = float(os.environ.get("GRIPPER_DO_STALE_S", "3.0"))


def parse_closed_pattern(raw=None):
    """`GRIPPER_DO_CLOSED` 를 (DO1, DO2) 로. 안 정해졌으면 None.

    형식은 `"1,0"` 처럼 쉼표로 두 값. **닫혀 있을 때** 두 포트에서 읽히는
    값을 그대로 적는다 (§극성 확정).

    잘못 적혀 있으면 None 으로 떨어진다 — 화면이 "모름" 이 될 뿐, 반대로
    단정하지는 않는다.
    """
    if raw is None:
        raw = os.environ.get("GRIPPER_DO_CLOSED", "")
    parts = [p.strip() for p in str(raw).split(",")]
    if len(parts) != 2:
        return None
    try:
        a, b = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if a not in (0, 1) or b not in (0, 1) or a == b:
        return None          # 같은 값이면 열림과 구분이 안 된다
    return (a, b)


def classify(do_a, do_b, closed_pattern=None):
    """두 포트의 값 → "closed" · "open" · None(모름).

    None 이 되는 경우가 셋이다. 전부 **모른다고 말해야 하는** 상황이다:

    1. 값이 0/1 이 아니다 (서비스 실패·필드 불일치)
    2. 두 포트가 같다 — 동시 ON 이나 동시 OFF 다. 그리퍼는 상보 신호로
       물리므로 이건 정상 상태가 아니다 (배선·전원 문제일 수 있다)
    3. 극성이 아직 확정되지 않았다 (`closed_pattern` 이 None)

    3번이 중요하다. 값은 읽히는데 어느 쪽이 닫힘인지 모르는 상태다 —
    **바뀌었다는 사실은 확실히 알지만** 이름은 못 붙인다.
    """
    if do_a not in (0, 1) or do_b not in (0, 1):
        return None
    if do_a == do_b:
        return None
    if closed_pattern is None:
        return None
    return "closed" if (do_a, do_b) == tuple(closed_pattern) else "open"


def is_valid_pair(do_a, do_b):
    """극성과 무관하게 **읽기 자체가 성했는지**.

    극성을 몰라도 이건 안다. 값이 유효하고 상보면, 그 쌍이 바뀔 때마다
    그리퍼가 실제로 움직였다는 뜻이다 — 이름을 못 붙일 뿐이다.
    """
    return do_a in (0, 1) and do_b in (0, 1) and do_a != do_b


def label(state, pair_ok):
    """화면에 쓸 한 줄. 셋을 구분한다.

    "모름" 이 두 가지라서 나눈다 — 신호를 못 읽는 것과, 읽히는데 어느 쪽이
    닫힘인지 모르는 것은 조작자가 할 일이 다르다 (전자는 브링업/배선,
    후자는 §극성 확정 한 번).
    """
    if state == "open":
        return "그리퍼 열림"
    if state == "closed":
        return "그리퍼 닫힘"
    if pair_ok:
        return "그리퍼 상태 미확정 (DO 극성 미설정)"
    return "그리퍼 상태 모름"


def view(do_pair, do_t, measured, commanded, now, stale_s=None):
    """화면·기록이 쓸 그리퍼 값 한 벌을 고른다.

    **되읽기가 되면 명령 기준으로 되돌아가지 않는다.** 되읽을 수 있다는 것은
    곧 "명령 기준 값은 못 믿는다" 를 아는 상태이기 때문이다 — 노드가 만진
    것을 웹은 못 봤을 수 있다. 그때 명령값으로 떨어지면 실습 내내 화면이
    얼어 있던 그 상태로 돌아간다. 모르면 모른다고 한다.

    `ros_bridge` 가 아니라 여기 두는 이유: 거기는 `rclpy` 를 import 해서
    ROS 없이는 테스트가 못 닿는다. 실기에서 물린 자리를 테스트로 덮지 못하면
    같은 일이 또 난다 (`motion_log.pick_pose` 와 같은 판단).

    돌려주는 것:
        state     "open" · "closed" · None(모름)
        source    "measured"(DO 되읽기) · "commanded"(웹이 보낸 명령)
        do        [DO1, DO2] 원값. 되읽기가 아니면 None
        pair_ok   극성과 무관하게 읽기가 성했는가
    """
    if stale_s is None:
        stale_s = STALE_S
    fresh = (do_pair is not None
             and len(do_pair) == 2
             and (now - do_t) <= stale_s)
    if fresh:
        a, b = do_pair[0], do_pair[1]
        return {"state": measured, "source": "measured",
                "do": [a, b], "pair_ok": is_valid_pair(a, b)}
    return {"state": commanded, "source": "commanded",
            "do": None, "pair_ok": False}
