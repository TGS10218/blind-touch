#!/usr/bin/env python3
"""검사 셀 메인 FSM 제어 노드 (inspection_node).

공정:
- 1단계: 전수 전 구간(Full Stroke) 순응 가압 검사 (100Hz 외력 모니터링 & 30N 제동)
- 2단계: 다원화 불량품 선별 배출 (Code 1, 2: Recycle Box / Code 3, 4: Discard Box)
- 3단계: 양품 버퍼 트레이 자동 보충 (빈 슬롯 순응 삽입)
"""

import math
import os
import threading
import time
import traceback
from typing import Dict, List, Optional, Tuple
import yaml
from ament_index_python.packages import get_package_share_directory

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, String
from std_srvs.srv import Trigger

from m0609_syringe_inspection import contract, curves, descent, discharge, poses, replenish
from m0609_syringe_inspection.force_logger import ContinuousForcePublisherLogger
# 판정 로직은 judgment.py 에서 바로 가져온다. judgment_node 를 거치면 그 파일이
# import 사슬에 끼어서, 노드 쪽을 건드릴 때 검사 노드가 같이 죽는다.
# 웹도 같은 이유로 judgment 를 직접 읽는다 (backend/app/node_contract.py:61).
from m0609_syringe_inspection.judgment import (
    DEFAULT_LIMITS,
    DEFAULT_WINDOWS,
    evaluate_inspection,
)
from m0609_syringe_inspection.process_manager import InspectionProcessManager

ROBOT_ID = "dsr01"
Z_AXIS = 2

# 툴 및 TCP 설정 (그리퍼 무게 보상 및 툴 좌표계 설정)
TOOL_NAME = "Tool Weight_1"
TCP_NAME = "GripperDA_v1"

# 순응 제어 강성 [N/m, N/m, N/m, Nm/rad, Nm/rad, Nm/rad]
#
# Z 만 1000 이다. **순응 제어는 저항하는 만큼 뒤쳐진다** — 밀리지 않는 개체를
# 누르면 TCP 가 명령 궤적을 못 따라가고, 명령은 끝났는데 실제로는 덜 내려간다.
#
# 2026-08-26 실측 5개 중 스트로크를 끝까지 돈 것은 코팅 불량 하나뿐이고
# (나머지 넷은 30N 제동), 그 하나가 **명령 127.69mm 에 실제 104.55mm** 였다.
# 23.14mm 뒤쳐진 것이고, 500N/m(=0.5N/mm) 로 환산하면 저항력 11.57N 이다.
# 플런저가 바닥에 닿는 깊이는 실측 110.71mm(정상) ~ 112.02mm(배럴) 이라
# 코팅 불량은 **7.5mm 모자라 끝까지 삽입되지 않았다.**
#
#   500 N/m  -> 뒤쳐짐 23.14mm -> 도달 104.55mm  (바닥까지 -7.47mm, 못 닿음)
#   1000 N/m -> 뒤쳐짐 11.57mm -> 도달 116.12mm  (바닥까지 +4.10mm)
#
# X·Y 는 500 그대로 둔다. 삽입 회전 탐색(peg-in-hole)이 옆으로 물러설 여지를
# 남겨야 하고, 뒤쳐짐이 문제가 되는 축은 누르는 Z 뿐이다.
STIFFNESS = [500.0, 500.0, 1000.0, 200.0, 200.0, 200.0]

#: 티칭된 **완전 삽입 파지 깊이** (슬롯 상공 자세 대비) [mm].
#: 실린지가 끝까지 눌려 슬롯에 제대로 앉아 있을 때 그리퍼가 몸통을 무는 높이다.
#: 파지 확인이 "여기까지는 내려가 본다" 의 기준으로도 쓴다 (_execute_discharge).
#: 바꾸면 inspection_params.yaml 의 insert_search_entry_mm 도 같이 봐야 한다.
TARGET_GRIP_DZ = -133.2


class TransferNotReached(RuntimeError):
    """`moveb` 이송이 마지막 경유점에 도달하지 못했다.

    컨트롤러가 moveb 를 거부하면 로봇은 한 점도 움직이지 않는데 파이썬에는
    예외가 오지 않는다. 그대로 두면 이어지는 `movel` 이 목표까지 직선으로
    가면서 장애물을 관통한다. 2026-08-26 실기에서 이 사슬로 세 번 부딪혔다
    (블렌드 길이 -> 블렌드 각도 -> 도달 불가). 거부 사유는 매번 달랐고 결과는
    같았으므로, 여기서 멈춘다.
    """


class InspectionNode(Node):
    """두산 M0609 협동로봇 실린지 촉각 검사 및 핸들링 시퀀스 노드."""

    def __init__(self):
        super().__init__("inspection_node", namespace=ROBOT_ID)

        # 파라미터 선언
        self.declare_parameter("robot_id", ROBOT_ID)
        self.declare_parameter("dry_run", True)
        self.declare_parameter("mock_random", False)        # 테스트용 랜덤 판정 모드
        self.declare_parameter("position_test_mode", False)  # Z축 하강 제거 및 안전 상공 위치 검증 모드 (true: 검증, false: 실제 공정)
        self.declare_parameter("test_mode_z_offset", 0.0)   # mm (position_test_mode 시 슬롯 정렬 근접 확인용 하강 오프셋)
        self.declare_parameter("dwell_time_sec", 1.5)       # 슬롯별 체류 시간 (초)
        self.declare_parameter("press_speed", 20.0)          # 20.0 mm/s (테스트 스크립트와 동일)
        # 1단계 가압 검측 시에만 적용하는 Y축 위치 오프셋 (mm).
        # 2026-08-27 실기: -10.0 -> -15.0 -> -5.0 (-15 는 한쪽으로 너무 몰렸다).
        self.declare_parameter("press_offset_y", -5.0)
        # 2·3단계 파지 하강 속도. 1단계와 달리 **목표 깊이를 이미 알고** 내려간다
        # (배출은 1단계 실측 stop_z, 보충은 티칭된 TARGET_GRIP_DZ).
        self.declare_parameter("grip_descend_speed", 40.0)   # mm/s
        self.declare_parameter("grip_stuck_force_n", 25.0)   # N (양품 파지 하강 중 걸림 감지 임계치)
        self.declare_parameter("grip_verify_enable", True)   # 파지 후 바닥 터치로 파지 여부(실린지 유무) 검증 활성화
        self.declare_parameter("grip_verify_touch_mm", 15.0)  # mm (파지 확인용 살짝 누름 하강 깊이)
        self.declare_parameter("grip_verify_force_n", 10.0)   # N (파지 확인용 바닥 접촉 판정 외력)

        # 이동 속도. 전에는 하드코딩이거나 전역 기본값(set_velx 150mm/s)이었다.
        self.declare_parameter("approach_speed", 60.0)       # mm/s 슬롯 상공 접근
        self.declare_parameter("transfer_speed", 60.0)       # mm/s 회피 이송 (moveb)
        self.declare_parameter("lift_speed", 60.0)           # mm/s 실린지를 들고 수직 인출
        self.declare_parameter("posj_speed", 60.0)           # deg/s 배출 관절 경로
        self.declare_parameter("force_limit_z", 30.0)        # 제동 외력 임계치 (N)

        # 3단계 보충 — 빈 슬롯 삽입 회전 탐색 (peg-in-hole)
        # 실린지를 끝부분에서 잡으면 파지점 아래가 흔들린다. 핑거 그리퍼는 그
        # 기울기 자유도를 구속하지 못하므로 곧게 내리기만 하면 끝이 트레이 턱에
        # 걸린다. 회전을 미세하게 흔들면 파지점에서 L 만큼 떨어진 실린지 끝이
        # L*sin(θ) 만큼 훑고 지나가면서 입구를 찾는다.
        self.declare_parameter("insert_search_enable", True)
        self.declare_parameter("insert_search_axis", "rx")        # rx | ry | both (툴 기준. 삽입 자세에서 툴 X ≡ 베이스 X)
        self.declare_parameter("insert_search_amp_deg", 2.0)      # 회전 진폭 (deg)
        self.declare_parameter("insert_search_period_sec", 0.6)   # 한 주기 (s)
        self.declare_parameter("insert_search_repeat", 6)         # 반복 횟수
        self.declare_parameter("insert_search_force_n", 8.0)      # 아래로 누르는 힘 (N)
        self.declare_parameter("insert_search_entry_mm", 15.0)    # 슬롯 입구 위 몇 mm 부터 탐색할지
        self.declare_parameter("insert_search_timeout_sec", 25.0) # 삽입 전체 제한 시간 (s)
        self.declare_parameter("insert_seated_tol_mm", 3.0)       # 목표 깊이 도달 판정 허용오차 (mm)
        self.declare_parameter("insert_descend_speed", 15.0)      # 삽입 하강 속도 (mm/s)
        self.declare_parameter("insert_stuck_force_n", 10.0)      # 걸림 판정 외력 (N)
        self.declare_parameter("insert_retract_mm", 10.0)         # 걸렸을 때 빼는 높이 (mm)

        # 조립 불량(Code 2) 강제 조립 — **판정이 아니라 취급이다.**
        # 플런저가 안 밀린 개체는 길어서, 그대로 집으면 배출 이송 중 트레이에
        # 걸린다 (파지 깊이가 1단계 stop_z 에 매여 있어 플런저 머리를 문다).
        # 판정을 확정한 **뒤에** 한 번 더 눌러 넣어 길이를 줄이고 배출한다.
        # 판정 코드는 바뀌지 않는다 — Code 2 는 그대로 재활용 박스로 간다.
        #
        # ① 뚫기   : 힘 제어로 start -> max 까지 step 씩 올리며 민다.
        #            위치 제어(movel)로 내리면 걸린 순간 그대로 멈춰서 조립이
        #            끝나지 않는다 (_insert_with_rotational_search 와 같은 이유).
        # ② 밀어넣기: 뚫린 뒤에는 1단계 가압을 한 번 더 돌린다 (_press_descend).
        #            제동은 force_assembly_press_limit_n — 1단계(force_limit_z)
        #            보다 세야 ① 이 뚫은 만큼을 잴 수 있다.
        self.declare_parameter("force_assembly_enable", True)
        self.declare_parameter("force_assembly_codes", [contract.CODE_RECYCLE_PEAK])
        # 2026-08-27 실기에서 상한 45N 으로는 뚫리지 않아 전 구간을 올렸다.
        self.declare_parameter("force_assembly_force_start_n", 45.0)   # 뚫기 시작 힘 (N)
        self.declare_parameter("force_assembly_force_step_n", 5.0)     # 한 단계 증가폭 (N)
        self.declare_parameter("force_assembly_force_max_n", 60.0)     # 뚫기 상한 (N)
        self.declare_parameter("force_assembly_step_hold_sec", 5.0)    # 한 단계 유지 시간 (s)
        # 이만큼 내려가면 뚫린 것 (mm). 조립부에 **턱이 두 개**라, 3.0 이면 첫
        # 턱만 넘고 끝나서 ② 가 두 번째 턱 앞에서 멈추고 그냥 올라온다.
        #
        # ⚠ **두 곳에서 쓰인다** — ① 의 정지 조건이면서 ② 의 유효성 기준이다.
        #   ① 이 이 값에 닿자마자 멈추므로 ② 의 gained 는 늘 이 값 언저리고,
        #   되튐이 조금만 있어도 "강제 조립 무효" 로 떨어진다.
        self.declare_parameter("force_assembly_breakthrough_mm", 30.0)
        self.declare_parameter("force_assembly_abort_n", 70.0)         # 이 이상 튀면 즉시 중단 (N)
        # ② 밀어넣기의 제동 임계 (N). **force_limit_z(30) 를 쓰면 안 된다** —
        # 30N 에 버티던 개체를 30N 으로 다시 눌러 재는 셈이라, ① 이 아무리
        # 뚫어도 ② 는 늘 같은 자리에서 멈춘다 (2026-08-27 실기: ① 이 3.50mm
        # 내려갔는데 ② 는 1.49mm 만 보고했다).
        self.declare_parameter("force_assembly_press_limit_n", 60.0)
        self.declare_parameter("force_assembly_timeout_sec", 30.0)     # ① 전체 제한 시간 (s)

        # A* 탐색 영역 (min_x, max_x, min_y, max_y). 로봇이 실제로 갈 수 있는
        # 범위여야 한다 — 넓으면 도달 불가 좌표를 내고 moveb 가 통째로 거부된다.
        self.declare_parameter("path_bounds", list(poses.DEFAULT_PATH_BOUNDS))

        # 전 마진 경로가 없을 때만 쓰는 축소 마진. 검사 두 열 사이 중앙처럼
        # 전 마진으로는 통로가 없는 곳을 지나가야 할 때만 쓴다.
        self.declare_parameter("path_fallback_margin_mm", poses.FALLBACK_MARGIN)

        self.declare_parameter("force_stale_s", 0.5)         # 외력 수신이 이만큼 끊기면 못 믿는다 (s)

        # 하강 변위(disp)를 실측 Z 로 잴 주기 [Hz]. **0 = 끔(t × press_speed).**
        # 켜면 판정 축이 바뀐다 — descent.py 의 경고를 먼저 읽을 것.
        self.declare_parameter("disp_read_hz", 0.0)

        # 관리한계 — **판정에 실제로 쓰이는 값이다.** 예전에는 DEFAULT_LIMITS 를
        # 그대로 넘겨서, inspection_params.yaml 을 아무리 튜닝해도 판정이 안
        # 바뀌었다 (값이 우연히 같아 증상이 안 보였을 뿐이다).
        # z_bottom_threshold 도 여기 들어 있다 — 판정과 조기 정지 인터록이
        # 서로 다른 기준을 보면 "판정은 OK 인데 매니저는 폐기" 가 나온다.
        for _key, _default in DEFAULT_LIMITS.items():
            self.declare_parameter(_key, _default)
        self.limits = {k: float(self.get_parameter(k).value) for k in DEFAULT_LIMITS}

        # 지표 창 — **곡선의 어디를 재는가.** 관리한계가 "얼마를 넘으면 NG" 라면
        # 이쪽은 그 숫자를 뽑는 구간이다. 여기가 어긋나면 힘 값은 그대로인데
        # 판정만 달라진다 — 관리한계와 똑같이 yaml 에서 와야 한다.
        # (예전에는 metrics.extract_metrics(samples) 를 인자 없이 불러서 이것만
        #  코드에 박혀 있었다. yaml 에는 "여기가 단일 원천" 이라고 적어두고서.)
        for _key, _default in DEFAULT_WINDOWS.items():
            self.declare_parameter(_key, _default)
        self.windows = {k: self.get_parameter(k).value for k in DEFAULT_WINDOWS}

        self.robot_id = str(self.get_parameter("robot_id").value)
        self.dry_run = bool(self.get_parameter("dry_run").value)
        self.mock_random = bool(self.get_parameter("mock_random").value)
        self.position_test_mode = bool(self.get_parameter("position_test_mode").value)
        self.test_mode_z_offset = float(self.get_parameter("test_mode_z_offset").value)
        self.dwell_time_sec = float(self.get_parameter("dwell_time_sec").value)
        self.press_speed = float(self.get_parameter("press_speed").value)
        self.press_offset_y = float(self.get_parameter("press_offset_y").value)
        self.grip_descend_speed = abs(float(self.get_parameter("grip_descend_speed").value))
        self.grip_stuck_force_n = abs(float(self.get_parameter("grip_stuck_force_n").value))
        self.grip_verify_enable = bool(self.get_parameter("grip_verify_enable").value)
        self.grip_verify_touch_mm = abs(float(self.get_parameter("grip_verify_touch_mm").value))
        self.grip_verify_force_n = abs(float(self.get_parameter("grip_verify_force_n").value))
        self.approach_speed = abs(float(self.get_parameter("approach_speed").value))
        self.transfer_speed = abs(float(self.get_parameter("transfer_speed").value))
        self.lift_speed = abs(float(self.get_parameter("lift_speed").value))
        self.posj_speed = abs(float(self.get_parameter("posj_speed").value))
        self.force_limit_z = float(self.get_parameter("force_limit_z").value)
        self.force_stale_s = float(self.get_parameter("force_stale_s").value)
        self.disp_read_hz = float(self.get_parameter("disp_read_hz").value)
        self.z_bottom_threshold = self.limits["z_bottom_threshold"]

        self.insert_search_enable = bool(self.get_parameter("insert_search_enable").value)
        self.insert_search_axis = str(self.get_parameter("insert_search_axis").value).lower()
        self.insert_search_amp_deg = float(self.get_parameter("insert_search_amp_deg").value)
        self.insert_search_period_sec = float(self.get_parameter("insert_search_period_sec").value)
        self.insert_search_repeat = int(self.get_parameter("insert_search_repeat").value)
        self.insert_search_force_n = abs(float(self.get_parameter("insert_search_force_n").value))
        self.insert_search_entry_mm = abs(float(self.get_parameter("insert_search_entry_mm").value))
        self.insert_search_timeout_sec = float(self.get_parameter("insert_search_timeout_sec").value)
        self.insert_seated_tol_mm = abs(float(self.get_parameter("insert_seated_tol_mm").value))
        self.insert_descend_speed = abs(float(self.get_parameter("insert_descend_speed").value))
        self.insert_stuck_force_n = abs(float(self.get_parameter("insert_stuck_force_n").value))
        self.insert_retract_mm = abs(float(self.get_parameter("insert_retract_mm").value))

        self.force_assembly_enable = bool(self.get_parameter("force_assembly_enable").value)
        self.force_assembly_codes = set(
            int(c) for c in (self.get_parameter("force_assembly_codes").value or [])
        )
        self.force_assembly_force_start_n = abs(float(self.get_parameter("force_assembly_force_start_n").value))
        self.force_assembly_force_step_n = abs(float(self.get_parameter("force_assembly_force_step_n").value))
        self.force_assembly_force_max_n = abs(float(self.get_parameter("force_assembly_force_max_n").value))
        self.force_assembly_step_hold_sec = abs(float(self.get_parameter("force_assembly_step_hold_sec").value))
        self.force_assembly_breakthrough_mm = abs(float(self.get_parameter("force_assembly_breakthrough_mm").value))
        self.force_assembly_abort_n = abs(float(self.get_parameter("force_assembly_abort_n").value))
        self.force_assembly_timeout_sec = abs(float(self.get_parameter("force_assembly_timeout_sec").value))
        self.force_assembly_press_limit_n = abs(
            float(self.get_parameter("force_assembly_press_limit_n").value))

        # 뚫는 힘이 제동 임계보다 낮으면 ② 로 넘어가기 전에 1단계가 이미 멈춘
        # 그 힘으로 다시 미는 셈이라 아무것도 못 뚫는다. 조용히 실패하므로 막는다.
        if self.force_assembly_enable and self.force_assembly_force_start_n <= self.force_limit_z:
            self.get_logger().warn(
                f"force_assembly_force_start_n({self.force_assembly_force_start_n:.1f}N) 이 "
                f"제동 임계 force_limit_z({self.force_limit_z:.1f}N) 이하입니다 — "
                "1단계가 이미 멈춘 힘이라 뚫리지 않습니다."
            )
        if self.force_assembly_force_start_n > self.force_assembly_force_max_n:
            self.get_logger().warn(
                f"force_assembly_force_start_n({self.force_assembly_force_start_n:.1f}N) 이 "
                f"상한 force_assembly_force_max_n({self.force_assembly_force_max_n:.1f}N) 보다 큽니다 — "
                "단계 루프가 한 번도 돌지 않아 강제 조립이 조용히 실패합니다."
            )
        if self.force_assembly_force_max_n >= self.force_assembly_abort_n:
            self.get_logger().warn(
                f"force_assembly_force_max_n({self.force_assembly_force_max_n:.1f}N) 이 "
                f"중단선 force_assembly_abort_n({self.force_assembly_abort_n:.1f}N) 이상입니다 — "
                "뚫기 마지막 단계가 스스로 중단을 부릅니다."
            )
        # ② 가 1단계와 같은 힘에서 멈추면 "얼마나 더 들어갔나" 를 못 잰다.
        # ① 이 뚫은 만큼이 통째로 안 보이고 강제 조립이 매번 무효로 끝난다.
        if self.force_assembly_enable and self.force_assembly_press_limit_n <= self.force_limit_z:
            self.get_logger().warn(
                f"force_assembly_press_limit_n({self.force_assembly_press_limit_n:.1f}N) 이 "
                f"1단계 제동 force_limit_z({self.force_limit_z:.1f}N) 이하입니다 — "
                "밀어넣기가 1단계와 같은 자리에서 멈춰 깊이 증가를 못 잽니다."
            )

        pb = list(self.get_parameter("path_bounds").value or [])
        if len(pb) == 4:
            self.path_bounds = tuple(float(v) for v in pb)
        else:
            self.get_logger().warn(
                f"path_bounds 가 4개가 아닙니다 ({pb}). 기본값 {poses.DEFAULT_PATH_BOUNDS} 를 씁니다."
            )
            self.path_bounds = poses.DEFAULT_PATH_BOUNDS

        self.path_fallback_half = (
            poses.SYRINGE_HALF + poses.PAYLOAD_HALF
            + abs(float(self.get_parameter("path_fallback_margin_mm").value))
        )

        # poses.yaml 동적 로딩 (SSOT)
        self.poses_cfg = {}
        candidate_paths = [
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "poses.yaml"),
        ]
        try:
            pkg_share = get_package_share_directory("m0609_syringe_inspection")
            candidate_paths.append(os.path.join(pkg_share, "config", "poses.yaml"))
        except Exception:
            pass

        for p in candidate_paths:
            if os.path.exists(p):
                try:
                    with open(p, 'r') as f:
                        self.poses_cfg = yaml.safe_load(f)
                        self.get_logger().info(f"poses.yaml 로드 성공: {p}")
                        break
                except Exception as e:
                    self.get_logger().warn(f"{p} 로딩 예외: {e}")

        inspect_tray = self.poses_cfg.get("inspect_tray", {})
        good_tray = self.poses_cfg.get("good_tray", {})

        self.inspect_tray_size = inspect_tray.get("rows", 4) * inspect_tray.get("cols", 2)
        self.good_tray_size = good_tray.get("rows", 8) * good_tray.get("cols", 1)

        # 공정 관리자 초기화
        self.manager = InspectionProcessManager(
            inspect_tray_size=self.inspect_tray_size,
            good_tray_size=self.good_tray_size,
            z_bottom_threshold=self.z_bottom_threshold,
        )

        # 퍼블리셔 및 서비스
        self.pub_sample = self.create_publisher(Float32MultiArray, contract.TOPIC_SAMPLE, 100)
        self.pub_state = self.create_publisher(String, contract.TOPIC_STATE, 10)
        self.pub_result = self.create_publisher(String, contract.TOPIC_RESULT, 10)

        self.srv_start = self.create_service(Trigger, contract.SRV_START, self._on_start)
        self.srv_stop = self.create_service(Trigger, contract.SRV_STOP, self._on_stop)

        # 외부 독립 외력 수집 로거 인스턴스 (데드락 원천 방지)
        self.force_logger: Optional[ContinuousForcePublisherLogger] = None
        #: 서비스에 못 붙어서 아직 대기 중인 로거. 브링업보다 검사 노드가 먼저
        #: 뜨면 기동 때 `get_tool_force` 가 없어서 붙지 못한다. 그때 노드를
        #: 다시 띄우지 않고도 회복하려고 객체를 들고 있는다 (`_attach_force_logger`).
        self._pending_force_logger: Optional[ContinuousForcePublisherLogger] = None

        # 실행 플래그
        self._run_flag = threading.Event()
        self._abort_flag = threading.Event()
        self.dsr = None
        self.posx = None
        self.posj = None
        self.posb = None
        self.DR_LINE = 0
        self.standby_posj = list(self.poses_cfg.get("standby_posj", poses.DEFAULT_STANDBY_POSJ))

        self.get_logger().info(
            f"InspectionNode 초기화 완료 (robot_id={self.robot_id}, dry_run={self.dry_run}, "
            f"inspect_tray={self.inspect_tray_size}, good_tray={self.good_tray_size}, "
            f"force_limit_z={self.force_limit_z}N)"
        )

    def set_pending_force_logger(self, logger: ContinuousForcePublisherLogger):
        """기동 때 못 붙은 로거를 보관한다. 검사 시작 때 다시 시도한다."""
        self._pending_force_logger = logger

    def _attach_force_logger(self, timeout_sec: float = 2.0) -> bool:
        """보류 중인 로거에 한 번 더 붙어본다.

        브링업보다 검사 노드가 먼저 뜨면 기동 시점에 `get_tool_force` 가 아직
        없다. 예전에는 그러면 **영영 None** 이라 노드를 다시 띄우는 수밖에
        없었다 — 화면에는 "브링업 ON · 검사 노드 ON · 로봇 연결됨" 인데 검사만
        거절당하는, 빠져나올 길이 없는 상태가 된다.

        타임아웃이 2초인 이유: 이 함수는 `/inspection/start` 서비스 콜백 안에서
        돈다. 웹의 서비스 호출은 3초에 포기하므로(`backend/app/ros_bridge.py`
        의 `call(timeout=3.0)`) 그보다 짧아야 답이 화면까지 간다.
        """
        if self.force_logger is not None:
            return True
        lg = self._pending_force_logger
        if lg is None:
            return False
        try:
            if not lg.wait_for_services(timeout_sec=timeout_sec):
                return False
            lg.start_streaming()
            self.set_force_logger(lg)
            self._pending_force_logger = None
            self.get_logger().info("외력 로거 재연결 성공 — 기동 때 못 붙었던 것을 지금 붙였습니다.")
            return True
        except Exception as exc:
            self.get_logger().error(f"외력 로거 재연결 실패: {exc}")
            return False

    def set_force_logger(self, logger: ContinuousForcePublisherLogger):
        """독립 외력 로거 설정."""
        self.force_logger = logger

    def setup_dsr(self) -> bool:
        """DSR 로봇 제어 API 초기화 및 클라이언트 연결 확인."""
        if self.dry_run:
            self.get_logger().warn("dry_run=True: 실제 로봇 모션을 수행하지 않고 가상 시뮬레이션으로 동작합니다.")
            return True

        if self.dsr is None:
            try:
                import DR_init
                DR_init.__dsr__id = self.robot_id
                DR_init.__dsr__model = "m0609"
                DR_init.__dsr__node = self
                import DSR_ROBOT2 as dsr
                import DR_common2
                self.dsr = dsr
                self.posx = getattr(DR_common2, "posx", None)
                self.posj = getattr(DR_common2, "posj", None)
                self.posb = getattr(DR_common2, "posb", None)
                self.DR_LINE = getattr(DR_common2, "DR_LINE", 0)
            except Exception as e:
                self.get_logger().error(f"DSR 초기화 실패: {e}")
                return False

        try:
            import DR_common2
            self.posx = getattr(DR_common2, "posx", None)
            self.posj = getattr(DR_common2, "posj", None)
            self.posb = getattr(DR_common2, "posb", None)
            self.DR_LINE = getattr(DR_common2, "DR_LINE", 0)

            # 툴 & TCP 초기화 (순서도 0-1)
            self.dsr.set_tool(TOOL_NAME)
            self.dsr.set_tcp(TCP_NAME)
            self.dsr.set_velj(60.0)
            self.dsr.set_accj(120.0)
            self.dsr.set_velx(150.0, 250.0)
            self.dsr.set_accx(375.0, 600.0)
            self.get_logger().info(f"DSR API Tool({TOOL_NAME})/TCP({TCP_NAME}) 설정 완료.")
            return True
        except Exception as e:
            self.get_logger().error(f"DSR Tool/TCP 설정 실패: {e}")
            return False

    def _on_start(self, request, response):
        """검사 시퀀스 시작 트리거 서비스 콜백."""
        if self._run_flag.is_set():
            response.success = False
            response.message = "이미 검사 시퀀스가 실행 중입니다."
            return response

        # ── 힘을 못 보면 시작하지 않는다 ─────────────────────────────
        #
        # `get_tool_force` 연결에 실패하면 `set_force_logger` 가 안 불려
        # `self.force_logger` 가 None 으로 남는다. 그 상태로 가압에 들어가면
        # 힘 읽기가 전부 `(0.0, 0.0, 0.0)` 으로 떨어져서 **`dfz` 가 항상 0** 이
        # 된다 — force_limit_z(30N) 제동이 한 번도 안 걸리고 15초 타임아웃만
        # 남는다. 판정 지표도 전부 0 이라 결과가 통째로 가짜가 된다.
        #
        # 하강 루프의 신선도 가드는 **로거가 있을 때**만 돌던 것이라 이 경우를
        # 못 막았다(같이 고쳤다). 여기서 먼저 끊으면 웹의 "검사 시작" 이 이
        # 문구를 헤더에 그대로 띄운다.
        #
        # `dry_run` 은 예외다 — 하드웨어 없이 시퀀스만 돌려보는 모드다.
        if not self.dry_run and not self._attach_force_logger():
            response.success = False
            response.message = (
                "외력 로거가 없습니다 — 힘을 못 보는 상태로는 가압할 수 없습니다. "
                "브링업과 get_tool_force 서비스를 확인하세요."
            )
            self.get_logger().error(response.message)
            return response

        self._abort_flag.clear()
        self._run_flag.set()

        response.success = True
        response.message = "실린지 검사 및 다원화 배출 시퀀스를 시작합니다."
        return response

    def _on_stop(self, request, response):
        """긴급 정지 트리거 서비스 콜백."""
        self.get_logger().warn("긴급 정지 요청 수신!")
        self._abort_flag.set()

        if not self.dry_run:
            if self.force_logger:
                self.force_logger.call_move_stop(stop_mode=1)
            if self.dsr:
                try:
                    self.dsr.release_compliance_ctrl()
                except Exception as e:
                    self.get_logger().error(f"정지 중 순응 해제 예외: {e}")

        response.success = True
        response.message = "정지 신호를 전달했습니다."
        return response

    def _report_state(self, state: str, phase: int, slot_idx: Optional[int] = None, message: str = ""):
        """상태 토픽 발행."""
        msg = String()
        msg.data = contract.format_state_msg(state, phase, slot_idx, message)
        self.pub_state.publish(msg)
        self.get_logger().info(f"[State] {msg.data}")

    def _report_result(self, slot_idx: int, code: int, desc: str, destination: str,
                       met: Optional[Dict[str, float]], z_depth: float):
        """판정 결과 토픽 발행.

        **판정에 쓴 지표를 그대로 싣는다.** 예전에는 곡선 전체의 max/평균을
        break_loose/glide 자리에 넣어 보내서, 화면에 뜨는 숫자와 실제로 판정을
        가른 숫자가 서로 달랐다 (ripple 은 늘 0 이었다).

        `limits` 도 함께 싣는다 — 기준이 바뀐 뒤에 과거 판정을 되짚으려면
        그때 무슨 값으로 쟀는지가 결과 안에 남아 있어야 한다. 웹 이력 DB 가
        이 필드를 그대로 보관한다.
        """
        met = met or {}
        msg = String()
        msg.data = contract.pack_result(
            slot_idx=slot_idx,
            code=code,
            verdict=desc,
            stop_z=z_depth,
            break_loose_n=met.get("break_loose_n", 0.0),
            glide_mean_n=met.get("glide_mean_n", 0.0),
            ripple_pp_n=met.get("ripple_pp_n", 0.0),
            destination=destination,
            message=desc,
            limits=self.limits,
            max_force_n=met.get("max_force_n", 0.0),
        )
        self.pub_result.publish(msg)
        self.get_logger().info(f"[Result] {msg.data}")

    def _wait_reach_target(
        self,
        target_pose: List[float],
        tol_xy: float = 4.0,
        tol_z: float = 2.5,
        timeout_sec: float = 5.0,
    ) -> bool:
        """로봇이 물리적으로 목표 좌표에 도달할 때까지 실시간 확인 동기화 대기."""
        if self.dry_run or not self.dsr:
            return True

        start_t = time.time()
        posx_failed = False
        while rclpy.ok() and not self._abort_flag.is_set():
            if time.time() - start_t > timeout_sec:
                self.get_logger().warn(f"목표 도달 대기 타임아웃 ({timeout_sec:.1f}s 초과)")
                break

            try:
                cur_pos, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
                if cur_pos and len(cur_pos) >= 3:
                    dz = abs(cur_pos[2] - target_pose[2])
                    dxy = math.hypot(cur_pos[0] - target_pose[0], cur_pos[1] - target_pose[1])
                    if dz <= tol_z and dxy <= tol_xy:
                        return True
            except Exception as exc:
                # 예외를 삼키면 "팔이 안 왔다"와 "확인만 실패했다"를 구분할 수 없다.
                # 25Hz 라 매번 찍으면 시끄러우므로 첫 실패만 남긴다.
                if not posx_failed:
                    posx_failed = True
                    self.get_logger().warn(f"도달 확인용 get_current_posx 실패: {exc}")

            time.sleep(0.04)  # 25Hz 확인
        return False

    def _wait_motion_idle(self, timeout_sec: float = 5.0, spinup_sec: float = 0.1) -> bool:
        """컨트롤러의 모션이 실제로 끝날 때까지 대기.

        `move_stop` 은 감속 '요청'이고 호출 즉시 돌아온다
        (`force_logger.call_move_stop` 이 `call_async`). 감속이 끝나기 전에
        다음 명령을 내면 컨트롤러가 그 명령을 큐에 밀거나 거부하고, 그 사이
        읽은 좌표는 '움직이는 중'의 값이 된다.
        """
        if self.dry_run or not self.dsr:
            return True

        # 명령 직후에는 컨트롤러가 아직 모션을 시작하지 않아 IDLE 로 읽힌다.
        # 하강 감시 루프가 `cur_t > 0.3` 으로 거르는 것과 같은 이유다.
        time.sleep(spinup_sec)

        start_t = time.time()
        while rclpy.ok():
            try:
                if self.dsr.check_motion() == self.dsr.DR_STATE_IDLE:
                    return True
            except Exception as exc:
                self.get_logger().warn(f"check_motion() 확인 실패: {exc}")
                time.sleep(0.05)

            if time.time() - start_t > timeout_sec:
                self.get_logger().warn(f"모션 종료 대기 타임아웃 ({timeout_sec:.1f}s 초과)")
                return False

            time.sleep(0.01)
        return False



    def _current_z(self) -> Optional[float]:
        """현재 TCP 의 베이스 기준 Z. 못 읽으면 None."""
        try:
            cur, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
        except Exception as exc:
            self.get_logger().warn(f"현재 Z 조회 실패: {exc}")
            return None
        if not cur or len(cur) < 3:
            return None
        return float(cur[2])

    def _descend_watching_force(self, target_pose: List[float]):
        """목표 깊이까지 하강하면서 걸림(외력)을 감시한다.

        Returns:
            (도달했는가, 멈춘 Z). 도달했으면 회전 탐색이 필요 없다.
        """
        start_z = self._current_z()
        if start_z is None:
            return False, None
        dist = start_z - target_pose[2]
        if dist <= 0.5:
            return True, start_z

        if self.force_logger and not self.force_logger.wait_for_force(timeout_sec=2.0):
            self.get_logger().warn("외력 실측이 들어오지 않아 걸림 감지 없이 하강합니다.")
        init_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
        fz0 = float(init_f[2])
        self.get_logger().info(
            f"  ↓ [삽입 하강] {dist:.1f}mm @ {self.insert_descend_speed:.0f}mm/s "
            f"· Fz0={fz0:+.2f}N · 걸림 기준 |ΔFz| >= {self.insert_stuck_force_n:.1f}N"
        )

        down = self.posx(0.0, 0.0, -dist, 0.0, 0.0, 0.0) if self.posx else [0.0, 0.0, -dist, 0.0, 0.0, 0.0]
        self.dsr.amovel(
            down, vel=self.insert_descend_speed, acc=40.0, radius=0.0,
            ref=self.dsr.DR_BASE, mod=self.dsr.DR_MV_MOD_REL,
        )

        t0 = time.time()
        limit = dist / max(1.0, self.insert_descend_speed) + 5.0
        time.sleep(0.05)
        while rclpy.ok() and not self._abort_flag.is_set():
            elapsed = time.time() - t0
            cur_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
            dfz = abs(float(cur_f[2]) - fz0)

            # 초기 관성력으로 인한 거짓 감지를 막는 블라인드 타임
            if elapsed > 0.3 and dfz >= self.insert_stuck_force_n:
                if self.force_logger:
                    self.force_logger.call_move_stop(stop_mode=1)
                self._wait_motion_idle(timeout_sec=3.0)
                z = self._current_z()
                # 힘이 올랐다고 다 걸린 것이 아니다. 실린지가 슬롯 바닥에
                # 닿아도 힘은 당연히 오른다. **어디서** 올랐는지로 가른다.
                if z is not None and z <= target_pose[2] + self.insert_seated_tol_mm:
                    self.get_logger().info(
                        f"  ↓ [삽입 바닥 도달] |ΔFz|={dfz:.2f}N · Z={z:.2f}mm "
                        f"(목표 {target_pose[2]:.2f}mm, 허용 {self.insert_seated_tol_mm:.1f}mm)"
                    )
                    return True, z
                remain = None if z is None else z - target_pose[2]
                self.get_logger().warn(
                    f"  ↓ [삽입 걸림] |ΔFz|={dfz:.2f}N · Z={z if z is None else round(z, 2)}mm "
                    f"· 목표까지 {'?' if remain is None else format(remain, '.2f')}mm 남음 "
                    f"(허용 {self.insert_seated_tol_mm:.1f}mm)"
                )
                return False, z

            if elapsed > 0.3:
                try:
                    if self.dsr.check_motion() == self.dsr.DR_STATE_IDLE:
                        break
                except Exception as exc:
                    self.get_logger().warn(f"check_motion() 확인 실패: {exc}")
                    time.sleep(0.05)

            if elapsed > limit:
                self.get_logger().warn(f"  ↓ [삽입 하강 타임아웃] {limit:.1f}초 초과")
                if self.force_logger:
                    self.force_logger.call_move_stop(stop_mode=1)
                self._wait_motion_idle(timeout_sec=3.0)
                return False, self._current_z()

            time.sleep(0.01)

        z = self._current_z()
        seated = z is not None and z <= target_pose[2] + self.insert_seated_tol_mm
        remain = None if z is None else z - target_pose[2]
        self.get_logger().info(
            f"  ↓ [삽입 하강 종료] Z={z if z is None else round(z, 2)}mm "
            f"· 목표까지 {'?' if remain is None else format(remain, '.2f')}mm 남음 "
            f"-> {'착좌' if seated else '미착좌'}"
        )
        return seated, z

    def _insert_into_slot(self, target_pose: List[float]) -> bool:
        """빈 슬롯 삽입 — 우선 그냥 내리고, 걸리면 조금 빼서 회전 탐색.

        대부분은 그냥 들어간다. 매번 흔들면 시간만 걸리고, 잘 들어가는 것을
        굳이 흔들 이유가 없다. 회전 탐색은 걸렸을 때만 한다.
        """
        seated, z = self._descend_watching_force(target_pose)
        if seated:
            self.get_logger().info(
                f"  ✅ [삽입 완료] 걸림 없이 하강 (Z={z if z is None else round(z, 2)}mm)"
            )
            return True

        if not self.insert_search_enable:
            self.get_logger().error("🚨 삽입 걸림 — 회전 탐색이 꺼져 있어 그대로 둡니다.")
            return False

        # 걸린 자리에서 조금 빼고 다시 시도한다. 붙어 있는 채로 흔들면
        # 비틀림이 그대로 실린지에 걸린다.
        if z is not None:
            back = poses.offset_pose(target_pose, dz=(z - target_pose[2]) + self.insert_retract_mm)
            self.get_logger().info(f"  ↑ [걸림 후퇴] {self.insert_retract_mm:.1f}mm 상승 -> Z={back[2]:.2f}mm")
            self.dsr.movel(
                self.posx(*back) if self.posx else back,
                vel=self.insert_descend_speed, acc=40.0,
            )
            self._wait_motion_idle(timeout_sec=10.0)

        return self._insert_with_rotational_search(target_pose)

    def _insert_with_rotational_search(self, target_pose: List[float]) -> bool:
        """빈 슬롯 삽입 — 아래로 누르면서 회전을 미세하게 흔들어 입구를 찾는다.

        실린지를 끝부분에서 파지하므로 파지점 아래가 미세하게 흔들립니다.
        핑거 그리퍼가 **기울기 자유도를 구속하지 못해서**, 곧게 내리기만 하면
        실린지 끝이 트레이 턱에 걸립니다. 회전을 흔들면 파지점에서 L 만큼
        떨어진 실린지 끝이 대략 L*sin(θ) 만큼 훑으면서 입구를 찾습니다.

        하강력은 `movel` 이 아니라 **힘 제어**가 냅니다. 걸리면 힘이 받쳐주는
        동안 회전이 계속 흔들어서 빠져나갈 길을 찾고, 들어가면 눌리는 힘으로
        자연히 내려갑니다. `movel` 로 내리면 걸린 순간 그대로 멈춥니다.

        Args:
            target_pose: 삽입 완료 자세 [x, y, z, rx, ry, rz]

        Returns:
            목표 깊이에 도달했으면 True.
        """
        need = ("set_desired_force", "release_force")
        if any(not hasattr(self.dsr, n) for n in need):
            self.get_logger().warn("힘 제어 API 가 없어 회전 탐색을 건너뜁니다.")
            return False

        amp_deg = self.insert_search_amp_deg
        axis = self.insert_search_axis
        period = self.insert_search_period_sec

        if axis == "j6":
            # ⚠ 관절 6 을 직접 흔든다. movej 는 관절 6개를 전부 지정하므로 TCP
            # 자세가 Z 까지 완전히 결정된다 — 힘 제어가 Z 를 내리려 해도 위치
            # 명령이 붙잡아서 **하강하지 않는다** (2026-08-26 실기에서 확인).
            # 같은 손목 비틀기를 원하면 "rz" 를 쓸 것. 이 모드는 힘 제어 없이
            # 쓸 때만 의미가 있다.
            def wiggle():
                for delta, seconds in (
                    (+amp_deg, period / 4.0),
                    (-2.0 * amp_deg, period / 2.0),
                    (+amp_deg, period / 4.0),
                ):
                    off = [0.0, 0.0, 0.0, 0.0, 0.0, delta]
                    self.dsr.movej(
                        self.posj(*off) if self.posj else off,
                        time=max(0.05, seconds),
                        mod=self.dsr.DR_MV_MOD_REL,
                    )
        else:
            if not hasattr(self.dsr, "move_periodic"):
                self.get_logger().warn("move_periodic 이 없어 회전 탐색을 건너뜁니다.")
                return False
            if axis == "ry":
                amp = [0.0, 0.0, 0.0, 0.0, amp_deg, 0.0]
            elif axis == "both":
                amp = [0.0, 0.0, 0.0, amp_deg, amp_deg, 0.0]
            elif axis == "rx":
                # 삽입 자세(ry=180)에서 툴 X 는 베이스 X 와 같은 축이다
                amp = [0.0, 0.0, 0.0, amp_deg, 0.0, 0.0]
            else:
                # rz (기본) — 툴 Z 축 둘레 비틀기. TCP 가 플랜지 축 위에 있으면
                # 물리적으로 관절 6 회전과 같은 동작이다. 다만 작업 공간 명령이라
                # **Z 병진을 지정하지 않아서** 힘 제어가 계속 눌러 내릴 수 있다.
                amp = [0.0, 0.0, 0.0, 0.0, 0.0, amp_deg]

            def wiggle():
                self.dsr.move_periodic(
                    amp=amp,
                    period=period,
                    atime=0.2,
                    repeat=self.insert_search_repeat,
                    ref=self.dsr.DR_TOOL,
                )

        self.get_logger().info(
            f"  🔎 [삽입 회전 탐색] 축={axis} 진폭 ±{amp_deg:.1f}° 주기={period:.2f}s "
            f"반복={self.insert_search_repeat} 하강력={self.insert_search_force_n:.1f}N"
        )

        def seated():
            """목표 깊이까지 내려왔는가. 못 읽으면 False (안전쪽)."""
            try:
                cur, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
            except Exception:
                return None
            if not cur or len(cur) < 3:
                return None
            return cur[2] <= target_pose[2] + self.insert_seated_tol_mm, cur[2]

        reached = False
        last_z = None
        bursts = 0
        try:
            # 아래로 누르는 힘. dir 의 Z 만 켜서 나머지 축은 순응 제어에 맡긴다.
            self.dsr.set_desired_force(
                fd=[0.0, 0.0, -self.insert_search_force_n, 0.0, 0.0, 0.0],
                dir=[0, 0, 1, 0, 0, 0],
                mod=self.dsr.DR_FC_MOD_ABS,
            )
            # 시간이 아니라 **깊이**로 끝낸다. 한 번 흔들 때마다 깊이를 확인하고,
            # 목표에 닿을 때까지 반복한다. 시간으로 끝내면 덜 들어간 높이에서
            # 그리퍼가 열려 실린지를 떨어뜨린다 (2026-08-26 실기).
            deadline = time.time() + self.insert_search_timeout_sec
            while time.time() < deadline:
                for _ in range(self.insert_search_repeat if axis == "j6" else 1):
                    wiggle()
                bursts += 1
                st = seated()
                if st is None:
                    continue
                ok, last_z = st
                if ok:
                    reached = True
                    break
        except Exception as exc:
            self.get_logger().error(f"삽입 회전 탐색 실패: {exc}")
        finally:
            try:
                self.dsr.release_force()
            except Exception as exc:
                self.get_logger().warn(f"힘 제어 해제 중 경고: {exc}")

        z_txt = f"{last_z:.2f}mm" if last_z is not None else "읽기 실패"
        self.get_logger().info(
            f"  🔎 [삽입 회전 탐색 종료] 목표 Z={target_pose[2]:.2f}mm / 실측 Z={z_txt} "
            f"· 흔들기 {bursts}회 ({'삽입 완료' if reached else '미도달'})"
        )
        if not reached:
            self.get_logger().error(
                f"🚨 삽입 미완료 — 목표 {target_pose[2]:.2f}mm 까지 못 내려갔습니다 "
                f"(제한 {self.insert_search_timeout_sec:.0f}초). 이 높이에서 그리퍼를 열면 "
                f"실린지가 떨어집니다. insert_search_force_n / insert_search_timeout_sec 를 보세요."
            )
        return reached

    def _run_main_sequence(self):
        """3단계 전체 공정 메인 FSM 시퀀스 실행."""
        self.get_logger().info("=== 실린지 검사 및 다원화 배출 공정 시퀀스 시작 ===")
        self.manager.reset()

        # DSR 연결 확인
        if not self.dry_run and not self.setup_dsr():
            self.get_logger().error("DSR 로봇 초기화 실패로 공정을 시작할 수 없습니다.")
            return

        # 0. 시작 전 위치 초기화 및 그리퍼 닫기
        if not self.dry_run and self.dsr:
            try:
                self._report_state(contract.STATE_RUNNING, phase=0, message="초기 대기 위치 이동 및 그리퍼 정렬")
                standby_j = self.posj(*self.standby_posj) if self.posj else self.standby_posj
                self.dsr.movej(standby_j)
                self._wait_motion_idle(timeout_sec=20.0)
                self.dsr.set_digital_output(1, 1)  # Gripper CLOSE
                self.dsr.set_digital_output(2, 0)
                time.sleep(1.0)
                self.get_logger().info(f"초기 대기 위치({self.standby_posj}) 정렬 및 그리퍼 닫기 완료.")

            except Exception as e:
                self.get_logger().warn(f"초기 위치 정렬 중 경고: {e}")

        try:
            # ════════════════════════════════════════════════════════════════════════
            # 1단계: 전수 전 구간 순응 가압 검사 (Phase 1)
            # ════════════════════════════════════════════════════════════════════════
            for slot_idx in range(self.inspect_tray_size):
                if self._abort_flag.is_set():
                    self.get_logger().warn("사용자 중단으로 1단계를 중지합니다.")
                    return

                self._report_state(
                    contract.STATE_INSPECTING,
                    phase=1,
                    slot_idx=slot_idx,
                    message=f"슬롯 {slot_idx+1}/{self.inspect_tray_size} 가압 검사 진행 중",
                )

                # 슬롯 상공 접근 위치 계산 (poses.yaml SSOT 기준)
                cfg = self.poses_cfg.get("inspect_tray", {})
                origin = cfg.get("origin_pose", poses.DEFAULT_INSPECT_ORIGIN)
                approach_pose = poses.calc_slot_pose(
                    origin,
                    slot_idx=slot_idx,
                    cols=cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
                    dx=cfg.get("dx", poses.DEFAULT_INSPECT_DX),
                    dy=cfg.get("dy", poses.DEFAULT_INSPECT_DY),
                )
                # 1단계 가압 검측 시에만 Y축 위치 오프셋 적용 (press_offset_y)
                press_pose = (
                    poses.offset_pose(approach_pose, dy=self.press_offset_y)
                    if abs(self.press_offset_y) > 1e-4
                    else approach_pose
                )

                # 1단계 촉각 가압 검사 실행
                samples, stop_z = self._execute_single_press_inspection(slot_idx, press_pose)

                # 판정 알고리즘 실행 (파라미터 z_bottom_threshold 연동)
                code, desc, metrics_data, verdict_msg = evaluate_inspection(
                    samples=samples,
                    stop_z=stop_z,
                    limits=self.limits,
                    mock_random=self.mock_random,
                    windows=self.windows,
                )

                # 판정 등록 — **판정에 쓴 지표를 그대로** 넘긴다.
                # 곡선 전체의 max/평균을 넘기면 이력에 남는 숫자가 판정을 가른
                # 숫자와 달라져서, 나중에 "왜 이게 NG 였나" 를 못 되짚는다.
                res = self.manager.record_result(
                    slot_idx=slot_idx,
                    code=code,
                    verdict=desc,
                    stop_z=stop_z,
                    break_loose_n=metrics_data.get("break_loose_n", 0.0),
                    glide_mean_n=metrics_data.get("glide_mean_n", 0.0),
                    ripple_pp_n=metrics_data.get("ripple_pp_n", 0.0),
                    message=verdict_msg,
                )

                # 매니저 내부 인터록에 의해 코드가 변경되었을 수 있으므로 최종 결과를 반영하여 출력
                final_code = res["code"]
                final_desc = res["verdict"]
                final_dest = res.get("destination", res.get("dest"))

                self._report_result(slot_idx, final_code, final_desc, final_dest, metrics_data, stop_z)

                # 강제 조립 — **판정 뒤의 취급이다.** 코드도 목적지도 안 바뀐다.
                # 판정·보고를 모두 끝낸 **뒤에** 부르는 것이 중요하다. 먼저
                # 누르면 화면에 뜬 판정과 그 판정을 낸 곡선이 갈린다.
                #
                # 여기서(1단계에서) 하는 이유: TCP 가 이미 이 슬롯 상공에 있고
                # 그리퍼가 닫혀 있다 — 1단계 가압과 같은 자세로 눌러야 한다.
                # 2단계 배출은 그리퍼를 열고 들어가므로 그 자세를 다시 만들어야
                # 하고, 파지 깊이는 배출 시작 전에 이미 정해진다.
                #
                # mock_random 을 빼는 이유: 그 모드의 Code 2 는 실제 곡선과
                # 무관한 난수다. 멀쩡한 실린지를 45N 으로 누르게 된다.
                if (
                    self.force_assembly_enable
                    and final_code in self.force_assembly_codes
                    and not self.dry_run
                    and not self.position_test_mode
                    and not self.mock_random
                    and not self._abort_flag.is_set()
                ):
                    assembly_stop_z = self._force_assemble(slot_idx, approach_pose, prev_stop_z=stop_z)
                    if assembly_stop_z is not None:
                        # 판정에 쓴 stop_z 는 그대로 둔다. 덮으면 이력에 남는
                        # 숫자가 판정을 가른 숫자와 달라진다.
                        res["assembly_stop_z"] = round(float(assembly_stop_z), 3)

                time.sleep(0.2)

            # ════════════════════════════════════════════════════════════════════════
            # 2단계: 다원화 불량품 선별 배출 (Phase 2)
            # ════════════════════════════════════════════════════════════════════════
            defect_slots = self.manager.get_defect_slots()
            self.get_logger().info(f"1단계 검사 완료 -> 불량 슬롯 목록: {defect_slots}")

            for slot_idx in defect_slots:
                if self._abort_flag.is_set():
                    return

                res = self.manager.inspect_results[slot_idx]
                code = res["code"]
                dest = res.get("destination", res.get("dest"))
                desc = res.get("verdict", res.get("desc"))

                self._report_state(
                    contract.STATE_DISCHARGING,
                    phase=2,
                    slot_idx=slot_idx,
                    message=f"불량 슬롯 {slot_idx} ({desc}) -> {dest} 배출 중",
                )

                # **배출 결과를 보고 슬롯 상태를 바꾼다.** 헛물림이면 실린지가
                # 슬롯에 그대로 남아 있는데, 그걸 비었다고 표시하면 3단계 보충이
                # 그 슬롯을 채우러 와서 실린지 위에 양품을 꽂는다.
                if self._execute_discharge(slot_idx, dest):
                    self.manager.mark_slot_empty(slot_idx)
                else:
                    self._report_state(
                        contract.STATE_ERROR, phase=2, slot_idx=slot_idx,
                        message=(f"슬롯 {slot_idx+1} 배출 실패 (헛물림 의심) — "
                                 "실린지가 슬롯에 남아 있을 수 있어 빈 슬롯으로 두지 않습니다"),
                    )
                    self.get_logger().error(
                        f"🚨 슬롯 {slot_idx+1} 배출 실패 — 슬롯 상태를 유지합니다 "
                        f"(보충 대상에서 제외). 실린지 유무를 눈으로 확인해주세요."
                    )
                time.sleep(0.3)

            # ════════════════════════════════════════════════════════════════════════
            # 3단계: 양품 버퍼 트레이 자동 보충 (Phase 3)
            # ════════════════════════════════════════════════════════════════════════
            empty_slots = self.manager.get_empty_slots()
            self.get_logger().info(f"2단계 배출 완료 -> 보충 대상 빈 슬롯: {empty_slots}")

            for target_slot in empty_slots:
                if self._abort_flag.is_set():
                    return

                replenished = False
                while not replenished:
                    if self._abort_flag.is_set():
                        return

                    good_slot = self.manager.allocate_good_syringe()
                    if good_slot is None:
                        self.get_logger().error(f"🚨 양품 버퍼 트레이 재고 완전 소진! 검사 슬롯 {target_slot+1} 보충 불가.")
                        break

                    self._report_state(
                        contract.STATE_REPLENISHING,
                        phase=3,
                        slot_idx=target_slot,
                        message=f"양품 {good_slot+1}번 슬롯 파지 시도 중 (-> 검사 슬롯 {target_slot+1})",
                    )

                    if self.dry_run or self.position_test_mode:
                        self._execute_replenish(good_slot, target_slot)
                        self.manager.replenish_slot(target_slot, good_slot)
                        replenished = True
                        break

                    # 1) 외력 감시형 파지 하강 시도 (걸림 시 자동 상공 복귀 및 False 반환)
                    grip_ok = self._grip_good_syringe(good_slot)
                    if not grip_ok:
                        self.get_logger().warn(
                            f"⚠ 양품 슬롯 {good_slot+1} 파지 실패(걸림) -> 해당 슬롯 건너뛰고 다음 양품 슬롯으로 전환합니다."
                        )
                        time.sleep(0.5)
                        continue

                    # 2) 파지 성공 시 회피 이송 및 슬롯 삽입
                    self._transfer_and_insert_replenish(good_slot, target_slot)
                    self.manager.replenish_slot(target_slot, good_slot)
                    replenished = True
                    time.sleep(0.3)

            # 공정 완료 및 안전 복귀
            self._report_state(contract.STATE_COMPLETED, phase=4, message="모든 시퀀스가 정상 완료되었습니다.")
            if not self.dry_run and self.dsr:
                standby_j = self.posj(*self.standby_posj) if self.posj else self.standby_posj
                self.dsr.movej(standby_j)
                self.get_logger().info("시퀀스 완료 후 안전 대기 위치로 복귀 완료.")

        except Exception as e:
            self.get_logger().error(f"공정 시퀀스 실행 중 예외 발생:\n{traceback.format_exc()}")
            self._report_state(contract.STATE_ERROR, phase=-1, message=f"에러: {e}")
            if not self.dry_run and self.force_logger:
                self.force_logger.call_move_stop(stop_mode=1)

    def _execute_single_press_inspection(
        self, slot_idx: int, approach_pose: List[float]
    ) -> Tuple[List[List[float]], Optional[float]]:
        """1단계: force_publisher_logger 기반 Z축 비동기 하강/100Hz 외력 감시 및 30N 제동.

        stop_z 는 **측정에 성공했을 때만** 숫자가 된다. None 이면 "못 쟀다" 는 뜻이고,
        판정은 그것을 정상 도달로 취급하지 않는다 (judgment.py 참고).
        """
        samples: List[List[float]] = []

        if self.dry_run:
            # 가상 모의 시뮬레이션
            dwell = self.dwell_time_sec if self.position_test_mode else 0.5
            time.sleep(dwell)
            if self.position_test_mode:
                self.get_logger().info(
                    f"📍 [검사 슬롯 {slot_idx+1} 위치 모의 검증] 목표 상공 좌표: {approach_pose[:3]}"
                )
            # 곡선 모델을 여기 또 적지 않는다 — 예전에는 손으로 적은 식이라
            # 판정 기준을 바꿔도 이 모의만 옛 모양으로 남았다 (CLAUDE.md §2).
            samples, mock_stop_z = curves.generate_synthetic_curve(contract.CODE_OK)
            for s in samples:
                sample_msg = Float32MultiArray()
                sample_msg.data = s
                self.pub_sample.publish(sample_msg)
                time.sleep(0.005)
            return samples, mock_stop_z

        # ── 실제 하드웨어 로봇 제어 모션 ──
        # 1. 슬롯 상공 접근 위치 이동 (posx 기준 직선 이동)
        p_app = self.posx(*approach_pose) if self.posx else approach_pose
        self.dsr.movel(p_app, vel=self.approach_speed, acc=150.0)
        # 여기만 고정 sleep 에 기대고 있었다 — 이동이 1초 안에 안 끝나면 아래
        # amovel 하강이 수평 이동에 블렌딩되어 대각선으로 슬롯에 꽂힌다.
        self._wait_motion_idle(timeout_sec=5.0)

        # [위치 검증 모드]: Z축 하강을 하지 않고 안전 상공(또는 test_mode_z_offset 근접) 위치에서 체류 및 좌표 오차 로깅
        if self.position_test_mode:
            if abs(self.test_mode_z_offset) > 0.1:
                test_pos = poses.offset_pose(approach_pose, dz=self.test_mode_z_offset)
                p_test = self.posx(*test_pos) if self.posx else test_pos
                self.dsr.movel(p_test, vel=20.0, acc=40.0)

            time.sleep(self.dwell_time_sec)
            try:
                cur_posx, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
                if cur_posx and len(cur_posx) >= 3:
                    err_x = cur_posx[0] - approach_pose[0]
                    err_y = cur_posx[1] - approach_pose[1]
                    err_z = cur_posx[2] - approach_pose[2]
                    self.get_logger().info(
                        f"📍 [검사 슬롯 {slot_idx+1} 위치 검증 (Z오프셋: {self.test_mode_z_offset:+.1f}mm)] "
                        f"목표: X={approach_pose[0]:.1f}, Y={approach_pose[1]:.1f}, Z={approach_pose[2]:.1f} | "
                        f"실측: X={cur_posx[0]:.1f}, Y={cur_posx[1]:.1f}, Z={cur_posx[2]:.1f} | "
                        f"오차: ΔX={err_x:+.2f}, ΔY={err_y:+.2f}, ΔZ={err_z:+.2f}mm"
                    )
            except Exception as exc:
                self.get_logger().warn(f"현재 위치 조회 실패: {exc}")

            if abs(self.test_mode_z_offset) > 0.1:
                self.dsr.movel(p_app, vel=20.0, acc=40.0)

            # FSM 및 대시보드 시퀀스 연속성을 위한 모의 가압 데이터 생성
            samples, mock_stop_z = curves.generate_synthetic_curve(contract.CODE_OK)
            for s in samples:
                sample_msg = Float32MultiArray()
                sample_msg.data = s
                self.pub_sample.publish(sample_msg)
            return samples, mock_stop_z

        samples, stop_z, _stopped, _peak = self._press_descend(
            approach_pose,
            force_limit=self.force_limit_z,
            publish=True,
            label=f"슬롯 {slot_idx}",
            slot_idx=slot_idx,
        )
        return samples, stop_z

    def _read_tcp_z(self) -> Optional[float]:
        """현재 TCP 절대 Z [mm]. 못 읽으면 None.

        예외를 여기서 삼키지 않는다 — `DispTracker` 가 연속 실패를 세서
        추정 축으로 물러설지 정한다. 한 번 튀었다고 축을 바꾸지 않는다.
        """
        cur, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
        if cur is None or len(cur) < 3:
            return None
        return float(cur[2])

    def _press_descend(
        self,
        approach_pose: List[float],
        *,
        force_limit: float,
        publish: bool = True,
        label: str = "가압",
        slot_idx: Optional[int] = None,
        settle_sec: float = 1.0,
    ) -> Tuple[List[List[float]], float, bool, float]:
        """상공에서 Z 로 눌러 내려가며 외력을 감시하고, 끝나면 상공으로 복귀한다.

        **1단계 판정 가압과 강제 조립 ②(밀어 넣기)가 이 함수를 같이 쓴다.**
        둘은 제동 임계도 같고(`force_limit_z`) 모션도 같다 — 다른 것은 곡선을
        `/inspection/sample` 로 내보내느냐(`publish`) 뿐이다. 강제 조립 곡선은
        판정에 쓰지 않으므로 내보내지 않는다. 내보내면 화면에 그려지는 곡선이
        판정을 가른 곡선과 달라진다.

        호출 시 TCP 가 `approach_pose` 에 있어야 한다 (여기서 이동하지 않는다).

        Args:
            approach_pose: 하강 시작 상공 자세. `stop_z` 의 원점이기도 하다.
            force_limit: 제동 외력 임계치 (N).
            publish: 샘플 곡선을 토픽으로 내보낼지.
            label: 로그에 찍히는 이름.
            slot_idx: 상태 보고용 슬롯 번호.
            settle_sec: 하강 전 진동 안정화 대기 (s).

        Returns:
            (samples, stop_z, 외력으로_멈췄나, 최대_|ΔFz|).
            `stop_z` 는 **절대 base Z 가 아니라 `approach_pose[2]` 대비 상대 변위**다.
            **못 쟀으면 None** — 부르는 쪽이 그것을 정상 도달로 취급하면 안 된다.
        """
        samples: List[List[float]] = []
        # **측정 전에는 None 이다.** 예전에는 -127.0 이었는데, 그 값이
        # z_bottom_threshold 를 어느 쪽으로 바뀌든 통과해서(-127 > -96 이 거짓)
        # **posx 조회가 실패하면 걸린 개체가 정상 바닥 도달로 판정**됐다.
        # 못 잰 것과 정상은 다른 값이어야 한다.
        stop_z: Optional[float] = None
        stopped_by_force = False
        peak_delta_fz = 0.0
        p_app = self.posx(*approach_pose) if self.posx else approach_pose

        time.sleep(settle_sec)  # 이동 후 로봇 진동 안정화를 위해 대기시간

        # 2. 초기 외력 영점(Tare) 측정
        if self.force_logger and not self.force_logger.wait_for_force(timeout_sec=2.0):
            self.get_logger().error("외력 실측이 들어오지 않아 영점을 잡을 수 없습니다. (GetToolForce 타임아웃)")

        init_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
        fz0 = float(init_f[2])
        self.get_logger().info(
            f"  [Tare 영점 외력] 시작 Fz0 = {fz0:+.2f} N (정지 기준치: |ΔFz| >= {force_limit:.1f} N)"
        )

        # 변위 축 준비 — **판정이 지표를 자르는 x 축이다.**
        # disp_read_hz = 0 이면 예전과 정확히 같은 t × press_speed 다
        # (DispTracker 가 앵커를 안 옮기면 식이 그대로 그것이 된다).
        # try 밖에서 만든다 — finally 의 축 로그가 이걸 참조한다.
        disp_tracker = descent.DispTracker.from_hz(
            press_speed_mms=self.press_speed,
            read_hz=self.disp_read_hz,
            read_z=self._read_tcp_z,
        )

        try:
            # 3. 순응 제어 활성화 (Compliance ON)
            self.get_logger().info(f"  1) 순응 제어(Compliance) 활성화 (Stiffness: {STIFFNESS})...")
            self.dsr.task_compliance_ctrl()
            self.dsr.set_stiffnessx(STIFFNESS, time=0.0)

            # 4. 비동기 Z축 하강 시작 (amovel, DR_BASE 기준 수직 하강)
            self.get_logger().info(f"  2) Z축 -127.69mm 비동기 하강 시작 (amovel, 속도: {self.press_speed} mm/s)...")
            down_offset = self.posx(0.0, 0.0, -127.69, 0.0, 0.0, 0.0)
            self.dsr.amovel(
                down_offset,
                vel=self.press_speed,
                acc=40.0,
                radius=0.0,
                ref=self.dsr.DR_BASE,
                mod=self.dsr.DR_MV_MOD_REL,
            )

            # 5. 100Hz 실시간 Z축 외력 및 모션 감시 루프
            motion_start_time = time.time()
            disp_tracker.start(t0=0.0)   # amovel 직후가 축의 원점이다
            time.sleep(0.05)  # 모션 시작 약간 대기
            last_log_time = 0.0

            while rclpy.ok() and not self._abort_flag.is_set():
                loop_now = time.time()
                cur_t = loop_now - motion_start_time

                # 외력 수신 신선도 — **힘을 못 보면서 내려가면 안 된다.**
                # force_logger 는 get_tool_force 가 죽어도 마지막 값을 100Hz 로
                # 계속 재발행한다. 그러면 |ΔFz| 가 상수가 되어 30N 제동이
                # 조용히 무력화되고, 15초 타임아웃이 유일한 방어선으로 남는다.
                # 로거가 **아예 없는 경우도** 여기서 잡는다. 예전에는 `and` 로 시작해서
                # 로거가 있을 때만 돌았다 — 없으면 힘이 늘 (0,0,0) 이라 제동이 안 걸린다.
                if (self.force_logger is None
                        or self.force_logger.force_age() > self.force_stale_s):
                    self.get_logger().error(
                        f"🚨 [외력 수신 끊김] 마지막 유효 수신 이후 {self.force_stale_s:.1f}초 초과 "
                        "-> 하강 중단. get_tool_force 서비스 상태를 확인하세요."
                    )
                    # 로거가 없어서 여기 온 경우도 있다 — 그때는 부를 대상이 없다.
                    if self.force_logger:
                        self.force_logger.call_move_stop(stop_mode=1)
                    self._report_state(
                        contract.STATE_ERROR, phase=-1,
                        slot_idx=slot_idx,
                        message="외력 수신 끊김 — 힘을 못 보는 상태로는 가압을 계속할 수 없습니다",
                    )
                    self._abort_flag.set()
                    break

                # 비차단 실시간 외력 취득 (0ms 지연)
                cur_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
                cur_fz = float(cur_f[2])

                # 초기 영점 대비 Z축 외력 변화량(Delta Fz)
                dfz = cur_fz - fz0
                delta_fz_abs = abs(dfz)

                if delta_fz_abs > peak_delta_fz:
                    peak_delta_fz = delta_fz_abs

                # 샘플 패킹 및 토픽 발행
                disp_mm = disp_tracker.update(cur_t)
                s = contract.pack_sample(cur_t, disp_mm, delta_fz_abs)
                samples.append(s)

                if publish:
                    sample_msg = Float32MultiArray()
                    sample_msg.data = s
                    self.pub_sample.publish(sample_msg)

                # Z축 외력 한계 감지 (|ΔFz| >= force_limit_z) -> 즉각 제동!
                # 단, 초기 하강 시 관성력에 의한 거짓 정지를 막기 위해 0.3초간은 제동하지 않음 (Blind Time)
                if delta_fz_abs >= force_limit:
                    if cur_t < 0.3:
                        # 블라인드 타임 중에는 경고만 띄우고 멈추지 않음 (디버깅용 로그 생략 가능)
                        pass
                    else:
                        self.get_logger().warn(
                            f"🚨 [Z축 접촉 감지!] Z축 외력 변화량 |ΔFz|={delta_fz_abs:.2f}N (현재 Fz={cur_fz:+.2f}N, 기준={fz0:+.2f}N) "
                            f">= 기준치 {force_limit:.1f}N -> 하강 즉시 정지!"
                        )
                        if self.force_logger:
                            self.force_logger.call_move_stop(stop_mode=1)
                        stopped_by_force = True
                        break

                # 타임아웃 안전 장치 (127mm를 20mm/s로 이동 시 약 6.5~8초 소요. 15초 넘어가면 무한 대기 방지)
                if cur_t > 15.0:
                    self.get_logger().warn(f"🚨 하강 시간 타임아웃(15초 초과)! 제어기가 BUSY에 빠졌습니다. 강제 정지합니다.")
                    if self.force_logger:
                        self.force_logger.call_move_stop(stop_mode=1)
                    break

                # 목표 지점 도달 여부 확인 (최소 0.3초 이상 지난 후 정지 감지)
                if cur_t > 0.3:
                    try:
                        motion_state = self.dsr.check_motion()
                        if motion_state == self.dsr.DR_STATE_IDLE:
                            self.get_logger().info("목표 깊이까지 정상 하강 도달 완료.")
                            break
                    except Exception as e:
                        self.get_logger().error(f"check_motion() 서비스 에러: {e}")
                        time.sleep(0.1)

                time.sleep(0.01)  # 100Hz 모니터링 간격

        except Exception as exc:
            self.get_logger().warn(f"하강 시퀀스 예외: {exc}")
        finally:
            # 6-0. 컨트롤러 모션이 실제로 끝날 때까지 대기.
            #      call_move_stop 은 감속 '요청'만 하고 즉시 돌아오므로, 이걸
            #      안 기다리면 아래 stop_z 가 감속 중 좌표가 되고(=실제보다 얕게
            #      기록), 이어지는 복귀 movel 이 컨트롤러가 바쁜 사이에 나가
            #      큐에 밀린다. 2026-08-26 실기에서 슬롯 인덱스 2((2,1) 슬롯,
            #      로그상 "슬롯 3/4")의 복귀가 이 경합으로 5초 타임아웃 났다.
            self._wait_motion_idle(timeout_sec=3.0)

            # 6. 복귀 시작 지점(하강 도달점) Z 좌표 측정
            try:
                cur_posx, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
                if cur_posx is not None and len(cur_posx) >= 3:
                    stop_z_abs = float(cur_posx[2])
                    stop_z = stop_z_abs - approach_pose[2]
                    self.get_logger().info(f"📍 [복귀 시작 위치] 절대Z: {stop_z_abs:.3f}mm / 상대변위(stop_z): {stop_z:.3f}mm")
                else:
                    self.get_logger().error(
                        "🚨 [정지 Z 측정 실패] get_current_posx 가 좌표를 돌려주지 않았습니다 "
                        "-> stop_z=None. 바닥 도달을 확인할 수 없어 이 개체는 폐기로 보냅니다."
                    )
            except Exception as exc:
                # warn 이 아니라 error 다. 여기서 흘리면 stop_z 가 "못 쟀다" 인 채로
                # 판정까지 가는데, 그게 정상으로 읽히면 걸린 개체가 양품 트레이로 간다.
                self.get_logger().error(
                    f"🚨 [정지 Z 측정 실패] Posx 조회 예외: {exc} -> stop_z=None. "
                    "바닥 도달을 확인할 수 없어 이 개체는 폐기로 보냅니다."
                )

            # 6-1. 변위 축이 실제 하강량과 얼마나 어긋났나 — **판정 창의 오차다.**
            #      추정 축(t × press_speed)은 2026-08-26 실측 5개에서 실제보다
            #      10~37mm(+9.7~+35.2%) 더 갔다. 이 로그 한 줄이면 실기에서
            #      추가 장비 없이 그 오차를 매번 볼 수 있다.
            _summary = disp_tracker.summary()
            _axis_disp = samples[-1][contract.S_DISP] if samples else 0.0
            if stop_z is None:
                _real, _gap = "못 잼", "?"
            else:
                _real, _gap = f"{abs(stop_z):.2f}mm", f"{_axis_disp - abs(stop_z):+.2f}mm"
            self.get_logger().info(
                f"📏 [변위 축] source={_summary['disp_source']} "
                f"마지막 disp={_axis_disp:.2f}mm / 실제 하강 |stop_z|={_real} "
                f"(차이 {_gap}) reads={_summary['disp_reads']} "
                f"fail={_summary['disp_read_failures']}"
                + (f" gave_up={_summary['disp_gave_up']}" if _summary["disp_gave_up"] else "")
            )

            # 7. 순응 제어 해제 (Compliance OFF)
            self.get_logger().info("  3) 순응 제어(Compliance) 해제...")
            try:
                self.dsr.release_compliance_ctrl()
            except Exception as exc:
                self.get_logger().warn(f"순응 제어 해제 중 경고: {exc}")

            time.sleep(0.2)

        # 8. 하강 전 원래 시작 상공 위치로 안전 복귀 (movel, 속도 상향 60mm/s + 도달 동기화 대기)
        self.get_logger().info("  4) 슬롯 상공 안전 복귀 (속도: 60.0 mm/s)...")
        self.dsr.movel(p_app, vel=self.lift_speed, acc=150.0)
        self._wait_reach_target(approach_pose, tol_z=2.5, timeout_sec=5.0)

        if stopped_by_force:
            self.get_logger().warn(f"=== {label} 외력 감지(최대 |ΔFz|: {peak_delta_fz:.2f}N)로 정지 후 복귀 완료 ===")
        else:
            self.get_logger().info(f"=== {label} 정상 하강 완료 (최대 |ΔFz|: {peak_delta_fz:.2f}N) ===")

        return samples, stop_z, stopped_by_force, peak_delta_fz

    def _force_assemble(
        self, slot_idx: int, approach_pose: List[float], prev_stop_z: Optional[float]
    ) -> Optional[float]:
        """조립 불량 개체를 배출 전에 한 번 더 눌러 넣는다 — **판정이 아니라 취급이다.**

        판정은 이미 끝났고 **코드도 목적지도 바꾸지 않는다.** 하는 일은 길이를
        줄이는 것뿐이다. 플런저가 안 밀린 개체는 길어서, 배출 파지 깊이가
        1단계 stop_z 에 매여 있는 탓에(`_execute_discharge` 의 grip_dz) 그대로
        집으면 몸통이 아니라 플런저 머리를 물고 이송 중 트레이에 걸린다.

        호출 조건: TCP 가 `approach_pose` 에 있고 그리퍼가 **닫혀 있어야** 한다
        (1단계 가압과 같은 자세로 누른다). 끝나면 다시 상공으로 돌아온다.

        Args:
            slot_idx: 슬롯 번호 (로그·상태 보고용).
            approach_pose: 슬롯 상공 자세. stop_z 의 원점이다.
            prev_stop_z: 1단계 가압이 멈춘 상대 변위. 조립이 실제로 뭔가
                바꿨는지를 이 값과 비교해서 판단한다. **못 쟀으면 None** —
                비교 기준이 없으므로 조립 결과도 안 믿고 1단계 깊이로 간다.

        Returns:
            ② 밀어넣기가 멈춘 상대 변위(stop_z). 배출 파지 깊이를 여기에 맞춘다.
            뚫지 못했거나 깊이가 안 바뀌었으면 **None** — 그 경우 파지 깊이는
            1단계 값 그대로 간다 (아무것도 안 한 것과 같은 상태이므로).
        """
        if prev_stop_z is None:
            # 1단계 정지 Z 를 못 쟀다 (posx 조회 실패). 눌러 넣는 것 자체는 할 수
            # 있지만 **얼마나 더 들어갔는지 비교할 기준이 없다** — 조립이 실제로
            # 뭔가 바꿨는지 판단할 수 없고, 그러면 파지 깊이를 못 잰 것 위에
            # 숫자로 얹는 셈이 된다. 얕은 쪽(티칭 기본값)으로 물러선다.
            self.get_logger().warn(
                f"🔧 [강제 조립 건너뜀] 슬롯 {slot_idx+1} — 1단계 stop_z 를 못 재서 "
                "조립 결과를 판단할 기준이 없습니다. 1단계 깊이로 배출합니다."
            )
            return None

        self.get_logger().info(
            f"🔧 [강제 조립] 슬롯 {slot_idx+1} — 판정은 확정됐고 바뀌지 않습니다. "
            "배출 길이를 줄이려고 한 번 더 넣습니다."
        )

        # 1단계 가압 검측 오프셋(press_offset_y) 위치에 머물러 있을 수 있으므로, 강제 조립 전 슬롯 중심(approach_pose)으로 이동
        p_app = self.posx(*approach_pose) if self.posx else approach_pose
        try:
            self.dsr.movel(p_app, vel=self.approach_speed, acc=150.0)
            self._wait_reach_target(approach_pose, tol_xy=2.0, tol_z=2.5, timeout_sec=5.0)
        except Exception as exc:
            self.get_logger().error(f"강제 조립 전 슬롯 중심 접근 이동 실패: {exc}")
            return None

        # ① 뚫기
        if not self._force_assembly_breakthrough(slot_idx, approach_pose):
            self.get_logger().warn(
                f"🔧 [강제 조립 실패] 슬롯 {slot_idx+1} — 뚫지 못했습니다. 1단계 파지 깊이 "
                f"({prev_stop_z:.2f}mm) 그대로 배출합니다 — 이송 중 걸릴 수 있으니 지켜볼 것."
            )
            return None

        # ② 밀어넣기 — 1단계와 같은 모션을 한 번 더 돌린다. **제동 임계만 다르다.**
        #
        # 예전에는 여기도 force_limit_z(30N)를 썼다. 그러면 ② 의 stop_z 는
        # "끝까지 들어간 지점" 이 아니라 **"30N 이 걸리는 지점"** 이다 — 30N 에
        # 버티던 개체를 30N 으로 다시 눌러 재는 셈이라, ① 이 45~60N 으로 아무리
        # 뚫어도 ② 는 늘 1단계와 비슷한 자리에서 멈춘다. 아래 `gained` 가 안
        # 커지고 강제 조립이 매번 "무효" 로 끝난다.
        #
        #   2026-08-27 실기 (슬롯 4): 1단계 -9.11mm (35.38N 에서 제동)
        #                             ① 35N 유지로 3.50mm 내려감
        #                             ② 32.10N 에서 제동 -> -10.61mm (gained 1.49mm)
        #                             기준 3.0mm 미달 -> "강제 조립 무효"
        #
        # publish=False: 판정 곡선이 아니다. 내보내면 화면에 그려지는 곡선이
        # 판정을 가른 곡선과 달라져서, 나중에 "왜 이게 NG 였나" 를 못 되짚는다.
        # **판정에 안 쓰이므로 제동을 올려도 OK/NG 는 바뀌지 않는다.**
        _samples, stop_z, stopped, peak = self._press_descend(
            approach_pose,
            force_limit=self.force_assembly_press_limit_n,
            publish=False,
            label=f"강제 조립 슬롯 {slot_idx+1}",
            slot_idx=slot_idx,
        )

        # 못 쟀거나(None) 하강 한계(-127.69mm)까지 그냥 내려간 경우다. 30N 에
        # 버티던 개체가 아무 저항 없이 끝까지 갔다는 뜻이라 어느 쪽이든 믿을 수
        # 없다 — 이 값으로 파지 깊이를 잡으면 그리퍼가 트레이 바닥으로 들어간다.
        #
        # None 을 먼저 거른다. 예전 초기값 -127.0 은 "못 쟀다" 를 숫자로 위장한
        # 것이라 이 비교 하나로 둘을 같이 잡을 수 있었지만, 이제 못 잰 것은
        # None 이고 `None <= -127.0` 은 TypeError 다.
        if stop_z is None or stop_z <= -127.0:
            self.get_logger().error(
                f"🔧 [강제 조립 깊이 이상] 슬롯 {slot_idx+1} — 밀어넣기 stop_z="
                + ("못 잼" if stop_z is None else f"{stop_z:.2f}mm")
                + " (하강 한계이거나 좌표 조회 실패). 1단계 깊이로 배출합니다."
            )
            return None

        gained = prev_stop_z - stop_z
        if gained < self.force_assembly_breakthrough_mm:
            self.get_logger().warn(
                f"🔧 [강제 조립 무효] 슬롯 {slot_idx+1} — 깊이가 {gained:.2f}mm 밖에 안 늘었습니다 "
                f"(1단계 {prev_stop_z:.2f} -> {stop_z:.2f}mm, 기준 {self.force_assembly_breakthrough_mm:.1f}mm). "
                "1단계 깊이로 배출합니다."
            )
            return None

        self.get_logger().info(
            f"🔧 [강제 조립 완료] 슬롯 {slot_idx+1} — stop_z {prev_stop_z:.2f} -> {stop_z:.2f}mm "
            f"({gained:.2f}mm 더 들어감, 최대 |ΔFz| {peak:.2f}N, "
            f"{'외력 제동' if stopped else '자연 정지'}). 이 깊이로 파지합니다."
        )
        return stop_z

    def _force_assembly_breakthrough(self, slot_idx: int, approach_pose: List[float]) -> bool:
        """① 힘 제어로 힘을 단계적으로 올리며 굳은 플런저를 뚫는다.

        **위치 제어(movel)로는 안 된다.** 걸린 순간 그대로 멈춰서 조립이 끝나지
        않는다 (`_insert_with_rotational_search` 와 같은 이유). 힘 제어는 걸려
        있는 동안에도 계속 눌러준다.

        `force_assembly_force_start_n` 부터 `_force_max_n` 까지 `_force_step_n`
        씩 올리고, 각 단계를 `_step_hold_sec` 만큼 유지한다. 시작 Z 대비
        `_breakthrough_mm` 만큼 내려가면 뚫린 것으로 본다.

        끝나면 **상공으로 복귀한다.** ② 는 상공에서 시작해야 그 stop_z 가
        1단계와 같은 원점(approach_pose[2] 대비)을 갖는다. 여기가 어긋나면
        에러 없이 파지 깊이만 달라진다.

        Returns:
            뚫렸으면 True.
        """
        need = ("set_desired_force", "release_force")
        if any(not hasattr(self.dsr, n) for n in need):
            self.get_logger().warn("힘 제어 API 가 없어 강제 조립 뚫기를 건너뜁니다.")
            return False

        p_app = self.posx(*approach_pose) if self.posx else approach_pose
        broke = False
        depth = 0.0
        force_n = self.force_assembly_force_start_n
        z_fail = 0
        deadline = time.time() + self.force_assembly_timeout_sec

        try:
            # 1. 순응 제어 활성화 및 모드 전환 안정화 대기
            self.dsr.task_compliance_ctrl()
            self.dsr.set_stiffnessx(STIFFNESS, time=0.0)
            time.sleep(0.3)  # 모드 전환 후 외력 센서 안정화 대기

            # 2. 안정화된 상공 위치 및 영점 외력(Tare) 측정
            z0 = self._current_z()
            if z0 is None:
                self.get_logger().warn("현재 Z 를 못 읽어 강제 조립 뚫기를 건너뜁니다 (뚫림을 판단할 기준이 없습니다).")
                return False

            # 중단선(abort_n)을 못 보는 상태로 누르면 안 된다.
            if self.force_logger and not self.force_logger.wait_for_force(timeout_sec=2.0):
                self.get_logger().error(
                    "외력 실측이 들어오지 않아 강제 조립 뚫기를 건너뜁니다 — 중단선을 못 보는 상태입니다."
                )
                return False
            init_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
            fz0 = float(init_f[2])

            self.get_logger().info(
                f"  🔧 [뚫기 시작] 슬롯 {slot_idx+1} · Fz0={fz0:+.2f}N · "
                f"{self.force_assembly_force_start_n:.0f} -> {self.force_assembly_force_max_n:.0f}N "
                f"({self.force_assembly_force_step_n:.0f}N 씩, 단계당 {self.force_assembly_step_hold_sec:.1f}초) · "
                f"관통 {self.force_assembly_breakthrough_mm:.1f}mm · 중단선 {self.force_assembly_abort_n:.0f}N"
            )

            stale_limit = max(self.force_stale_s, 1.0)

            while force_n <= self.force_assembly_force_max_n + 1e-6:
                # 아래로 누르는 힘. dir 의 Z 만 켜서 나머지 축은 순응 제어에 맡긴다.
                self.dsr.set_desired_force(
                    fd=[0.0, 0.0, -force_n, 0.0, 0.0, 0.0],
                    dir=[0, 0, 1, 0, 0, 0],
                    mod=self.dsr.DR_FC_MOD_ABS,
                )
                self.get_logger().info(f"  🔧 [뚫기 {force_n:.1f}N] {self.force_assembly_step_hold_sec:.1f}초 유지...")
                time.sleep(0.1)  # 힘 제어 명령 반영 대기

                step_end = time.time() + self.force_assembly_step_hold_sec
                i = 0
                while time.time() < step_end:
                    if not rclpy.ok() or self._abort_flag.is_set():
                        self.get_logger().warn("  🔧 [뚫기 중단] 사용자 중단 요청")
                        return False

                    if time.time() > deadline:
                        self.get_logger().warn(
                            f"  🔧 [뚫기 타임아웃] {self.force_assembly_timeout_sec:.0f}초 초과 — 여기까지 {depth:.2f}mm"
                        )
                        return False

                    # 외력 수신 신선도 — force_logger 는 서비스가 죽어도 마지막
                    # 값을 계속 재발행한다. 그러면 |ΔFz| 가 상수가 되어 중단선이
                    # 조용히 무력해진다 (_press_descend 와 같은 이유).
                    if (self.force_logger is None
                            or self.force_logger.force_age() > stale_limit):
                        self.get_logger().error(
                            f"🚨 [외력 수신 끊김] {stale_limit:.1f}초 초과 -> 뚫기 중단. "
                            "get_tool_force 서비스 상태를 확인하세요."
                        )
                        return False

                    cur_f = self.force_logger.get_latest_force() if self.force_logger else (0.0, 0.0, 0.0)
                    dfz = abs(float(cur_f[2]) - fz0)
                    if dfz >= self.force_assembly_abort_n:
                        self.get_logger().error(
                            f"🚨 [뚫기 중단] |ΔFz|={dfz:.2f}N >= 중단선 {self.force_assembly_abort_n:.1f}N "
                            "— 실린지나 트레이가 버티고 있습니다. 강제 조립을 포기합니다."
                        )
                        return False

                    # Posx 는 서비스 호출이라 매 루프 부르면 무겁다. 힘은 20ms,
                    # 깊이는 100ms 마다 본다 (뚫림은 힘만큼 급하지 않다).
                    if i % 5 == 0:
                        z = self._current_z()
                        if z is None:
                            # 깊이를 못 읽으면 뚫림을 영영 판단하지 못한 채
                            # 제한 시간까지 45N 을 누르게 된다. 힘 중단선은
                            # 이 상황을 못 막는다 (힘은 정상 범위다).
                            z_fail += 1
                            if z_fail >= 5:
                                self.get_logger().error(
                                    "🚨 [뚫기 중단] 현재 Z 를 연속 5회 못 읽었습니다 — "
                                    "뚫림을 판단할 수 없는 상태로 계속 누를 수 없습니다."
                                )
                                return False
                        else:
                            z_fail = 0
                            depth = z0 - z
                            if depth >= self.force_assembly_breakthrough_mm:
                                broke = True
                                self.get_logger().info(
                                    f"  🔧 [뚫림] {force_n:.1f}N 에서 {depth:.2f}mm 내려갔습니다 "
                                    f"(기준 {self.force_assembly_breakthrough_mm:.1f}mm)."
                                )
                                break
                    i += 1
                    time.sleep(0.02)

                if broke:
                    break
                self.get_logger().info(f"  🔧 [뚫기 {force_n:.1f}N 실패] 내려간 깊이 {depth:.2f}mm — 힘을 올립니다.")
                force_n += self.force_assembly_force_step_n

            if not broke:
                self.get_logger().warn(
                    f"  🔧 [뚫기 실패] 상한 {self.force_assembly_force_max_n:.1f}N 까지 눌렀는데 "
                    f"{depth:.2f}mm 밖에 안 내려갔습니다 (기준 {self.force_assembly_breakthrough_mm:.1f}mm)."
                )
            return broke

        except Exception as exc:
            self.get_logger().error(f"강제 조립 뚫기 실패: {exc}")
            return False
        finally:
            for name, fn in (("힘 제어", "release_force"), ("순응 제어", "release_compliance_ctrl")):
                try:
                    getattr(self.dsr, fn)()
                except Exception as exc:
                    self.get_logger().warn(f"{name} 해제 중 경고: {exc}")
            time.sleep(0.2)
            # 뚫었든 못 뚫었든 상공으로 돌아간다. 여기서 안 올라가면 ② 의
            # stop_z 원점이 1단계와 달라지고, 실패했을 때는 눌린 채로 다음
            # 슬롯으로 수평 이동한다.
            try:
                self.dsr.movel(p_app, vel=self.lift_speed, acc=150.0)
                self._wait_reach_target(approach_pose, tol_z=2.5, timeout_sec=5.0)
            except Exception as exc:
                self.get_logger().error(f"🚨 강제 조립 후 상공 복귀 실패: {exc}")

    # ── 2단계: 불량 배출 (Discharge) 및 3단계: 양품 보충 (Replenish) 모듈 위임 ───

    def _get_active_obstacles(self) -> List[Tuple[float, float]]:
        """현재 작업 공간에서 실제로 실린지가 꽂혀 있는 슬롯 좌표들을 장애물로 수집."""
        return discharge.get_active_obstacles(self)

    def _plan_transfer(self, start_pose, goal_pose, obstacles, label: str, **kw):
        """전 마진으로 먼저 계획하고, 길이 없으면 축소 마진으로 다시 계산한다."""
        return discharge.plan_transfer(self, start_pose, goal_pose, obstacles, label, **kw)

    def _run_posj_path(self, joints: List[List[float]], label: str,
                      max_deg: float = 120.0, vel: float = 60.0, acc: float = 100.0):
        """관절 경로를 순서대로 movej 로 이동한다."""
        return discharge.run_posj_path(self, joints, label, max_deg=max_deg, vel=vel, acc=acc)

    def _box_posj(self, box_cfg: dict, key: str, with_standby: bool) -> List[List[float]]:
        """박스 설정에서 관절 경로를 읽어온다."""
        return discharge.box_posj(self, box_cfg, key, with_standby)

    def _execute_discharge(self, slot_idx: int, destination: str) -> bool:
        """2단계: 불량품 피킹 및 대상 박스 배출 모션.

        Returns:
            실린지를 실제로 물어 박스까지 보냈으면 True. 헛물림이면 False —
            그때 실린지는 슬롯에 그대로 남아 있으므로, 부르는 쪽이 슬롯을
            비었다고 표시하면 안 된다 (3단계가 그 위에 양품을 또 꽂는다).
        """
        return discharge.execute_discharge(self, slot_idx, destination)

    def _execute_replenish(self, good_slot_idx: int, target_inspect_slot: int):
        """3단계 보충의 모의·위치 검증 전용 경로."""
        return replenish.execute_replenish(self, good_slot_idx, target_inspect_slot)

    def _grip_good_syringe(self, good_slot_idx: int) -> bool:
        """양품 슬롯으로 접근하여 외력을 감시하며 하강 파지. 걸림(>=25N) 감지 시 상공 복귀 후 False 반환."""
        return replenish.grip_good_syringe(self, good_slot_idx)

    def _verify_grip_by_touch(self, touch_dist_mm: float = 15.0, contact_force_n: float = 10.0) -> bool:
        """그리퍼가 닫힌 상태에서 Z축으로 눌러보아, 바닥 반력으로 파지 여부를 본다."""
        return replenish.verify_grip_by_touch(self, touch_dist_mm, contact_force_n)

    def _touch_travel_mm(self, start_z: Optional[float], elapsed_s: float) -> float:
        """터치 검증에서 지금까지 내려온 거리 [mm]. 실측 Z 우선, 못 읽으면 시간 x 속도."""
        return replenish.touch_travel_mm(self, start_z, elapsed_s)

    def _transfer_and_insert_replenish(self, good_slot_idx: int, target_inspect_slot: int):
        """양품 파지 완료 후 검사 트레이 슬롯으로 회피 이송 및 순응 삽입."""
        return replenish.transfer_and_insert_replenish(self, good_slot_idx, target_inspect_slot)

    def run(self):
        """메인 실행 루프 — spin_once로 서비스 및 RT 토픽을 수신하며, 트리거 시 시퀀스를 직접 실행."""
        self.get_logger().info("검사 노드 대기 중 — /inspection/start 서비스 호출 시 공정을 시작합니다.")
        while rclpy.ok():
            if not self._run_flag.is_set():
                rclpy.spin_once(self, timeout_sec=0.1)
                continue

            self._run_main_sequence()
            self._run_flag.clear()


def main(args=None):
    rclpy.init(args=args)

    import DR_init
    DR_init.__dsr__id = ROBOT_ID
    DR_init.__dsr__model = "m0609"

    # 1. 메인 검사 제어 노드 생성
    node = InspectionNode()
    DR_init.__dsr__id = node.robot_id
    DR_init.__dsr__node = node

    # 2. 외력 수집 전용 독립 노드 및 로거 생성 (force_publisher_logger와 동일 구조)
    force_node = None
    logger = None
    if not node.dry_run:
        try:
            force_node = rclpy.create_node("inspection_force_logger", namespace=node.robot_id)
            logger = ContinuousForcePublisherLogger(
                force_node=force_node,
                dr_tool=1,
                rate_hz=100.0,
                topic_name="/m0609/tool_force",
            )
            if logger.wait_for_services(timeout_sec=5.0):
                logger.start_streaming()
                node.set_force_logger(logger)
                node.get_logger().info("외력 실시간 수집 로거 초기화 및 백그라운드 스트리밍 시작 완료.")
            else:
                # 붙이지는 못했지만 **버리지 않는다.** 브링업이 뒤늦게 떠도
                # 검사 시작 때 다시 붙는다 (`_attach_force_logger`).
                node.set_pending_force_logger(logger)
                node.get_logger().warn(
                    "외력 로거 서비스 연결 시간 초과 — get_tool_force 가 아직 없습니다. "
                    "브링업이 뜬 뒤 검사 시작을 누르면 그때 다시 붙습니다."
                )
        except Exception as exc:
            node.get_logger().error(f"외력 로거 초기화 실패: {exc}")

        try:
            import DSR_ROBOT2 as dsr
            node.dsr = dsr
            node.get_logger().info("DSR_ROBOT2 클라이언트 바인딩 성공.")
        except Exception as e:
            node.get_logger().error(f"DSR_ROBOT2 바인딩 실패: {e}")

    try:
        node.run()
    except KeyboardInterrupt:
        node.get_logger().warn("사용자 중단 (KeyboardInterrupt)")
    finally:
        if logger:
            logger.stop_streaming()
        if force_node:
            force_node.destroy_node()
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    main()
