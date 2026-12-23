#!/usr/bin/env python3
"""ROS 2 토픽을 asyncio 세계로 옮기는 다리.

주의할 점 두 가지.

1. **rclpy 는 별도 스레드에서 spin 한다.** asyncio 이벤트 루프에서 직접
   spin 하면 웹이 멈춘다.
2. **백엔드는 DSR_ROBOT2 API 를 절대 부르지 않는다.** 그쪽 호출은
   spin_until_future_complete 에 타임아웃이 없어서, 컨트롤러가 응답하지 않으면
   그 스레드가 영원히 멈춘다. 로봇 제어는 inspection_node 가 하고,
   백엔드는 토픽을 듣고 서비스를 부를 뿐이다.
"""

import asyncio
import json
import math
import os
import re
import threading
import time

import rclpy
from geometry_msgs.msg import WrenchStamped
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import JointState
from std_msgs.msg import Float32MultiArray, Float64MultiArray, String
from std_srvs.srv import Trigger

from app import node_contract
from app import gripper_do
from app.motion_log import pick_joints, pick_pose
from app.source import Source, contract

#: 로봇 네임스페이스·토픽 이름의 단일 원천은 app/node_contract.py 다.
#: 그쪽이 m0609_syringe_inspection/contract.py 를 그대로 읽는다.
ROBOT_ID = contract.ROBOT_ID

#: 접촉 게이지용 외력을 WS 로 밀 상한. 원시 스트림은 100Hz 로 오지만,
#: 막대 하나 움직이는 데 브라우저마다 초당 100개의 JSON 이 필요하지 않다.
FORCE_PUB_HZ = float(os.environ.get("FORCE_PUB_HZ", "20"))

#: 텔레메트리를 WS 로 미는 주기 [s]. 예전 HTTP 폴링과 같은 간격.
TELEMETRY_PUB_S = float(os.environ.get("TELEMETRY_PUB_S", "0.5"))

#: 텔레옵 중 이만큼 힘이 걸리면 세운다 [N]. 검사 접촉(1.5N)보다 넉넉하게 —
#: 텔레옵은 손으로 모는 것이라 가감속만으로도 몇 N 은 흔들린다. 목적이
#: "정밀 접촉 감지" 가 아니라 "박기 전에 서기" 다.
TELEOP_CONTACT_N = float(os.environ.get("TELEOP_CONTACT_N", "8.0"))
#: 외력이 이보다 오래 끊기면 접촉 가드를 못 한 것으로 본다 [s].
#: 원천은 rt_topic(고주기)과 get_tool_force 폴링(0.4초) 둘 다 이보다 빠르다.
TELEOP_FORCE_STALE_S = float(os.environ.get("TELEOP_FORCE_STALE_S", "1.0"))
#: 0 으로 두면 외력 없이도 텔레옵을 허용한다. **접촉 가드가 사라진다** —
#: 브링업이 외력을 아예 안 주는 구성에서만, 무엇을 잃는지 알고 끄는 것.
TELEOP_REQUIRE_FORCE = os.environ.get("TELEOP_REQUIRE_FORCE", "1") == "1"

#: 수동 조작(정지·홈·조그)용 컨트롤러 서비스 타입. ws_dsr 를 소싱해야 잡힌다.
#: 없어도 검사 스트림은 동작한다 — 수동 조작만 '미지원' 으로 답한다.
try:
    from dsr_msgs2.srv import MoveJoint, MoveLine, MoveStop
except ImportError:
    MoveJoint = MoveLine = MoveStop = None
try:
    from dsr_msgs2.srv import GetToolForce
except ImportError:
    GetToolForce = None
try:
    from dsr_msgs2.srv import GetRobotState
except ImportError:
    GetRobotState = None
try:
    from dsr_msgs2.srv import GetCtrlBoxDigitalOutput
except Exception:                     # 구버전에 없을 수 있다 — 없으면 폴링만 쉰다
    GetCtrlBoxDigitalOutput = None
try:
    from dsr_msgs2.srv import SetCtrlBoxDigitalOutput
except ImportError:
    SetCtrlBoxDigitalOutput = None
try:
    from dsr_msgs2.srv import GetCurrentPosx
except ImportError:
    GetCurrentPosx = None

from app import teleop_math

#: DR_common2 의 STATE_* 코드. 실기에서 코드가 다르면 숫자도 같이 보여준다.
ROBOT_STATES = {
    0: ("초기화 중", False), 1: ("대기", False), 2: ("이동 중", False),
    3: ("서보 오프", True), 4: ("직접 교시", False), 5: ("안전 정지", True),
    6: ("비상 정지", True), 7: ("호밍", False), 8: ("복구 모드", True),
    9: ("안전 정지", True), 10: ("서보 오프", True),
}

#: 사람이 펜던트로 로봇을 잡고 있는 상태. danger 는 아니지만 **웹이 보낸
#: 명령은 안 먹는다** — 컨트롤러가 제어권을 그쪽에 준 상태다. 그걸 모르면
#: "버튼을 눌렀는데 아무 일도 안 일어난다" 를 겪는다.
#: 4 = 직접 교시(핸드가이딩). 펜던트가 잡고 있다는 가장 확실한 신호다.
PENDANT_STATES = frozenset({4})

#: 관절 소프트 리밋 [±deg]. 한계를 넘기면 컨트롤러가 보호 정지를 걸므로
#: 웹이 먼저 선다. DART 설정이 데이터시트와 다르면 .env 로 맞춘다:
#:   JOINT_LIMITS_DEG=360,95,135,360,135,360
#:   JOINT_LIMIT_MARGIN_DEG=10
try:
    JOINT_LIMITS = tuple(
        float(v) for v in os.environ["JOINT_LIMITS_DEG"].split(","))
    assert len(JOINT_LIMITS) == 6
except (KeyError, ValueError, AssertionError):
    JOINT_LIMITS = teleop_math.JOINT_LIMITS_DEG
try:
    JOINT_MARGIN = float(os.environ["JOINT_LIMIT_MARGIN_DEG"])
except (KeyError, ValueError):
    JOINT_MARGIN = teleop_math.JOINT_MARGIN_DEG

#: 홈 관절 자세 [deg]. m0609_picknplace 의 go_home() 과 같은 값.
HOME_J = [0.0, 0.0, 90.0, 0.0, 90.0, 0.0]
DR_TOOL, DR_MV_REL, DR_ASYNC = 1, 1, 1
DR_BASE = 0           # 베이스 좌표계 — 텔레옵 XY 는 툴 회전과 무관하게 이걸 쓴다
DR_SYNC = 0           # 서비스가 모션 완료까지 기다렸다 응답한다
DR_QSTOP = 1          # quick stop (경로 위 급정지, 서보는 유지)

#: 데모 모션 프리셋.
#:
#: `demo` 는 기존 좌우 스윙을 유지한다.
#: 새 프리셋 셋은 발표에서 "계획된 경로" 로 보이게 하되, 작업 반경을 크게
#: 넓히지 않도록 관절 이동만으로 구성한다.
DEMO_PRESETS = {
    "demo": {
        "title": "클래식 스윙",
        "summary": "홈 → 좌우 스윙 → 홈",
        "eta_s": 8,
        "steps": (
            (HOME_J, "홈"),
            ([20.0, 0.0, 90.0, 0.0, 90.0, 20.0], "좌 스윙"),
            ([-20.0, 0.0, 90.0, 0.0, 90.0, -20.0], "우 스윙"),
            (HOME_J, "홈 복귀"),
        ),
    },
    "demo_infinity": {
        "title": "Infinity Sweep",
        "summary": "좌상 → 중앙 → 우하 → 중앙 → 우상 → 중앙 → 좌하 → 홈",
        "eta_s": 12,
        "steps": (
            (HOME_J, "홈"),
            ([18.0, -8.0, 94.0, 0.0, 84.0, 16.0], "좌상 진입"),
            ([5.0, 0.0, 90.0, 0.0, 90.0, 0.0], "중앙 교차"),
            ([-18.0, 8.0, 86.0, 0.0, 96.0, -16.0], "우하 스윕"),
            ([0.0, 0.0, 90.0, 0.0, 90.0, 0.0], "중앙 교차"),
            ([-18.0, -8.0, 94.0, 0.0, 84.0, -16.0], "우상 스윕"),
            ([-5.0, 0.0, 90.0, 0.0, 90.0, 0.0], "중앙 교차"),
            ([18.0, 8.0, 86.0, 0.0, 96.0, 16.0], "좌하 스윕"),
            (HOME_J, "홈 복귀"),
        ),
    },
    "demo_bow": {
        "title": "Bow + Present",
        "summary": "전진 인사 → 좌우 소개 → 홈",
        "eta_s": 11,
        "steps": (
            (HOME_J, "홈"),
            ([0.0, -12.0, 102.0, 0.0, 78.0, 0.0], "전진"),
            ([0.0, -18.0, 108.0, 0.0, 72.0, 0.0], "인사"),
            ([14.0, -10.0, 96.0, 0.0, 84.0, 12.0], "좌측 소개"),
            ([-14.0, -10.0, 96.0, 0.0, 84.0, -12.0], "우측 소개"),
            ([0.0, -8.0, 94.0, 0.0, 86.0, 0.0], "중앙 정렬"),
            (HOME_J, "홈 복귀"),
        ),
    },
    "demo_showcase": {
        "title": "Inspection Showcase",
        "summary": "좌측 포인트 → 중앙 → 우측 → 반원 복귀",
        "eta_s": 10,
        "steps": (
            (HOME_J, "홈"),
            ([24.0, -6.0, 92.0, 0.0, 88.0, 18.0], "좌측 포인트"),
            ([8.0, -2.0, 90.0, 0.0, 90.0, 6.0], "중앙 포인트"),
            ([-24.0, -6.0, 92.0, 0.0, 88.0, -18.0], "우측 포인트"),
            ([-8.0, 4.0, 94.0, 0.0, 86.0, -6.0], "반원 복귀"),
            (HOME_J, "홈 복귀"),
        ),
    },
}


class _BridgeNode(Node):
    def __init__(self, on_msg):
        super().__init__("web_bridge")
        self.on_msg = on_msg
        self.create_subscription(
            Float32MultiArray, contract.TOPIC_SAMPLE,
            lambda m: on_msg("sample", contract.unpack_sample(m.data)), 100)
        self.create_subscription(
            String, contract.TOPIC_STATE,
            lambda m: on_msg("state", json.loads(m.data)), 10)
        self.create_subscription(
            String, contract.TOPIC_RESULT,
            lambda m: on_msg("result", json.loads(m.data)), 10)
        self.create_subscription(
            String, contract.TOPIC_CONTACT,
            lambda m: on_msg("contact", json.loads(m.data)), 10)

        # 접촉 탐색 중에는 곡선(sample)이 아직 없다. 이 스트림이 없으면
        # 로봇이 내려가는 동안 화면이 빈 채로 있는다.
        self._fz0 = None            # 하강 직전 영점. searching 진입 때 다시 잡는다
        self._last_force_pub = 0.0
        self.create_subscription(
            WrenchStamped, contract.TOPIC_FORCE, self._on_wrench, 20)
        self.cli_start = self.create_client(Trigger, contract.SRV_START)
        self.cli_stop = self.create_client(Trigger, contract.SRV_STOP)

        # 수동 조작 — 컨트롤러 서비스를 직접, 단 반드시 타임아웃을 걸고 부른다.
        # jazzy 의 dsr_controller2 는 서비스를 노드 네임스페이스 아래에 낸다:
        #   /dsr01/dsr_controller2/motion/move_joint   (마스터 PC 에서 확인)
        # rt_topic 경로와 같은 패턴이다 (contract.rt_topic 참고).
        self.cli_move_stop = self.cli_move_joint = self.cli_move_line = None
        if MoveStop is not None:
            base = f"/{ROBOT_ID}/dsr_controller2/motion"
            self.cli_move_stop = self.create_client(MoveStop, f"{base}/move_stop")
            self.cli_move_joint = self.create_client(MoveJoint, f"{base}/move_joint")
            self.cli_move_line = self.create_client(MoveLine, f"{base}/move_line")
        # 그리퍼 — DRL grasp()/release() 와 같은 DO1/DO2 신호를 컨트롤러
        # I/O 서비스로 보낸다 (m0609_picknplace dsr_task.py 와 동일).
        self.cli_set_do = None
        if SetCtrlBoxDigitalOutput is not None:
            self.cli_set_do = self.create_client(
                SetCtrlBoxDigitalOutput,
                f"/{ROBOT_ID}/dsr_controller2/io/set_ctrl_box_digital_output")
        # 그리퍼 **되읽기**. 노드가 dsr_task.grasp() 로 집어도 여기서 잡힌다 —
        # 웹이 보낸 명령만 보던 것이 실습 내내 화면을 얼려놓던 원인이다
        # (app/gripper_do.py).
        self.cli_get_do = None
        if GetCtrlBoxDigitalOutput is not None:
            self.cli_get_do = self.create_client(
                GetCtrlBoxDigitalOutput,
                f"/{ROBOT_ID}/dsr_controller2/io/get_ctrl_box_digital_output")
        # 현재 TCP 포즈 — 티칭 값 복사용. rt_topic 이 꺼져 있어도 posx 가 나온다.
        self.cli_cur_posx = None
        if GetCurrentPosx is not None:
            self.cli_cur_posx = self.create_client(
                GetCurrentPosx,
                f"/{ROBOT_ID}/dsr_controller2/aux_control/get_current_posx")
        # 힘 표시 — rt_topic 은 기동 시점 파라미터라 못 믿는다. 서비스 폴링으로.
        self.cli_tool_force = None
        if GetToolForce is not None:
            self.cli_tool_force = self.create_client(
                GetToolForce,
                f"/{ROBOT_ID}/dsr_controller2/aux_control/get_tool_force")
        # 로봇 상태(비상정지·서보오프·이동중) — 경로가 버전마다 달라
        # 후보를 모두 만들고 준비된 쪽을 쓴다.
        self.cli_robot_state = []
        if GetRobotState is not None:
            for path in (f"/{ROBOT_ID}/dsr_controller2/system/get_robot_state",
                         f"/{ROBOT_ID}/dsr_controller2/aux_control/get_robot_state"):
                self.cli_robot_state.append(
                    self.create_client(GetRobotState, path))

        # 관절 각도 — 웹의 자세 개략도용. ros2_control 이 항상 내보내므로
        # rt_topic 과 달리 별도 파라미터가 필요 없다. 10Hz 로 죽여서 넘긴다.
        self._last_joints = 0.0
        self.create_subscription(
            JointState, f"/{ROBOT_ID}/joint_states",
            self._on_joints, qos_profile_sensor_data)

        # 실시간 힘·위치 표시용. use_rt_topic_pub 이 꺼져 있으면 조용히 빈다.
        self.create_subscription(
            Float64MultiArray, contract.rt_topic(contract.RT_FORCE, ROBOT_ID),
            self._on_rt_force, qos_profile_sensor_data)
        self.create_subscription(
            Float64MultiArray, contract.rt_topic(contract.RT_POSITION, ROBOT_ID),
            lambda m: on_msg("rt_pos", list(m.data)), qos_profile_sensor_data)

    def tare(self):
        """다음 외력 샘플을 영점으로 다시 잡는다. 노드의 Tare 와 같은 기준."""
        self._fz0 = None

    def emit_force(self, fz, f_mag=None):
        """접촉 게이지용 |ΔFz| 를 낸다. 외력이 어디서 오든 여기로 모은다.

        원천이 셋이다 — 하강 노드의 WrenchStamped, 컨트롤러의 rt_topic,
        그리고 느린 서비스 폴링. 어느 하나만 살아 있어도 게이지는 움직여야 한다.
        """
        fz = float(fz)
        if self._fz0 is None:
            self._fz0 = fz
        now = time.monotonic()
        if now - self._last_force_pub < 1.0 / FORCE_PUB_HZ:
            return
        self._last_force_pub = now
        self.on_msg("force", {
            "fz_n": round(fz, 3),
            "delta_fz_n": round(abs(fz - self._fz0), 3),
            "f_mag_n": None if f_mag is None else round(float(f_mag), 3),
        })

    def _on_wrench(self, msg: WrenchStamped):
        f = msg.wrench.force
        self.emit_force(f.z, math.sqrt(f.x * f.x + f.y * f.y + f.z * f.z))

    def _on_rt_force(self, msg):
        data = list(msg.data)
        self.on_msg("rt_force", data)
        if len(data) >= 3:
            self.emit_force(data[2], math.sqrt(sum(v * v for v in data[:3])))

    def _on_joints(self, msg):
        now = time.monotonic()
        if now - self._last_joints < 0.1:      # 10 Hz 상한
            return
        self._last_joints = now
        # 그리퍼(OnRobot) 관절이 같은 토픽에 섞여 들어올 수 있다 (실기에서
        # 14개가 잡힌 사례). 로봇 6축(joint_1~6 꼴)만 추리고 이름순으로 정렬.
        pairs = sorted(zip(msg.name, msg.position))
        robot = [(n, v) for n, v in pairs if re.fullmatch(r"joint_?[1-6]", n)]
        if robot:
            pairs = robot
        self.on_msg("joints",
                    [round(v * 57.29578, 2) for _, v in pairs[:6]])

    def call(self, client, request=None, timeout=3.0):
        """서비스 호출. **반드시 타임아웃을 건다.**

        이 노드는 이미 MultiThreadedExecutor 스레드에서 spin 중이므로 여기서
        spin_once 를 부르면 안 된다 (executor 중복). 응답 콜백은 그 스레드가
        처리하니 future 만 기다리면 된다.
        """
        if client is None:
            return False, "dsr_msgs2 가 없습니다 — ws_dsr 소싱을 확인하세요"
        if not client.wait_for_service(timeout_sec=timeout):
            return False, f"{client.srv_name} 서비스가 없습니다"
        future = client.call_async(request or client.srv_type.Request())
        deadline = time.monotonic() + timeout
        while rclpy.ok() and not future.done():
            if time.monotonic() > deadline:
                future.cancel()
                return False, f"{client.srv_name} 응답 없음 ({timeout}초)"
            time.sleep(0.02)
        res = future.result()
        if res is None:
            return False, "응답 없음"
        return bool(getattr(res, "success", True)), getattr(res, "message", "")


class RosSource(Source):
    #: 조그 축 이름 → posx 인덱스
    _AXIS = {"x": 0, "y": 1, "z": 2}

    def __init__(self):
        super().__init__()
        self.loop = None
        self.telemetry = {}       # rt_topic 최신값. /api/robot/telemetry 가 읽는다
        self.demo = {"running": False, "cancel": False, "step": ""}
        #: 마우스 텔레옵 세션. cmd/target 은 세션 시작점 기준 오프셋 [mm].
        self.teleop = {"active": False, "step": "",
                       "cmd": [0.0, 0.0, 0.0], "target": [0.0, 0.0, 0.0]}
        self._teleop_stop = True
        self._teleop_last_input = 0.0
        #: 마지막으로 **보낸** 그리퍼 명령. 노드가 dsr_task.grasp() 로 집거나
        #: 펜던트로 만지면 그대로 낡는다 — DO 되읽기가 되면 아래를 쓴다.
        self.gripper_state = None
        #: DO 되읽기 결과. (DO1, DO2) 원값과 그걸로 판단한 상태.
        #: closed_pattern 이 없으면 state 는 None 이다 (극성 미확정) — 그래도
        #: raw 가 바뀌는 것으로 **움직였다는 사실**은 안다 (gripper_do.py).
        self.gripper_do = None            # (v1, v2) | None
        self.gripper_do_t = 0.0
        self.gripper_measured = None      # "open" | "closed" | None
        self._grip_closed_pattern = gripper_do.parse_closed_pattern()
        #: 수동 모션 직렬화. 컨트롤러는 async 명령을 큐에 쌓아서, 연타하면
        #: 나중에(데모 스텝 사이에도!) 끼어 나온다 — 실기에서 실제 발생.
        #: 그래서 모션은 전부 sync 로 보내고, 진행 중엔 새 명령을 거부한다.
        self._motion_lock = threading.Lock()
        if not rclpy.ok():
            rclpy.init()
        self.node = _BridgeNode(self._from_ros)
        self.executor = MultiThreadedExecutor()
        self.executor.add_node(self.node)
        self.thread = threading.Thread(target=self.executor.spin, daemon=True)
        self.thread.start()
        self.node.get_logger().info(
            f"웹 브리지 시작 — {contract.TOPIC_SAMPLE} 구독 중")
        #: 힘 표시 폴링 (2.5Hz). 서비스가 없으면 조용히 쉰다 — 표시용일 뿐이다.
        threading.Thread(target=self._poll_force, daemon=True).start()
        threading.Thread(target=self._poll_robot_state, daemon=True).start()
        threading.Thread(target=self._poll_posx, daemon=True).start()
        threading.Thread(target=self._poll_gripper_do, daemon=True).start()
        threading.Thread(target=self._close_motion, daemon=True).start()

    def current_pose(self):
        """지금 쓸 TCP 포즈. 고르는 규칙은 motion_log.pick_pose 에 있다."""
        return pick_pose(self.telemetry, time.time())[0]

    def _close_motion(self):
        """움직임을 한 곳에서 판정한다.

        예전에는 rt_topic 콜백에서 직접 먹였다. 출처가 하나뿐이라 그게 꺼지면
        아무것도 안 잡혔고, 두 출처를 같이 먹이면 값이 미세하게 달라 기준점이
        흔들린다. 그래서 여기서 신선한 쪽 하나만 골라 먹인다.
        """
        while True:
            time.sleep(0.2)
            try:
                busy = node_contract.is_busy(self.latest_state.get("state"))
                pose = self.current_pose()
                # 그 순간의 관절값도 같이 넘긴다. 히스토리에서 자세 개략도를
                # 되살리는 값이다 — TCP 만 남기면 팔 모양은 되돌릴 수 없다.
                joints = pick_joints(self.telemetry, time.time())
                # 그리퍼도 같이. **되읽은 값이면 출처와 무관하게 믿을 수
                # 있다** — 노드가 집은 것도 잡히기 때문이다. 명령 기준일
                # 때만 motion_log 가 웹이 낸 동작으로 제한한다.
                gv = self.gripper_view()
                ev = (self.motion.feed(
                          pose, busy=busy, joints=joints,
                          grip=gv["state"],
                          grip_measured=(gv["source"] == "measured")) if pose
                      else self.motion.tick(busy=busy))
                if ev is None:
                    ev = self.motion.tick(busy=busy)
                if ev and self.loop is not None:
                    asyncio.run_coroutine_threadsafe(
                        self.publish("motion", ev), self.loop)
            except Exception:
                pass          # 감시는 죽지 않는다

    def _from_ros(self, kind, payload):
        """ROS 스레드에서 불린다. 이벤트 루프로 안전하게 넘긴다."""
        if kind == "state" and payload.get("state") == "searching":
            self.node.tare()   # 하강 직전 외력을 영점으로
        if kind == "joints":                  # 자세 개략도 — 최신값 + WS 로도
            self.telemetry.update(joints=payload, t_joints=time.time())
            if self.loop is not None:
                asyncio.run_coroutine_threadsafe(
                    self.publish("joints", payload), self.loop)
            return
        if kind == "rt_force":                # 표시용 최신값. 스트림에는 안 태운다
            self.telemetry.update(force=payload, t_force=time.time())
            return
        if kind == "rt_pos":
            self.telemetry.update(pos=payload, t_pos=time.time())
            return          # 움직임 판정은 _close_motion 이 한 곳에서 한다
        if self.loop is None:
            return
        asyncio.run_coroutine_threadsafe(self.publish(kind, payload), self.loop)

    #: 이 시간(초) 안에 무엇이든 받았으면 컨트롤러에 붙어 있는 것으로 본다.
    #: joint_states 는 브링업이 뜨면 계속 나오고, rt_topic 은 꺼져 있을 수도
    #: 있어서(use_rt_topic_pub) 둘 중 신선한 쪽을 쓴다.
    LINK_FRESH_S = 3.0

    def link_age(self):
        """컨트롤러에서 무엇이든 받은 지 몇 초 됐나. 한 번도 못 받았으면 None."""
        t, now = self.telemetry, time.time()
        stamps = [t[k] for k in ("t_joints", "t_pos", "t_force", "t_posx")
                  if k in t]
        return round(now - max(stamps), 1) if stamps else None

    def pendant_held(self):
        """지금 펜던트가 로봇을 잡고 있나 (직접 교시). 값이 낡았으면 False."""
        t, now = self.telemetry, time.time()
        rs = t.get("robot_state")
        if not rs or "t_rstate" not in t or now - t["t_rstate"] > 4.0:
            return False
        return rs.get("code") in PENDANT_STATES

    def link_up(self):
        """지금 브링업이 어딘가에서 돌고 있나. **누가 띄웠든.**"""
        age = self.link_age()
        return age is not None and age <= self.LINK_FRESH_S

    def telemetry_snapshot(self):
        """화면이 쓰는 로봇 상태 한 장. REST 와 WebSocket 이 같은 것을 본다.

        예전에는 프론트가 이걸 0.5초마다 HTTP 로 물어봤다. 이미 푸시 채널이
        있는데 폴링 루프가 따로 도는 구조라, "연결됨인데 값이 안 바뀐다" 같은
        상태가 생길 수 있었다.
        """
        t, now = self.telemetry, time.time()
        return {
            "force": t.get("force"),
            "pos": t.get("pos"),
            "age_s": round(now - t["t_force"], 2) if "t_force" in t else None,
            "demo": self.demo,
            "joints": t.get("joints"),
            "robot_state": t.get("robot_state"),
            "state_age_s": round(now - t["t_rstate"], 1) if "t_rstate" in t else None,
            "teleop": self.teleop,
            # 되읽기가 되면 그 값을, 아니면 마지막으로 보낸 명령을 준다.
            # source 로 어느 쪽인지 밝힌다 — 화면이 단정하지 않게 (gripper_do.py).
            "gripper": (_g := self.gripper_view())["state"],
            "gripper_source": _g["source"],
            "gripper_do": _g["do"],
            "gripper_pair_ok": _g["pair_ok"],
            "joint_alert": self.joint_alert(),
            "posx": t.get("posx"),
            "posx_age_s": round(now - t["t_posx"], 1) if "t_posx" in t else None,
        }

    async def run(self):
        self.loop = asyncio.get_running_loop()
        # spin 은 스레드가 한다. 이 루프는 텔레메트리를 WS 로 밀 뿐이다.
        while True:
            await asyncio.sleep(TELEMETRY_PUB_S)
            if self.subscribers:         # 보는 사람이 없으면 만들지도 않는다
                await self.publish("telemetry", self.telemetry_snapshot())

    def start(self):
        return self.node.call(self.node.cli_start)

    def stop(self):
        return self.node.call(self.node.cli_stop)

    # ── 수동 조작 ────────────────────────────────────────────────
    # 여기 상수·필드명은 doosan-robot2 (jazzy) 의 dsr_msgs2 기준이다.
    # 필드가 다르면 조용히 죽지 말고 무엇이 다른지 말하게 해뒀다.

    def _motion(self, cli, build, timeout, ok_msg):
        """단발 모션 공통부 — 없으면 거절 · 잠금 · 필드 불일치 · 해제.

        home/jog/press 가 이 뼈대를 각자 복사해 쓰고 있었다. 문구까지 같아서
        한 곳만 고치면 나머지가 조용히 어긋난다.

        데모와 텔레옵은 **일부러 뺐다.** 둘은 여러 스텝에 걸쳐 잠금을 쥐고
        있어야 해서 수명이 다르다 (각자 finally 에서 푼다).
        """
        if cli is None:
            return False, "dsr_msgs2 가 없습니다 — ws_dsr 소싱을 확인하세요"
        if not self._motion_lock.acquire(blocking=False):
            return False, "이전 동작이 아직 진행 중입니다 — 끝나면 다시 누르세요"
        try:
            try:
                req = build()
            except AttributeError as exc:
                return False, f"요청 필드 불일치: {exc}"
            ok, msg = self.node.call(cli, req, timeout=timeout)
            return ok, msg or (ok_msg if ok else "실패")
        finally:
            self._motion_lock.release()

    def estop(self):
        """소프트웨어 비상 정지 — 물리 E-Stop 을 대체하지 않는다.

        ① move_stop(QSTOP) 으로 진행 중인 모션을 즉시 세우고
        ② /inspection/stop 으로 검사 노드가 다음 모션을 못 내게 한다.
        하나가 실패해도 나머지는 시도한다.
        """
        self.demo["cancel"] = True          # 데모 모션 시퀀스부터 끊는다
        self._teleop_stop = True            # 텔레옵 체이스도 다음 스텝을 못 내게
        parts, any_ok = [], False
        if MoveStop is not None:
            try:
                req = MoveStop.Request()
                req.stop_mode = DR_QSTOP
                ok, _ = self.node.call(self.node.cli_move_stop, req, timeout=1.5)
            except AttributeError as exc:
                ok = False
                parts.append(f"MoveStop 필드 불일치: {exc}")
            else:
                parts.append("모션 정지" if ok else "모션 정지 실패(서비스 없음?)")
            any_ok |= ok
        else:
            parts.append("move_stop 불가 — dsr_msgs2 없음")
        ok2, _ = self.node.call(self.node.cli_stop, timeout=1.5)
        parts.append("검사 노드 정지" if ok2 else "검사 노드 응답 없음")
        return (any_ok or ok2), " · ".join(parts)

    def _call_quick(self, cli, req, timeout=0.5):
        """폴링용 짧은 호출. 실패는 None — 표시용이라 조용히 넘긴다."""
        fut = cli.call_async(req)
        deadline = time.monotonic() + timeout
        while not fut.done() and time.monotonic() < deadline:
            time.sleep(0.02)
        return fut.result() if fut.done() else None

    def _poller(self, period, pick_client, request, field, handle, label):
        """텔레메트리 폴러 공통부.

        주기 대기 → 클라이언트 준비 확인 → 짧은 호출 → 필드 꺼내기 →
        없으면 한 번만 경고 → handle() → 예외는 삼킴. 셋이 이걸 각자
        복사해 쓰고 있었다. 새 텔레메트리를 붙일 때 한 줄이면 되게 한다.

        **절대 죽지 않는다.** 전부 표시용이라, 하나가 터져도 나머지 화면은
        살아 있어야 한다.
        """
        warned = False
        while True:
            time.sleep(period)
            try:
                cli = pick_client()
                if cli is None or not cli.service_is_ready():
                    continue
                res = self._call_quick(cli, request())
                if res is None:
                    continue
                value = getattr(res, field, None)
                if value is None:              # srv 필드명이 다른 버전
                    if not warned:
                        warned = True
                        print(f"[bridge] {label} 응답 필드: "
                              f"{[f for f in dir(res) if not f.startswith('_')]}")
                    continue
                handle(value)
            except Exception:
                pass                           # 표시용 — 절대 죽지 않는다

    def _poll_robot_state(self):
        """비상정지·서보오프를 화면이 알아야 한다 (08/21: E-Stop 을 눌렀는데
        웹은 멀쩡해 보였다). get_robot_state 를 1초마다 폴링한다."""
        def store(code):
            label, danger = ROBOT_STATES.get(int(code), (f"상태 {code}", True))
            self.telemetry.update(
                robot_state={"code": int(code), "label": label, "danger": danger},
                t_rstate=time.time())
        self._poller(
            1.0,
            lambda: next((c for c in self.node.cli_robot_state
                          if c.service_is_ready()), None),
            GetRobotState.Request, "robot_state", store, "GetRobotState")

    def _poll_force(self):
        """get_tool_force 를 0.4초마다. 손으로 눌러도 화면 Fz 가 뛰게."""
        def store(force):
            force = list(force)
            self.telemetry.update(force=force, t_force=time.time())
            if len(force) >= 3:   # rt_topic 이 꺼져 있어도 게이지는 살아 있게
                self.node.emit_force(force[2],
                                     math.sqrt(sum(v * v for v in force[:3])))
        self._poller(0.4, lambda: self.node.cli_tool_force,
                     GetToolForce.Request, "tool_force", store, "GetToolForce")

    def _poll_posx(self):
        """현재 TCP 포즈(posx)를 0.5초마다. 티칭 값 복사용 —
        rt_topic 이 꺼져 있어도 웹에서 posx 를 볼 수 있게."""
        def flat(x):
            """버전에 따라 float64[7] 이거나 Float64MultiArray(들)로 온다.
            어떤 꼴이든 펴서 앞 6개(x·y·z·a·b·c)만 쓴다 (7번째는 sol)."""
            data = getattr(x, "data", None)
            if data is not None:
                return [float(v) for v in data]
            if hasattr(x, "__iter__"):
                out = []
                for e in x:
                    out.extend(flat(e))
                return out
            return [float(x)]

        def store(info):
            vals = flat(info)
            if len(vals) >= 6:
                self.telemetry.update(posx=[round(v, 3) for v in vals[:6]],
                                      t_posx=time.time())
        self._poller(0.5, lambda: self.node.cli_cur_posx,
                     GetCurrentPosx.Request, "task_pos_info", store,
                     "GetCurrentPosx")

    def _poll_gripper_do(self):
        """DO1·DO2 를 되읽어 **실제** 개폐를 본다. 0.5초마다.

        `_poller` 를 못 쓴다 — 그 헬퍼는 인자 없는 request 를 가정하는데
        이 서비스는 `index` 가 필요하고, 한 번에 **두 포트**를 봐야 한다
        (그리퍼는 상보 신호로 물린다).

        **절대 죽지 않는다.** 다른 폴러들과 같다 — 표시용이다.
        """
        warned = False
        while True:
            time.sleep(gripper_do.POLL_S)
            try:
                cli = self.node.cli_get_do
                if cli is None or not cli.service_is_ready():
                    continue
                vals = []
                for idx in (gripper_do.DO_INDEX_A, gripper_do.DO_INDEX_B):
                    req = GetCtrlBoxDigitalOutput.Request()
                    req.index = idx
                    res = self._call_quick(cli, req)
                    if res is None:
                        break
                    v = getattr(res, "value", None)
                    if v is None:          # srv 필드명이 다른 버전
                        if not warned:
                            warned = True
                            print("[bridge] GetCtrlBoxDigitalOutput 응답 필드: "
                                  f"{[f for f in dir(res) if not f.startswith('_')]}")
                        break
                    vals.append(int(v))
                if len(vals) != 2:
                    continue
                self.gripper_do = (vals[0], vals[1])
                self.gripper_do_t = time.time()
                self.gripper_measured = gripper_do.classify(
                    vals[0], vals[1], self._grip_closed_pattern)
            except Exception:
                pass                       # 표시용 — 절대 죽지 않는다

    def gripper_view(self):
        """화면·기록이 쓸 그리퍼 값 한 벌. 고르는 규칙은 gripper_do.view 에
        있다 — 여기 두면 rclpy 없이는 테스트가 못 닿는다."""
        return gripper_do.view(self.gripper_do, self.gripper_do_t,
                               self.gripper_measured, self.gripper_state,
                               time.time())

    def demo_motion(self, preset="demo"):
        """데모 모션. 5~12초짜리 시연용 프리셋을 동기 이동으로 재생한다.

        움직임 자체가 데모라서 서비스 응답을 모션 완료까지 기다린다(sync).
        긴급 정지가 cancel 을 세우면 다음 단계로 넘어가지 않는다.
        """
        spec = DEMO_PRESETS.get(preset)
        if spec is None:
            return False, f"{preset}: 모르는 데모 모션입니다"
        title = spec["title"]
        self.motion.note("web", f"데모 모션 — {title}")
        if MoveJoint is None:
            return False, "dsr_msgs2 가 없습니다 — ws_dsr 소싱을 확인하세요"
        if self.demo["running"]:
            return False, "데모 모션이 이미 동작 중입니다"
        if not self._motion_lock.acquire(blocking=False):
            return False, "이전 동작이 아직 진행 중입니다 — 끝나면 다시 누르세요"
        self.demo.update(running=True, cancel=False, step=f"{title} 시작")
        threading.Thread(target=self._demo_run, args=(preset,), daemon=True).start()
        return True, f"데모 모션 시작 — {title} (약 {spec['eta_s']}초)"

    def _demo_run(self, preset):
        spec = DEMO_PRESETS[preset]
        try:
            for pos, label in spec["steps"]:
                if self.demo["cancel"]:
                    self.demo["step"] = "긴급 정지로 중단"
                    return
                self.demo["step"] = label
                try:
                    req = MoveJoint.Request()
                    req.pos = [float(v) for v in pos]
                    req.vel, req.acc = 30.0, 30.0
                    req.sync_type = DR_SYNC     # 완료까지 기다린다
                except AttributeError as exc:
                    self.demo["step"] = f"MoveJoint 필드 불일치: {exc}"
                    return
                ok, msg = self.node.call(self.node.cli_move_joint, req, timeout=15.0)
                if not ok:
                    self.demo["step"] = f"{label} 실패: {msg}"
                    return
            self.demo["step"] = f"{spec['title']} 완료"
        finally:
            self.demo["running"] = False
            self._motion_lock.release()

    def home(self):
        """홈 관절 자세로. m0609_picknplace 의 go_home() 과 같은 자세."""
        self.motion.note("web", "홈 이동")
        def build():
            req = MoveJoint.Request()
            req.pos = HOME_J
            req.vel, req.acc = 20.0, 20.0
            req.sync_type = DR_SYNC    # 모션 완료까지 기다린다 — 큐를 안 만든다
            return req
        return self._motion(self.node.cli_move_joint, build, 25.0, "홈 도착")

    def jog(self, axis, direction, step_mm):
        """툴 기준 한 스텝 상대 이동. 누를 때마다 step_mm 만큼."""
        self.motion.note("web", f"조그 {axis.upper()}{'+' if direction > 0 else '−'} {step_mm:g}mm")
        def build():
            pos = [0.0] * 6
            pos[self._AXIS[axis]] = float(direction) * float(step_mm)
            req = MoveLine.Request()
            req.pos = pos
            req.vel, req.acc = [20.0, 10.0], [20.0, 10.0]
            req.ref = DR_TOOL
            req.mode = DR_MV_REL
            req.sync_type = DR_SYNC    # 완료까지 기다린다 — 큐를 안 만든다
            return req
        return self._motion(
            self.node.cli_move_line, build, 10.0,
            f"{axis.upper()}{'+' if direction > 0 else '-'} {step_mm}mm 완료")

    def press(self, depth_mm=2.0, speed_mms=2.0):
        """툴 +Z 로 천천히 누른다. 방향이 반대면 화면 쪽 부호를 바꾼다."""
        self.motion.note("web", f"미세 가압 {depth_mm:g}mm @ {speed_mms:g}mm/s")
        def build():
            req = MoveLine.Request()
            req.pos = [0.0, 0.0, float(depth_mm), 0.0, 0.0, 0.0]
            req.vel, req.acc = [float(speed_mms), 5.0], [10.0, 5.0]
            req.ref = DR_TOOL
            req.mode = DR_MV_REL
            req.sync_type = DR_SYNC
            return req
        return self._motion(self.node.cli_move_line, build, 15.0,
                            f"누르기 {depth_mm}mm 완료")

    # ── 마우스 텔레옵 — latest-wins chase ────────────────────────────
    # 연속 추종처럼 보이지만 명령은 전부 동기 소스텝이다. 마우스 이벤트를
    # 큐에 넣지 않는다 — 최신 목표 하나만 유지하고, 스텝이 끝날 때마다
    # 그 시점의 목표를 향해 다음 스텝을 간다 (teleop_math 참고).
    # 세션이 도는 동안 _motion_lock 을 잡고 있어 조그·홈·데모와 겹치지 않는다.

    def joint_alert(self):
        """관절이 한계 여유 안이면 경고 문자열, 수신이 없거나 안전하면 None."""
        if time.time() - self.telemetry.get("t_joints", 0) > 2:
            return None
        return teleop_math.joint_limit_alert(
            self.telemetry.get("joints"), JOINT_LIMITS, JOINT_MARGIN)

    def force_stale_reason(self):
        """접촉 가드를 걸 만큼 신선한 외력이 있는가. 있으면 None.

        8N 접촉 정지는 Z 를 열어준 텔레옵의 **유일한** 방어선인데, 조건이
        `if f and ...` 라 외력이 없으면 그냥 거짓이 되어 소리 없이 사라졌다.
        관절 각도는 이미 "수신 끊김 = 정지 사유" 로 다루면서 힘만 예외였다.
        """
        if not TELEOP_REQUIRE_FORCE:
            return None
        if self.latest_force is None:
            return "외력 수신 없음"
        if time.monotonic() - self.latest_force_at > TELEOP_FORCE_STALE_S:
            return "외력 수신 끊김"
        return None

    def teleop_start(self):
        self.motion.note("web", "마우스 텔레옵")
        if MoveLine is None:
            return False, "dsr_msgs2 가 없습니다 — ws_dsr 소싱을 확인하세요"
        if self.teleop["active"]:
            return False, "텔레옵이 이미 동작 중입니다"
        # 관절 각도를 못 보면 한계 가드가 불가능하다 — 아예 시작을 거부한다.
        if time.time() - self.telemetry.get("t_joints", 0) > 2:
            return False, "관절 각도 수신 없음 — 브링업이 준비 완료인지 확인하세요"
        alert = self.joint_alert()
        if alert:
            return False, (f"관절 한계 근접({alert}) — "
                           "조그(1mm)나 홈 이동으로 벗어난 뒤 시작하세요")
        stale = self.force_stale_reason()
        if stale:
            return False, (
                f"{stale} — 접촉 감지({TELEOP_CONTACT_N:.0f}N) 가드가 동작하지 "
                "않아 시작하지 않습니다. 브링업의 get_tool_force / rt_topic 을 "
                "확인하세요 (외력 없이 꼭 써야 하면 TELEOP_REQUIRE_FORCE=0)")
        if not self._motion_lock.acquire(blocking=False):
            return False, "이전 동작이 아직 진행 중입니다 — 끝나면 다시 시도하세요"
        # 세션 시작점이 원점(0,0)이다. 절대 좌표를 묻지 않으므로 위치 서비스가
        # 없어도 되고, 성공한 스텝만 누적하므로 실패한 채 계속 가지 않는다.
        self.teleop.update(active=True, step="대기",
                           cmd=[0.0, 0.0, 0.0], target=[0.0, 0.0, 0.0])
        self.node.tare()   # 이 세션의 접촉 감지 기준을 지금 힘으로 잡는다
        self._teleop_stop = False
        self._teleop_last_input = time.monotonic()
        threading.Thread(target=self._teleop_run, daemon=True).start()
        return True, "텔레옵 시작"

    def teleop_target(self, dx_mm, dy_mm, dz_mm=0.0):
        """최신 목표 갱신 + 데드맨 하트비트. 모션은 체이스 스레드가 낸다."""
        if not self.teleop["active"]:
            return False, "텔레옵이 꺼져 있습니다"
        self.teleop["target"] = list(
            teleop_math.clamp_target(dx_mm, dy_mm, dz_mm))
        self._teleop_last_input = time.monotonic()
        return True, ""

    def teleop_stop(self, reason="정지"):
        self._teleop_stop = True
        if self.teleop["active"]:
            self.teleop["step"] = reason
        return True, reason

    def _teleop_abort_reason(self):
        """세션 중에도 감시한다 — 검사·비상 정지·관절 한계·접촉이 끼어들면 선다."""
        # 검사 중이면 텔레옵을 세운다. 상태 이름 판정은 한 곳에만 둔다 —
        # 여기서 놓치면 검사가 도는 중에 텔레옵이 계속 살아 있게 된다.
        if node_contract.is_busy(self.latest_state.get("state")):
            return "검사 시작됨"
        # 무언가에 닿았다. Z 를 열어준 이상 이 가드가 없으면 웹에서 지그를
        # 부술 수 있다 — 조작자가 화면만 보고 있으면 닿은 줄 모른다.
        # 세션 중에 힘 원천이 죽으면 마지막 값이 영원히 남아 접촉을 절대
        # 못 잡는다. 그래서 신선도부터 본다.
        stale = self.force_stale_reason()
        if stale:
            return stale
        f = self.latest_force
        if f and abs(f.get("delta_fz_n") or 0.0) >= TELEOP_CONTACT_N:
            return f"접촉 감지 |ΔFz| {f['delta_fz_n']:.1f}N"
        rs = self.telemetry.get("robot_state")
        if rs and rs.get("danger") and \
                time.time() - self.telemetry.get("t_rstate", 0) < 5:
            return rs["label"]
        # 관절 한계 — 컨트롤러 보호 정지가 걸리기 전에 웹이 먼저 선다.
        # 각도 수신이 끊기면 가드를 못 하므로 그것도 정지 사유다.
        if time.time() - self.telemetry.get("t_joints", 0) > 2:
            return "관절 각도 수신 끊김"
        alert = teleop_math.joint_limit_alert(
            self.telemetry.get("joints"), JOINT_LIMITS, JOINT_MARGIN)
        if alert:
            return f"관절 한계 근접 {alert}"
        return None

    def _teleop_run(self):
        try:
            while not self._teleop_stop:
                reason = self._teleop_abort_reason()
                if reason:
                    self.teleop["step"] = f"{reason} — 자동 정지"
                    return
                if time.monotonic() - self._teleop_last_input \
                        > teleop_math.WATCHDOG_S:
                    self.teleop["step"] = "입력 끊김 — 자동 정지"
                    return
                step = teleop_math.chase_step(self.teleop["cmd"],
                                              self.teleop["target"])
                if step is None:
                    self.teleop["step"] = "목표 도달"
                    time.sleep(0.05)
                    continue
                try:
                    req = MoveLine.Request()
                    req.pos = [float(step[0]), float(step[1]),
                               float(step[2]), 0.0, 0.0, 0.0]
                    req.vel, req.acc = [40.0, 20.0], [40.0, 20.0]
                    req.ref = DR_BASE
                    req.mode = DR_MV_REL
                    req.sync_type = DR_SYNC   # 완료까지 기다린다 — 큐를 안 만든다
                except AttributeError as exc:
                    self.teleop["step"] = f"MoveLine 필드 불일치: {exc}"
                    return
                ok, msg = self.node.call(self.node.cli_move_line, req,
                                         timeout=6.0)
                if not ok:
                    self.teleop["step"] = f"이동 실패: {msg}"
                    return
                cmd = self.teleop["cmd"]
                self.teleop["cmd"] = [cmd[0] + step[0], cmd[1] + step[1],
                                      cmd[2] + step[2]]
                self.teleop["step"] = "추적 중"
        finally:
            self.teleop["active"] = False
            self._teleop_stop = True
            self._motion_lock.release()

    # ── 그리퍼 — DRL grasp()/release() 와 같은 DO1/DO2 신호 ─────────
    # 닫기: DO1 ON·DO2 OFF / 열기: DO1 OFF·DO2 ON (dsr_task.py 와 동일).
    # 모션이 아니라 I/O 라 _motion_lock 을 잡지 않는다 — 텔레옵 드래그 중
    # 우클릭 토글이 이 용도다. 실제 개폐에 1초쯤 걸린다.

    def gripper(self, close):
        if SetCtrlBoxDigitalOutput is None:
            return False, "dsr_msgs2 가 없습니다 — ws_dsr 소싱을 확인하세요"
        pattern = ((1, 1), (2, 0)) if close else ((1, 0), (2, 1))
        for index, value in pattern:
            try:
                req = SetCtrlBoxDigitalOutput.Request()
                req.index = index
                req.value = value
            except AttributeError as exc:
                return False, f"SetCtrlBoxDigitalOutput 필드 불일치: {exc}"
            ok, msg = self.node.call(self.node.cli_set_do, req, timeout=3.0)
            if not ok:
                return False, msg or "디지털 출력 실패"
        self.gripper_state = "closed" if close else "open"
        return True, "그리퍼 닫는 중 (~1초)" if close else "그리퍼 여는 중 (~1초)"
