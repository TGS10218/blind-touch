#!/usr/bin/env python3
"""검사 셀 본체. 취출 → 삽입 → 접촉점 탐색 → 등속 가압 → 판정 → 분류.

**아직 동작 골격이다.** 계약(contract.py)에 맞춰 토픽·서비스·상태 전이·데이터
수집은 전부 붙어 있고, 실제 좌표와 모션만 비어 있다. `TODO(티칭)` 을 찾아
채우면 된다. 그 전까지도 노드는 뜨고, 상태 전이와 곡선 발행 경로를 확인할 수 있다.

역할 분담
    이 노드   로봇을 움직이고 힘·변위를 모아 판정 결과를 낸다
    백엔드    이 노드가 내보내는 토픽을 듣고 서비스를 부른다. 로봇 API 를 직접 부르지 않는다

오늘(08/20) 배운 것들을 처음부터 지킨다
    - DSR_ROBOT2 의 호출은 spin_until_future_complete 에 타임아웃이 없다.
      컨트롤러가 응답하지 않으면 그 스레드가 영원히 멈춘다.
    - 서비스 '이름' 이 그래프에 보이는 것과 클라이언트가 매칭된 것은 다르다.
      죽은 노드의 이름이 한동안 남는다.
    - 순응 제어 해제를 try/finally 로 감싼다. 예외로 빠지면 켜진 채 남는다 (SAF-04).
    - 삽입 구간의 강성은 낮아야 한다. 뻣뻣하면 부품이 기울어진 채 끼어서 더 박힌다.
"""

import math
import sys
import threading
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, Float64MultiArray, String
from std_srvs.srv import Trigger

from syringe_inspection import contract, metrics

ROBOT_ID = contract.ROBOT_ID   #: 단일 원천은 contract.py
Z = 2

# ── 측정 파라미터 (제안서 §5) ──────────────────────────────────────────
CONTACT_N = contract.CONTACT_N   #: 단일 원천은 contract.py (웹 게이지도 이걸 쓴다)
SEARCH_SPEED = 5.0       #: 접촉점 탐색 하강 속도 [mm/s]
PRESS_SPEED = 1.67       #: 등속 가압 속도 [mm/s] = 100 mm/min. 올리면 동적 효과가 섞인다
PRESS_STROKE = 20.0      #: 가압 스트로크 [mm]. 판정에 필요한 만큼만 (제안서 §5 시연 리듬)
CONTACT_TIMEOUT = 15.0   #: 접촉을 못 잡으면 포기할 시간 [s]
RT_WAIT_S = 3.0          #: 하강 전 rt_topic 첫 수신을 기다릴 시간 [s]
TARE_SAMPLES = 10        #: 영점을 잡을 때 평균할 샘플 수
TARE_TIMEOUT_S = 1.0     #: 영점 수집을 포기할 시간 [s]

#: rt_topic 의 메시지 타입은 contract 가 단일 원천이다. 여기에 이름을 다시
#: 적으면 커밋 4b4f32b 와 같은 사고 — 파일마다 따로 고치다 한 곳을 빠뜨리고,
#: 타입이 다른 구독은 **에러도 경고도 없이** 아무것도 못 받는 — 가 되풀이된다.
RT_MSG = {
    "std_msgs/msg/Float64MultiArray": Float64MultiArray,
    "std_msgs/msg/Float32MultiArray": Float32MultiArray,
}[contract.RT_MSG_TYPE]

#: 순응 제어 강성 [N/m x3, Nm/rad x3]
#: 탐색·삽입은 부드럽게, 가압은 힘을 전달해야 하므로 Z 를 세운다.
STIFF_SEARCH = [500.0, 500.0, 500.0, 20.0, 20.0, 20.0]
STIFF_PRESS = [3000.0, 3000.0, 3000.0, 100.0, 100.0, 100.0]

#: 이 노드가 반드시 쓰는 DSR 클라이언트. 하나라도 준비 안 되면 시작하지 않는다.
USED_CLIENTS = (
    ("_ros2_movej", "motion/move_joint"),
    ("_ros2_movel", "motion/move_line"),
    ("_ros2_task_compliance_ctrl", "force/task_compliance_ctrl"),
    ("_ros2_release_compliance_ctrl", "force/release_compliance_ctrl"),
    ("_ros2_set_stiffnessx", "force/set_stiffnessx"),
    ("_ros2_set_ref_coord", "motion/set_ref_coord"),
    ("_ros2_set_digital_output", "io/set_ctrl_box_digital_output"),
)


class InspectionNode(Node):
    def __init__(self):
        super().__init__("inspection_node", namespace=ROBOT_ID)
        self.declare_parameter("robot_id", ROBOT_ID)
        self.declare_parameter("dry_run", True)
        self.declare_parameter("tray_size", 16)

        self.robot_id = str(self.get_parameter("robot_id").value)
        #: dry_run 이면 로봇을 움직이지 않는다. 상태 전이와 토픽만 확인할 때 쓴다.
        self.dry_run = bool(self.get_parameter("dry_run").value)
        self.tray_size = int(self.get_parameter("tray_size").value)

        self.pub_sample = self.create_publisher(
            Float32MultiArray, contract.TOPIC_SAMPLE, 100)
        self.pub_state = self.create_publisher(String, contract.TOPIC_STATE, 10)
        self._contact_z = None
        self.pub_result = self.create_publisher(String, contract.TOPIC_RESULT, 10)
        self.pub_contact = self.create_publisher(String, contract.TOPIC_CONTACT, 10)
        self.create_service(Trigger, contract.SRV_START, self._on_start)
        self.create_service(Trigger, contract.SRV_STOP, self._on_stop)

        # rt_topic — 힘·위치를 고주기로 받는다. 서비스 폴링은 곡선이 끊긴다.
        self._force_z = None
        self._pos_z = None
        #: 콜백이 실제로 돈 횟수. "값이 있다" 와 "방금 들어왔다" 를 구분한다 —
        #: 캐시만 보면 지난 사이클의 값도 살아 있는 값처럼 보인다.
        self._force_seq = 0
        #: 하강 직전 영점(Tare). contract 는 delta_fz_n 을 이 값 대비로 정의한다.
        self._fz0 = 0.0
        self.create_subscription(
            RT_MSG, contract.rt_topic(contract.RT_FORCE, self.robot_id),
            self._on_rt_force, 50)
        self.create_subscription(
            RT_MSG, contract.rt_topic(contract.RT_POSITION, self.robot_id),
            self._on_rt_position, 50)

        self.dsr = None
        self.limits = None      #: 관리한계. 기준선 수립 전에는 None (판정 생략)
        self.index = 0
        self._run_flag = threading.Event()
        self._abort = threading.Event()

    # ── 준비 ──────────────────────────────────────────────────────────
    def setup(self):
        """DSR 임포트와 클라이언트 확인. 실패하면 이유를 말하고 False."""
        log = self.get_logger()
        if self.dry_run:
            log.warn("dry_run=True — 로봇을 움직이지 않습니다. 상태·토픽만 확인합니다.")
            log.warn("실제 구동은 --ros-args -p dry_run:=false")
            return True

        try:
            import DSR_ROBOT2 as dsr
        except ImportError as exc:
            log.error(f"DSR_ROBOT2 임포트 실패: {exc}")
            log.error("ws_dsr 를 소싱하고 브링업이 떠 있는지 확인하세요.")
            return False
        self.dsr = dsr

        # 서비스 '이름' 이 아니라 컨트롤러 노드가 살아 있는지 본다.
        if not any("dsr_controller2" in n for n, _ in self.get_node_names_and_namespaces()):
            log.error("dsr_controller2 노드가 없습니다. 브링업을 먼저 띄우세요.")
            log.error("서비스 이름이 보이더라도 죽은 노드의 흔적일 수 있습니다.")
            return False

        missing = []
        for attr, srv in USED_CLIENTS:
            client = getattr(dsr, attr, None)
            if client is None or not client.wait_for_service(timeout_sec=5.0):
                missing.append(srv)
        if missing:
            log.error("아래 서비스가 준비되지 않아 시작하지 않습니다:")
            for s in missing:
                log.error(f"  {s}")
            return False

        log.info(f"DSR 클라이언트 {len(USED_CLIENTS)}개 준비 완료")
        return True

    # ── 서비스 ────────────────────────────────────────────────────────
    def _on_start(self, req, res):
        if self._run_flag.is_set():
            res.success, res.message = False, "이미 실행 중입니다"
        else:
            self._abort.clear()
            self._run_flag.set()
            res.success, res.message = True, "검사 시작"
        self.get_logger().info(res.message)
        return res

    def _on_stop(self, req, res):
        self._abort.set()
        self._run_flag.clear()
        res.success, res.message = True, "정지 요청 — 안전한 지점에서 멈춥니다"
        self.get_logger().info(res.message)
        return res

    # ── rt_topic 수신 ─────────────────────────────────────────────────
    def _on_rt_force(self, msg):
        if len(msg.data) > Z:
            self._force_z = float(msg.data[Z])
            self._force_seq += 1

    def _on_rt_position(self, msg):
        if len(msg.data) > Z:
            self._pos_z = float(msg.data[Z])

    def _rt_clear(self):
        """rt 캐시를 비운다. **사이클 사이에 반드시 부른다.**

        안 비우면 지난 검사의 가압 종료 힘(글라이드 ~8N)이 남아, 다음 검사의
        find_contact 첫 반복에서 그 값으로 즉시 접촉이 선언된다. 접촉 Z 원점도
        지난 개체의 가압 종료 위치가 되어 곡선의 변위축 전체가 틀어진다.
        """
        self._force_z = None
        self._pos_z = None

    def _rt_wait(self, timeout_s=RT_WAIT_S):
        """힘·위치가 처음 들어올 때까지 스핀한다. 못 받으면 False."""
        deadline = time.monotonic() + timeout_s
        while rclpy.ok() and not self._abort.is_set():
            rclpy.spin_once(self, timeout_sec=0.01)
            if self._force_z is not None and self._pos_z is not None:
                return True
            if time.monotonic() > deadline:
                return False
        return False

    def _tare(self):
        """하강 직전 몇 샘플의 평균을 영점으로 잡는다.

        원시 |Fz| 를 그대로 임계치와 비교하면 툴 하중·센서 바이어스가
        CONTACT_N 근처일 때 하강도 하기 전에 접촉이 뜨고, 바이어스가 음이면
        반대로 감지가 늦는다. force_publisher_logger 와 웹 게이지는 전부 영점
        기준이라 이 노드만 다르면 화면 숫자와 판정 숫자가 어긋난다.
        """
        vals, seq0 = [], self._force_seq
        deadline = time.monotonic() + TARE_TIMEOUT_S
        while len(vals) < TARE_SAMPLES and rclpy.ok():
            rclpy.spin_once(self, timeout_sec=0.01)
            if self._force_seq != seq0 and self._force_z is not None:
                vals.append(self._force_z)
                seq0 = self._force_seq
            if time.monotonic() > deadline:
                break
        return sum(vals) / len(vals) if vals else 0.0

    def delta_fz(self):
        """영점 대비 |ΔFz|. 힘을 아직 못 받았으면 None."""
        if self._force_z is None:
            return None
        return abs(self._force_z - self._fz0)

    # ── 발행 ──────────────────────────────────────────────────────────
    def state(self, name, message=""):
        self.pub_state.publish(String(data=contract.pack_state(name, self.index, message)))
        self.get_logger().info(f"[{self.index}] {name}" + (f" — {message}" if message else ""))

    def sample(self, t, disp_mm, force_n):
        self.pub_sample.publish(
            Float32MultiArray(data=contract.pack_sample(t, disp_mm, force_n)))

    def contact(self, z_mm, delta_fz_n, stopped_by_force):
        """접촉 지점을 알린다. 이 Z 가 곡선 변위축의 원점이다.

        결과(result)에 실어 보내면 검사가 끝난 뒤에야 화면에 뜬다. 조작자는
        하강하는 동안 이걸 봐야 하므로 그 순간에 따로 낸다.
        """
        self._contact_z = z_mm
        self.pub_contact.publish(String(data=contract.pack_contact(
            index=self.index, z_mm=z_mm, delta_fz_n=round(float(delta_fz_n), 3),
            threshold_n=CONTACT_N, stopped_by_force=bool(stopped_by_force))))

    # ── 측정 ──────────────────────────────────────────────────────────
    def find_contact(self):
        """순응 제어를 켠 채 천천히 내려가 접촉점을 찾는다. 그 지점이 변위 원점.

        비전이 없어도 되는 이유가 여기 있다. 플런저 헤드 높이를 미리 알 필요 없이
        촉각이 개체 편차를 실시간으로 흡수한다 (제안서 §4).
        """
        log = self.get_logger()
        self.state("searching")

        if self.dry_run:
            time.sleep(0.5)
            self.contact(0.0, CONTACT_N, True)
            return 0.0

        d = self.dsr
        d.set_ref_coord(d.DR_TOOL)
        d.task_compliance_ctrl()
        d.set_stiffnessx(STIFF_SEARCH, time=0.0)

        # 지난 사이클의 값으로 판단하지 않는다 (_rt_clear 주석 참고).
        self._rt_clear()
        if not self._rt_wait():
            log.error(f"{RT_WAIT_S:.0f}초 안에 rt_topic 을 못 받았습니다 — 하강하지 않습니다.")
            log.error(f"  {contract.rt_topic(contract.RT_FORCE, self.robot_id)}")
            log.error(f"  {contract.rt_topic(contract.RT_POSITION, self.robot_id)}")
            log.error(f"  타입은 {contract.RT_MSG_TYPE} 여야 합니다.")
            log.error("  session_check --ros-args -p mode:=check 로 실제 이름·타입을 확인하세요.")
            self.contact(None, 0.0, False)
            return None

        # 영점(Tare). 하강 직전, 아직 아무것도 안 닿은 상태에서 잡는다.
        self._fz0 = self._tare()
        log.info(f"  영점 Fz = {self._fz0:+.2f} N")

        # TODO(티칭): 접촉 예상 지점까지의 하강. amovel 로 비동기 하강시키고
        #   아래 루프가 힘을 보다가 stop(DR_SSTOP) 으로 멈추는 구조여야 한다.
        #   d.amovel(d.posx(0,0,-30,0,0,0), vel=SEARCH_SPEED, ref=d.DR_BASE,
        #            mod=d.DR_MV_MOD_REL)

        deadline = time.monotonic() + CONTACT_TIMEOUT
        while rclpy.ok() and not self._abort.is_set():
            # 스핀이 먼저다. 검사부터 하면 이번 반복의 판단이 직전 반복의
            # 값으로 내려진다 — 루프 첫 바퀴에서 특히 위험하다.
            rclpy.spin_once(self, timeout_sec=0.01)
            dfz = self.delta_fz()
            if dfz is not None and dfz >= CONTACT_N:
                # TODO(티칭): d.stop(d.DR_SSTOP)
                log.info(f"  접촉 감지 — ΔFz {dfz:.2f} N (원시 {self._force_z:+.2f})")
                z = self._pos_z if self._pos_z is not None else 0.0
                self.contact(z, dfz, True)
                return z
            if time.monotonic() > deadline:
                log.warn(f"{CONTACT_TIMEOUT:.0f}초 안에 접촉을 못 잡았습니다.")
                log.warn("rt_topic 이 오고 있는지, CONTACT_N 이 잡음보다 큰지 확인하세요.")
                # 접촉을 못 잡은 것도 화면이 알아야 한다. 조용히 실패하면
                # 조작자는 지그가 빈 것인지 감지가 안 되는 것인지 구분할 수 없다.
                self.contact(self._pos_z, dfz or 0.0, False)
                return None
        return None

    def press_and_record(self, z_origin):
        """등속 가압하며 힘–변위를 모은다. 이 구간이 곡선 본체다."""
        self.state("pressing")
        samples = []
        t0 = time.monotonic()

        if not self.dry_run:
            d = self.dsr
            d.set_stiffnessx(STIFF_PRESS, time=0.0)
            # TODO(티칭): 등속 가압. 비동기로 보내고 아래 루프가 샘플을 모은다.
            #   d.amovel(d.posx(0,0,-PRESS_STROKE,0,0,0), vel=PRESS_SPEED,
            #            ref=d.DR_BASE, mod=d.DR_MV_MOD_REL)

        expected = PRESS_STROKE / PRESS_SPEED
        while rclpy.ok() and not self._abort.is_set():
            t = time.monotonic() - t0

            if self.dry_run:
                # 로봇 없이 파이프라인을 확인하기 위한 가짜 진행
                disp = min(PRESS_STROKE, PRESS_SPEED * t)
                force = 18.0 * min(1.0, disp) if disp < 2.5 else 8.0
            else:
                if self._pos_z is None or self._force_z is None:
                    # 여기서 그냥 continue 하면 아래 타임아웃 검사를 건너뛰어
                    # 탈출구가 없어진다 — rt 가 안 오면 영원히 돈다.
                    if t > expected * 2.5:
                        self.get_logger().warn("가압 중 rt_topic 수신 없음 — 중단합니다.")
                        break
                    rclpy.spin_once(self, timeout_sec=0.01)
                    continue
                disp = -(self._pos_z - z_origin)   # 눌러 들어간 거리를 양수로
                # 곡선도 영점 기준이다. 원시 |Fz| 를 실으면 툴 하중이 그대로
                # break_loose 에 얹혀 관리한계와 축이 어긋난다.
                force = self.delta_fz()

            samples.append(contract.pack_sample(t, disp, force))
            self.sample(t, disp, force)

            if disp >= PRESS_STROKE or t > expected * 2.5:
                break
            rclpy.spin_once(self, timeout_sec=0.0)
            time.sleep(0.005)

        return samples

    # ── 한 개 검사 ────────────────────────────────────────────────────
    def inspect_one(self):
        """접촉점 탐색 → 가압 → 판정. 순응 제어는 반드시 해제하고 나온다."""
        log = self.get_logger()
        try:
            z0 = self.find_contact()
            if z0 is None:
                self.state("error", "접촉점 탐색 실패")
                return None
            samples = self.press_and_record(z0)
        finally:
            # SAF-04. 예외로 빠져도 순응 제어가 켜진 채 남지 않게 한다.
            if not self.dry_run and self.dsr:
                try:
                    self.dsr.release_force(time=0.0)
                    self.dsr.release_compliance_ctrl()
                    self.dsr.set_ref_coord(self.dsr.DR_BASE)
                except Exception as exc:
                    log.error(f"순응 제어 해제 중 오류: {exc}")

        self.state("judging")
        try:
            m = metrics.compute(samples)
        except metrics.NotEnoughData as exc:
            log.warn(f"지표 산출 실패: {exc}")
            self.state("error", str(exc))
            return None

        if self.limits:
            verdict, reasons = metrics.judge(m, self.limits)
        else:
            verdict, reasons = "ok", ["관리한계 미수립 — 판정 생략"]

        self.pub_result.publish(String(data=contract.pack_result(
            index=self.index,
            break_loose_n=round(m["break_loose_n"], 3),
            glide_mean_n=round(m["glide_mean_n"], 3),
            ripple_pp_n=round(m["ripple_pp_n"], 3),
            verdict=verdict, reasons=reasons, limits=self.limits,
            csv_path="",
            contact_z_mm=self._contact_z,   # 이 곡선의 변위 원점
        )))
        log.info(f"    ① {m['break_loose_n']:.2f}  ② {m['glide_mean_n']:.2f}  "
                 f"③ {m['ripple_pp_n']:.2f}  →  {verdict.upper()}")
        return verdict

    # ── 사이클 ────────────────────────────────────────────────────────
    def cycle(self):
        """트레이 한 칸: 취출 → 삽입 → 검사 → 분류."""
        self.state("picking")
        # TODO(티칭): 팔레트 패턴으로 index 번째 좌표 산출 → movej 접근 → movel 하강 → 파지
        self.state("inserting")
        # TODO(티칭): 지그로 직선 삽입. 삽입력을 보며 안착 확인, 미달이면 재시도

        verdict = self.inspect_one()

        self.state("sorting", verdict or "-")
        # TODO(티칭): verdict 에 따라 OK / NG 슈트로 movec 배출
        return verdict

    def run(self):
        log = self.get_logger()
        log.info("대기 중 — /inspection/start 를 부르면 시작합니다")
        while rclpy.ok():
            if not self._run_flag.is_set():
                self.state("idle")
                while rclpy.ok() and not self._run_flag.is_set():
                    rclpy.spin_once(self, timeout_sec=0.1)
                continue

            self.cycle()
            self.index += 1

            if self.index >= self.tray_size:
                log.info(f"트레이 {self.tray_size}개 소진 — 정지합니다")
                self._run_flag.clear()
                self.index = 0


def main(args=None):
    rclpy.init(args=args)
    node = InspectionNode()
    try:
        if node.setup():
            node.run()
    except KeyboardInterrupt:
        node.get_logger().warn("사용자 중단")
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
