#!/usr/bin/env python3
"""세 실습 노드가 공유하는 로봇 동작 묶음.

`reference/` 의 두 DRL 은 좌표를 어떻게 지정하느냐만 다를 뿐, 그리퍼 제어와
pick/place 블록, `detacting()` 은 완전히 같다. 그 공통 부분을 여기 모았다.

    실습1 picknplace.py       - pick/place 8곳을 전부 절대좌표로 티칭
    실습2 picknplace_rel.py   - 4번 기어 한 쌍만 절대좌표, 나머지는 상대 오프셋
    실습3 picknplace_round.py - 갈 때 절대, 올 때 상대로 왕복

임포트 순서 주의: DSR_ROBOT2 는 임포트 시점에 `DR_init.__dsr__node` 를 잡아간다.
그래서 이 모듈 최상단이 아니라 `RobotOps.__init__()` 안에서 임포트하고,
노드는 반드시 `create_robot_node()` 로 먼저 만들어야 한다.
"""

import sys
import time

import rclpy
import DR_init

# ---------------------------------------------------------------------------
# 로봇 설정 - bringup 시 지정한 값과 맞춰야 한다.
#   ros2 launch m0609_rg2_bringup bringup.launch.py mode:=real \
#       host:=192.168.1.100 port:=12345 model:=m0609
# ---------------------------------------------------------------------------
ROBOT_ID = "dsr01"
ROBOT_MODEL = "m0609"

# DRL 헤더의 속도/가속도 설정. **비율이 아니라 실제 물리 단위**다.
#   VEL_J [deg/s]   ACC_J [deg/s^2]        - movej 에 실린다
#   VEL_X [mm/s]    VEL_R [deg/s]          - movel 병진 / 회전
#   ACC_X [mm/s^2]  ACC_R [deg/s^2]
# 참고: M0609 관절 최대 속도는 J1·J2 150, J3 180, J4~J6 225 [deg/s]
# (doosan-robot2 의 m0609.urdf 기준). 아래 60 deg/s 는 J1·J2 기준 40% 쯤이다.
VEL_J, ACC_J = 60.0, 100.0
VEL_X, VEL_R = 250.0, 80.625
ACC_X, ACC_R = 1000.0, 322.5

# 실행 속도 배율 [%]. 위 값을 그대로 쓰면 100, 절반이면 50.
# 0 은 없다. DSR API 가 vel <= 0 을 에러로 막고, 컨트롤러의
# change_operation_speed() 도 1~100 만 받는다. 멈추려면 Ctrl+C 나 E-Stop.
SPEED_MIN, SPEED_MAX = 1, 100
SPEED_FULL = 100   # 티칭한 속도 그대로
SPEED_DEFAULT = 20  # 프롬프트에서 엔터만 쳤을 때

# 순응 제어 강성 [N/m, N/m, N/m, Nm/rad, Nm/rad, Nm/rad]
STIFFNESS = [3000.0, 3000.0, 3000.0, 200.0, 200.0, 200.0]

# detacting() 전용 강성. 기본값은 위와 같아서 원본 DRL 과 동일하게 동작한다.
#
# **중심 기어가 기울어진 채 끼어서 안 내려가면 여기를 낮춘다.**
# 삽입은 위치를 정확히 맞추는 일이 아니라 부품이 스스로 자리를 찾게 두는 일이다.
# 강성이 높으면 로봇이 티칭한 자세를 고집해서, 조금만 어긋나도 기어가 기운 채
# 버티고 그 상태로 눌러 더 깊이 박힌다. 낮추면 기어가 핀을 따라 미끄러지며
# 스스로 정렬한다.
#
#   [0] [1] X, Y  옆으로 밀릴 수 있어야 한다      3000 -> 500 쯤
#   [2]     Z     눌러야 하므로 높게 유지          3000 그대로
#   [3~5]   회전  기울기를 흡수해야 한다           200 -> 20 쯤  (제일 중요)
#
# 예: [500.0, 500.0, 3000.0, 20.0, 20.0, 20.0]
DETACH_STIFFNESS = [500.0, 500.0, 3000.0, 20.0, 20.0, 20.0]

APPROACH_Z = 100.0     # pick/place 시 하강 깊이 (mm)
DETACH_Z = 80.0        # detacting() 하강 깊이 (mm)
DETACH_FORCE = 10.0    # detacting() 목표 압입력 (N)
DETACH_TIMEOUT = 10.0  # 압입력 대기 최대 시간 (s). 초과하면 경고 후 진행한다.

# detacting() 의 정렬 비틀기. 눌린 상태에서 Z축으로 좌우로 돌려 이를 맞춘다.
# 마지막 중심 기어가 안 들어가면 여기부터 손대면 된다.
#   TWIST_DEG    크게  -> 더 크게 돌린다 (너무 크면 옆 기어를 밀어낸다)
#   TWIST_REPEAT 늘림  -> 더 여러 번 시도
TWIST_DEG = 5.0
TWIST_PERIOD = 1.5
TWIST_REPEAT = 3

# 그리퍼 디지털 출력
ON, OFF = 1, 0

DR_init.__dsr__id = ROBOT_ID
DR_init.__dsr__model = ROBOT_MODEL


class DsrImportError(RuntimeError):
    """DSR_ROBOT2 / DR_common2 를 못 찾았을 때."""


def create_robot_node(name):
    """노드를 만들고 DR_init 에 연결한다. RobotOps() 보다 먼저 불러야 한다.

    speed 파라미터도 여기서 선언한다. 0 이면 실행할 때 물어보고,
    1~100 을 주면 묻지 않고 그대로 쓴다.

        ros2 run m0609_picknplace picknplace --ros-args -p speed:=15
    """
    node = rclpy.create_node(name, namespace=ROBOT_ID)
    node.declare_parameter("speed", 0)
    DR_init.__dsr__node = node
    return node


def ask_speed_percent(node):
    """실행 속도를 물어본다. 1~100 [%] 를 돌려주고, 취소하면 None.

    로봇이 실제로 움직이기 직전에 부르는 안전 게이트다. 속도만 묻는다.

    - `-p speed:=N` 으로 1~100 을 주면 묻지 않고 그대로 쓴다.
    - 표준입력이 터미널이 아니면(파이프·백그라운드) 묻지 못하므로
      SPEED_DEFAULT 로 진행한다. 빠른 값이 조용히 걸리는 일은 없다.
    - Ctrl+C / EOF 는 취소다. None 을 돌려주고 아무 동작도 하지 않는다.
    """
    log = node.get_logger()
    preset = node.get_parameter("speed").value

    if preset:
        if not (SPEED_MIN <= preset <= SPEED_MAX):
            log.error(
                f"speed 파라미터는 {SPEED_MIN}~{SPEED_MAX} 여야 합니다 (받은 값: {preset}). "
                "0 은 정지가 아니라 '실행할 때 물어봄' 입니다."
            )
            return None
        log.info(f"속도 {preset}% - 파라미터로 지정되어 프롬프트를 건너뜁니다")
        return preset

    if not sys.stdin or not sys.stdin.isatty():
        log.warn(
            f"표준입력이 터미널이 아니라 속도를 물어볼 수 없습니다. "
            f"{SPEED_DEFAULT}% 로 진행합니다. 지정하려면 -p speed:=N 을 쓰세요."
        )
        return SPEED_DEFAULT

    print(
        "\n"
        "─────────────────────────────────────────────────────────────\n"
        " 로봇이 실제로 움직입니다. 실행 속도를 정하세요.\n"
        "\n"
        f"   {SPEED_FULL:>3}  = 티칭한 속도 그대로 "
        f"(관절 {VEL_J:g}°/s, 직선 {VEL_X:g}mm/s)\n"
        f"   {SPEED_MIN:>3}  = 그 {SPEED_MIN}%. 가장 느립니다\n"
        "\n"
        " 0 은 없습니다. 멈추려면 Ctrl+C 또는 E-Stop 입니다.\n"
        " 주변에 사람이 없는지, E-Stop 을 누를 수 있는지 확인하세요.\n"
        "─────────────────────────────────────────────────────────────"
    )

    while True:
        try:
            raw = input(
                f"속도 [{SPEED_MIN}-{SPEED_MAX}, 엔터 = {SPEED_DEFAULT}]: "
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            log.warn("취소되었습니다. 로봇을 움직이지 않고 종료합니다.")
            return None

        if not raw:
            return SPEED_DEFAULT

        try:
            value = int(raw)
        except ValueError:
            print(f"  숫자로 입력하세요. ({SPEED_MIN}~{SPEED_MAX})")
            continue

        if value == 0:
            print("  0 은 정지가 아니라 오류입니다. 멈추려면 Ctrl+C 를 쓰세요.")
            continue
        if not (SPEED_MIN <= value <= SPEED_MAX):
            print(f"  {SPEED_MIN}~{SPEED_MAX} 범위로 입력하세요.")
            continue

        return value


class RobotOps:
    """DRL 의 grasp / release / detacting 과 pick·place 블록을 옮긴 것."""

    def __init__(self, node):
        self.node = node
        try:
            import DSR_ROBOT2 as dsr
            from DR_common2 import posj, posx
        except ImportError as exc:
            raise DsrImportError(str(exc)) from exc

        self.dsr = dsr
        self.posj = posj
        self.posx = posx
        self._can_read_force = False  # wait_for_dsr_clients() 에서 정한다

    # -- 서비스 확인 --------------------------------------------------------
    # DSR_ROBOT2 의 API 는 전부 서비스 호출인데 spin_until_future_complete 에
    # 타임아웃이 없다. 없는 서비스를 부르면 요청이 아무 데도 전달되지 않고
    # future 가 영원히 안 끝나서, 노드가 로그 한 줄 없이 멈춘다.
    # 그래서 부르기 전에 실제로 광고되고 있는지 확인한다.

    def _service_names(self):
        return [name for name, _ in self.node.get_service_names_and_types()]

    def _has_service(self, suffix):
        return any(name.endswith(suffix) for name in self._service_names())

    def _controller_alive(self):
        """dsr_controller2 노드가 지금 살아 있는지."""
        return any(
            "dsr_controller2" in name
            for name, _ns in self.node.get_node_names_and_namespaces()
        )

    def wait_for_controller(self, timeout=30.0):
        """브링업의 dsr_controller2 가 올라올 때까지 기다린다.

        **서비스 이름이 아니라 노드가 살아 있는지를 본다.** 서비스 이름은
        노드가 죽은 뒤에도 한동안 그래프에 남는다(유령 항목). 이름만 보고
        판단하면 브링업이 꺼져 있는데도 통과해버리고, 그 다음 단계에서
        원인을 알기 어려운 형태로 실패한다. 실제로 그렇게 헤맸다.
        """
        prefix = f"/{ROBOT_ID}/dsr_controller2/"
        log = self.node.get_logger()
        log.info(f"dsr_controller2 대기 중 (최대 {timeout:.0f}초)...")

        deadline = time.monotonic() + timeout
        while rclpy.ok() and time.monotonic() < deadline:
            if self._controller_alive():
                found = [n for n in self._service_names() if n.startswith(prefix)]
                log.info(f"dsr_controller2 확인 - 서비스 {len(found)}개")
                return True
            rclpy.spin_once(self.node, timeout_sec=0.2)

        ghosts = [n for n in self._service_names() if n.startswith(prefix)]
        others = [
            name for name, _ns in self.node.get_node_names_and_namespaces()
        ]

        if any("controller_manager" in n for n in others):
            # 브링업 프로세스는 살아 있는데 컨트롤러만 없는 상태.
            # 하드웨어(DRCF) 연결에 실패하면 정확히 이 모양이 된다.
            log.error(
                "controller_manager 는 떠 있는데 dsr_controller2 가 없습니다. "
                "브링업이 하드웨어 초기화에 실패한 상태입니다."
            )
            log.error(
                "브링업 로그를 위로 올려 아래를 찾아보세요. "
                "'Connected to DRCF' 가 없으면 로봇/에뮬레이터에 연결되지 않은 것입니다."
            )
            log.error(
                "  Timeout: connect timed out       -> 호스트가 응답 없음 (로봇 전원/랜선)"
            )
            log.error(
                "  Connection refused               -> 호스트는 살아있고 포트가 닫힘 (에뮬레이터 미기동)"
            )
            log.error(
                "  Waiting for data on 'robot_description' 반복 -> 위 실패의 결과"
            )
            log.error(
                "연결을 고친 뒤 **브링업을 다시 띄워야 합니다.** "
                "controller_manager 는 이 상태에서 스스로 회복하지 않습니다."
            )
        else:
            log.error(
                f"dsr_controller2 노드가 {timeout:.0f}초 안에 올라오지 않았습니다. "
                "m0609_rg2_bringup 을 별도 터미널에서 띄워두고, 그 터미널을 "
                "**끄지 말고** 다른 터미널에서 이 노드를 실행하세요."
            )

        if ghosts:
            log.error(
                f"참고: {prefix} 서비스 이름이 {len(ghosts)}개 보이지만 이것은 "
                "죽은 노드가 남긴 흔적입니다. 서비스가 있다고 착각하기 쉽습니다."
            )
        log.error("확인: ros2 node list   (dsr_controller2 가 보여야 합니다)")
        return False

    # 이 노드가 실제로 부르는 DSR API 와, DSR_ROBOT2 가 그때 쓰는 클라이언트.
    # (파이썬 함수 이름과 서비스 이름이 1:1 이 아니다. set_digital_output 은
    #  io/set_ctrl_box_digital_output 을, movej 는 motion/move_joint 를 쓴다.)
    _USED_CLIENTS = (
        ("_ros2_movej", "motion/move_joint"),
        ("_ros2_movel", "motion/move_line"),
        ("_ros2_move_periodic", "motion/move_periodic"),
        ("_ros2_set_ref_coord", "motion/set_ref_coord"),
        ("_ros2_task_compliance_ctrl", "force/task_compliance_ctrl"),
        ("_ros2_release_compliance_ctrl", "force/release_compliance_ctrl"),
        ("_ros2_set_stiffnessx", "force/set_stiffnessx"),
        ("_ros2_set_desired_force", "force/set_desired_force"),
        ("_ros2_release_force", "force/release_force"),
        ("_ros2_check_force_condition", "force/check_force_condition"),
        ("_ros2_set_digital_output", "io/set_ctrl_box_digital_output"),
    )

    def wait_for_dsr_clients(self, timeout=5.0):
        """부를 서비스의 **클라이언트**가 서버와 매칭될 때까지 기다린다.

        wait_for_controller() 는 그래프에 서비스가 '보이는지'만 본다. 그런데
        실제로 요청을 보내는 것은 DSR_ROBOT2 가 임포트 시점에 만들어둔
        클라이언트 객체다. 그래프에 보이는 것과 그 클라이언트가 서버와
        매칭이 끝난 것은 다른 이야기다. 매칭 전에 call_async 를 하면 요청이
        아무 데도 전달되지 않고, spin_until_future_complete 에 타임아웃이
        없어서 그대로 영원히 멈춘다.

        그래서 움직이기 전에 클라이언트별로 wait_for_service() 를 걸어둔다.
        """
        log = self.node.get_logger()
        missing = []

        # 첫 번째만 timeout 만큼 기다린다. 하나가 매칭되면 나머지는 거의 동시에
        # 매칭되므로, 전부 안 될 때 11 x timeout 을 기다리는 낭비를 막는다.
        budget = timeout
        for attr, srv in self._USED_CLIENTS:
            client = getattr(self.dsr, attr, None)
            if client is None:
                missing.append((srv, f"DSR_ROBOT2 에 {attr} 가 없음"))
            elif not client.wait_for_service(timeout_sec=budget):
                missing.append((srv, "준비되지 않음"))
            budget = 0.5  # 두 번째부터는 빠르게 확인만

        if missing:
            log.error(
                f"필요한 서비스 {len(missing)}/{len(self._USED_CLIENTS)} 개가 "
                f"{timeout:.0f}초 안에 준비되지 않아 실행하지 않습니다."
            )
            for srv, why in missing:
                log.error(f"  {srv} - {why}")
            self._diagnose_unavailable()
            return False

        # 진단용. 없어도 동작에는 지장 없으므로 실패해도 넘어간다.
        reader = getattr(self.dsr, "_ros2_get_tool_force", None)
        self._can_read_force = bool(
            reader is not None and reader.wait_for_service(timeout_sec=1.0)
        )
        if not self._can_read_force:
            log.warn("get_tool_force 를 쓸 수 없어 압입력 측정값은 찍지 못합니다.")

        log.info(f"필요한 서비스 {len(self._USED_CLIENTS)}개 준비 완료")
        return True

    def _diagnose_unavailable(self):
        """서비스가 그래프에는 보이는데 클라이언트가 매칭되지 않을 때의 단서.

        가장 흔한 원인 두 가지를 가려내려는 것이다.
          (1) 서비스를 광고하던 노드가 죽어서 그래프 항목만 남은 경우
              -> 노드 목록에 dsr_controller2 가 없다
          (2) 클라이언트와 서버의 메시지 타입이 다른 경우
              (dsr_msgs2 를 서로 다른 워크스페이스에서 가져다 쓸 때)
              -> 광고된 타입과 기대 타입이 다르게 찍힌다
        """
        log = self.node.get_logger()
        prefix = f"/{ROBOT_ID}/dsr_controller2/"

        log.error("--- 진단 ---")

        nodes = [
            f"{ns.rstrip('/')}/{name}"
            for name, ns in self.node.get_node_names_and_namespaces()
        ]
        log.error(f"보이는 노드: {', '.join(nodes) if nodes else '(없음)'}")
        if not any("dsr_controller2" in n for n in nodes):
            log.error(
                "dsr_controller2 노드가 노드 목록에 없습니다. 서비스 이름만 그래프에 "
                "남아 있는 상태로 보입니다. 브링업이 죽지 않았는지 확인하세요."
            )

        graph = dict(self.node.get_service_names_and_types())
        for attr, srv in self._USED_CLIENTS[:3]:
            full = prefix + srv
            client = getattr(self.dsr, attr, None)
            want = getattr(getattr(client, "srv_type", None), "__name__", "?")
            have = graph.get(full)
            if have is None:
                log.error(f"{full} - 그래프에 없음")
            else:
                log.error(f"{full}")
                log.error(f"    광고된 타입 {have}  /  기대 타입 ...{want}")

        log.error(
            "다른 터미널에서 아래를 실행해 보세요. 여기서도 멈추면 컨트롤러 쪽,"
            " 바로 응답이 오면 이 노드 쪽 문제입니다."
        )
        log.error(
            f"  ros2 service call /{ROBOT_ID}/dsr_controller2/system/get_robot_mode"
            " dsr_msgs2/srv/GetRobotMode '{}'"
        )
        log.error("  ros2 node list")
        log.error("  echo $ROS_DOMAIN_ID $RMW_IMPLEMENTATION   # 브링업 터미널과 비교")

    # -- 초기 설정 ----------------------------------------------------------
    def set_singularity_avoidance(self, timeout=10.0):
        """DRL 의 set_singular_handling(DR_AVOID).

        DSR_ROBOT2 의 set_singular_handling() 을 쓰지 않고 서비스를 직접 부른다.
        그 함수가 내부에서 쓰는 spin_until_future_complete 에 타임아웃이 없어서,
        컨트롤러가 응답하지 않으면 로그 한 줄 없이 영원히 멈추기 때문이다.
        여기서는 timeout 초를 기다려보고 응답이 없으면 경고만 남기고 넘어간다.

        참고로 set_singular_handling 과 set_singularity_handling 은 같은
        함수다(후자가 전자를 그대로 부른다). 둘 다 클라이언트
        _ros2_set_singularity_handling 하나, 서비스
        motion/set_singularity_handling 하나를 쓴다. 그래서 이름을 바꿔
        불러본다고 달라지는 것은 없다.
        """
        log = self.node.get_logger()
        client = getattr(self.dsr, "_ros2_set_singularity_handling", None)

        if client is None or not client.wait_for_service(timeout_sec=2.0):
            log.warn(
                "싱귤래리티 회피 설정을 건너뜁니다. "
                "motion/set_singularity_handling 이 준비되지 않았습니다."
            )
            return False

        try:
            from dsr_msgs2.srv import SetSingularityHandling
        except ImportError as exc:
            log.warn(f"싱귤래리티 회피 설정을 건너뜁니다. dsr_msgs2 임포트 실패: {exc}")
            return False

        req = SetSingularityHandling.Request()
        req.mode = self.dsr.DR_AVOID  # 0 = 자동 회피

        log.info(f"  set_singularity_handling(mode={req.mode}) ...")
        future = client.call_async(req)
        rclpy.spin_until_future_complete(self.node, future, timeout_sec=timeout)

        if not future.done():
            future.cancel()
            log.warn(
                f"싱귤래리티 회피 설정에 {timeout:.0f}초 동안 응답이 없어 건너뜁니다. "
                "컨트롤러가 명령을 받을 상태인지 확인하세요 "
                "(브링업 터미널 로그, 로봇 모드, E-Stop)."
            )
            return False

        result = future.result()
        if result is None or not result.success:
            log.warn("싱귤래리티 회피 설정이 거부되었습니다. 그대로 진행합니다.")
            return False
        return True

    def set_speed_profile(self, percent=SPEED_FULL):
        """DRL 파일 하단 전역 코드의 속도·가속도 설정.

        percent 는 1~100 [%]. 티칭값에 그 비율을 곱해서 넣는다.
        가속도도 같은 비율로 줄인다. 속도만 줄이면 가속이 그대로라 저속에서도
        움찔거리기 때문이다(엄밀한 시간 스케일링은 가속을 비율의 제곱으로
        줄이지만, 그러면 저속이 지나치게 굼떠서 선형으로 뒀다).

        set_velj/set_velx 는 서비스 호출이 아니라 DSR_ROBOT2 모듈 전역
        (_g_velj/_g_velx)에 값을 저장할 뿐이고, 그 값이 이후 movej/movel
        요청의 vel·acc 필드에 실린다. 그래서 컨트롤러에 없는 서비스를
        부를 걱정이 없고, 우리 노드의 모든 이동에 그대로 적용된다.

        다만 detacting() 의 move_periodic 은 vel 이 아니라 period 로 속도가
        정해지고, 순응 제어 중 하강은 힘 제어라 이 배율의 영향을 받지 않는다.

        각 단계마다 로그를 찍는다. DSR API 는 없는 서비스를 부르면 타임아웃 없이
        멈추므로, 로그가 어디서 끊겼는지가 곧 원인 지점이다.
        """
        d = self.dsr
        log = self.node.get_logger()

        percent = max(SPEED_MIN, min(SPEED_MAX, int(percent)))
        scale = percent / 100.0

        velj, accj = VEL_J * scale, ACC_J * scale
        velx, velr = VEL_X * scale, VEL_R * scale
        accx, accr = ACC_X * scale, ACC_R * scale

        log.info(
            f"속도 {percent}% - 관절 {velj:.1f}°/s, 직선 {velx:.1f}mm/s "
            f"(티칭값 {VEL_J:g}°/s, {VEL_X:g}mm/s)"
        )

        self.set_singularity_avoidance()
        for label, call in (
            ("set_velj", lambda: d.set_velj(velj)),
            ("set_accj", lambda: d.set_accj(accj)),
            # DRL 의 세 번째 인자(DR_OFF)는 ROS 2 에 없다
            ("set_velx", lambda: d.set_velx(velx, velr)),
            ("set_accx", lambda: d.set_accx(accx, accr)),
        ):
            log.info(f"  {label} ...")
            call()
        log.info("속도 프로파일 설정 완료")

    # -- 기본 이동 ----------------------------------------------------------
    def go_home(self):
        self.dsr.movej(self.posj(0.0, 0.0, 90.0, 0.0, 90.0, 0.0), radius=0.0)

    def move_abs(self, pose):
        """베이스 기준 절대 이동. pose 는 posx 또는 6요소 시퀀스."""
        d = self.dsr
        d.movel(self._as_posx(pose), radius=0.0, ref=d.DR_BASE, mod=d.DR_MV_MOD_ABS)

    def move_rel(self, offset):
        """베이스 기준 상대 이동. offset 은 posx 또는 6요소 시퀀스."""
        d = self.dsr
        d.movel(self._as_posx(offset), radius=0.0, ref=d.DR_BASE, mod=d.DR_MV_MOD_REL)

    def _as_posx(self, value):
        return value if isinstance(value, self.posx) else self.posx(*value)

    def _rel_z(self, dz):
        self.move_rel((0.0, 0.0, dz, 0.0, 0.0, 0.0))

    # -- 그리퍼 -------------------------------------------------------------
    def grasp(self):
        """DRL grasp(): DO1 ON / DO2 OFF"""
        d = self.dsr
        d.set_digital_output(1, ON)
        d.set_digital_output(2, OFF)
        d.wait(1.0)

    def release(self):
        """DRL release(): DO1 OFF / DO2 ON"""
        d = self.dsr
        d.set_digital_output(1, OFF)
        d.set_digital_output(2, ON)
        d.wait(1.0)

    # -- 순응/힘 제어 -------------------------------------------------------
    def _compliance_on(self, stiffness=None):
        self.dsr.task_compliance_ctrl()
        self.dsr.set_stiffnessx(STIFFNESS if stiffness is None else stiffness, time=0.0)

    def force_reached(self):
        """Z축 외력이 DETACH_FORCE 이상인지.

        주의: ROS 2 의 check_force_condition() 은 DRL 과 참거짓이 반대다.
        DSR_ROBOT2.py 가 서비스 응답을 `0 if result.success else -1` 로 바꿔서
        돌려주므로 **조건을 만족하면 0, 아니면 -1** 이다. DRL 처럼
        `if check_force_condition(...)` 로 쓰면 -1 이 참이라 접촉 전에 통과해
        버린다. 반드시 0 과 비교해야 한다.
        """
        d = self.dsr
        return d.check_force_condition(d.DR_AXIS_Z, min=DETACH_FORCE, ref=d.DR_TOOL) == 0

    def _tool_force_z(self):
        """툴 Z축 외력 [N]. 못 읽으면 None. 진단용이라 실패해도 조용히 넘어간다."""
        if not self._can_read_force:
            return None
        try:
            force = self.dsr.get_tool_force(self.dsr.DR_TOOL)
        except Exception:
            return None
        if isinstance(force, (list, tuple)) and len(force) == 6:
            return force[2]
        return None

    def release_ctrl(self, force=True):
        """힘·순응 제어를 best-effort 로 해제하고 기준 좌표계를 되돌린다.

        **Ctrl+C 는 이 프로그램의 공식 정지 수단이다** (ask_speed_percent 안내문).
        웹의 실습 정지·긴급 정지도 tmux 로 C-c 를 보낸다. 그래서 "웹에서 실습
        정지" 라는 정상 경로가 곧 사고 경로였다 — 대기 루프 중에 인터럽트가
        나면 해제가 통째로 건너뛰어져, 로봇이 DETACH_FORCE(10N)로 계속 누르는
        상태 + TOOL 좌표계로 남는다. 검사 노드는 같은 교훈(SAF-04)을 finally 로
        지키는데 이 패키지만 빠져 있었다.

        하나가 실패해도 나머지는 시도한다. 여기서 예외를 올리면 정작 원래
        예외(KeyboardInterrupt)를 덮어쓴다.

        그리퍼는 일부러 건드리지 않는다 — 물건을 문 채 자동으로 열면 떨어뜨린다.
        위험하면 로그만 남기고 사람이 판단한다.
        """
        d = self.dsr
        if d is None:
            return
        log = self.node.get_logger()
        steps = [("순응 제어 해제", lambda: d.release_compliance_ctrl()),
                 ("기준 좌표계 복귀", lambda: d.set_ref_coord(d.DR_BASE))]
        if force:
            steps.insert(0, ("힘 제어 해제", lambda: d.release_force(time=0.0)))
        for what, fn in steps:
            try:
                fn()
            except Exception as exc:      # noqa: BLE001 — 여기서 죽으면 안 된다
                log.error(f"  {what} 실패: {exc}")

    def detacting(self):
        """DRL detacting(): 눌러서 힘을 준 뒤 Z축으로 비틀어 부품을 안착시킨다."""
        d = self.dsr
        d.set_ref_coord(d.DR_TOOL)  # DRL: set_ref_coord(1)
        # 여기부터는 로봇이 힘을 주고 있다. 어떻게 빠져나가든 해제하고 나간다
        # (release_ctrl 주석 참고 — Ctrl+C 가 정상 정지 수단이다).
        try:
            self._compliance_on(DETACH_STIFFNESS)
            self._rel_z(-DETACH_Z)
            d.set_desired_force(
                [0.0, 0.0, DETACH_FORCE, 0.0, 0.0, 0.0],
                [0, 0, 1, 0, 0, 0],
                time=0.0,
                mod=d.DR_FC_MOD_ABS,
            )

            # DRL 의 RepeatNode: 목표 압입력에 도달할 때까지 대기.
            # DRL 은 무한 대기지만 여기서는 서비스 응답이 실패해도 -1 이라
            # 조건 불만족과 구분이 안 되므로 타임아웃을 둔다.
            # 대기하는 동안 실제 Z 외력을 1초마다 찍는다. 삽입이 실패할 때
            # "힘이 안 걸린 것"인지 "걸렸는데 안 들어간 것"인지 가리려면 이 값이 필요하다.
            log = self.node.get_logger()
            deadline = time.monotonic() + DETACH_TIMEOUT
            next_report = time.monotonic()
            last_z = None
            reached = False

            while rclpy.ok():
                if time.monotonic() >= next_report:
                    last_z = self._tool_force_z()
                    if last_z is not None:
                        log.info(f"    Z 외력 {last_z:+.1f} N (목표 {DETACH_FORCE:g} N)")
                    next_report += 1.0

                if self.force_reached():
                    reached = True
                    break
                if time.monotonic() > deadline:
                    break
                d.wait(0.01)

            final_z = self._tool_force_z()
            if reached:
                log.info(
                    f"  접촉 감지 - Z 외력 "
                    f"{'%.1f N' % final_z if final_z is not None else '측정 불가'}"
                )
            else:
                log.warn(
                    f"{DETACH_TIMEOUT:g}초 안에 {DETACH_FORCE:g}N 접촉을 못 잡았습니다. "
                    f"마지막 측정값 "
                    f"{'%.1f N' % final_z if final_z is not None else '측정 불가'}. "
                    "그대로 정렬 동작을 진행합니다."
                )

            log.info(f"  정렬 비틀기 ±{TWIST_DEG:g}° x {TWIST_REPEAT}회 ...")
            d.move_periodic(
                amp=[0.0, 0.0, 0.0, 0.0, 0.0, TWIST_DEG],
                period=[0.0, 0.0, 0.0, 0.0, 0.0, TWIST_PERIOD],
                atime=0.0,
                repeat=TWIST_REPEAT,
                ref=d.DR_BASE,
            )
        finally:
            # 기준 좌표계도 전역 상태라 여기서 되돌려 놓는다.
            self.release_ctrl()

    # -- pick / place -------------------------------------------------------
    # offset 을 주면 절대 이동 뒤에 상대 이동을 한 번 더 한다(실습2).
    # 주지 않으면 절대 이동만 한다(실습1).
    def pick(self, pose, offset=None):
        self.move_abs(pose)
        if offset is not None:
            self.move_rel(offset)
        try:
            self._compliance_on()
            self._rel_z(-APPROACH_Z)
            self.grasp()
        finally:
            # DRL 원본은 상승 '전'에 해제한다. 힘 제어는 안 켰으므로 force=False.
            self.release_ctrl(force=False)
        self._rel_z(APPROACH_Z)

    def place(self, pose, offset=None):
        self.move_abs(pose)
        if offset is not None:
            self.move_rel(offset)
        try:
            self._compliance_on()
            self._rel_z(-APPROACH_Z)
            self.release()
            self._rel_z(APPROACH_Z)     # DRL 원본은 상승 '후'에 해제한다
        finally:
            self.release_ctrl(force=False)

    def place_with_detach(self, pose, offset=None):
        """마지막 place 전용. 순응 제어는 detacting() 안에서 켜고 끈다."""
        self.move_abs(pose)
        if offset is not None:
            self.move_rel(offset)
        self.detacting()
        self.release()
        self._rel_z(APPROACH_Z)
        # DRL 원본에는 여기서 release_compliance_ctrl() 이 한 번 더 있으나,
        # detacting() 에서 이미 해제된 뒤라 의미가 없어 생략했다.


def setup_robot_task(name: str, args=None):
    """노드를 생성하고 컨트롤러 대기 및 속도 설정을 마친 (node, ops)를 반환한다.

    준비 실패나 사용자 취소 시 안전하게 자원을 정리하고 (None, None)을 반환한다.
    """
    rclpy.init(args=args)
    node = create_robot_node(name)

    try:
        ops = RobotOps(node)
    except DsrImportError as exc:
        node.get_logger().error(f"DSR_ROBOT2 임포트 실패: {exc}")
        node.get_logger().error(
            "doosan-robot2 가 설치·소싱되어 있고 m0609_rg2_bringup 이 먼저 실행 중인지 확인하세요."
        )
        rclpy.shutdown()
        return None, None

    if not ops.wait_for_controller() or not ops.wait_for_dsr_clients():
        node.destroy_node()
        rclpy.shutdown()
        return None, None

    speed = ask_speed_percent(node)
    if speed is None:
        node.destroy_node()
        rclpy.shutdown()
        return None, None

    ops.set_speed_profile(speed)
    return node, ops

