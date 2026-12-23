#!/usr/bin/env python3
"""08/21 로봇 세션용 측정 도구. **로봇을 움직이지 않는다.**

로봇 점유 시간이 짧다. 한 번 붙었을 때 아래 질문을 다 해결하려고 만들었다.

    check       rt_topic 이 살아 있나, 실제 몇 Hz 로 오나, 서비스 폴링과 비교하면?
    resolution  가만히 있을 때 힘 값이 얼마나 흔들리나 (= 실질 분해능)
    capture     힘·변위를 CSV 로 남긴다 (리플레이·주말 작업용 원본)

사용
    ros2 run syringe_inspection session_check --ros-args -p mode:=check
    ros2 run syringe_inspection session_check --ros-args -p mode:=resolution -p seconds:=20.0
    ros2 run syringe_inspection session_check --ros-args -p mode:=capture -p seconds:=30.0

resolution 은 이렇게 쓴다
    1) 툴에 아무것도 안 단 상태로 한 번 → 잡음 바닥(σ)
    2) 알고 있는 무게(예: 500 g = 4.9 N)를 매달고 다시 → 평균 차이
    두 결과를 비교하면 "0.2 N 을 구분할 수 있는가" 에 수치로 답할 수 있다.
"""

import statistics
import sys
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32MultiArray, Float64MultiArray

from syringe_inspection import contract

#: 그래프에서 찾은 타입 문자열 → 실제 메시지 클래스.
#: 타입을 잘못 잡으면 구독이 **조용히** 아무것도 못 받는다. 예전에 이 파일이
#: Float32 로 구독하고 있어서, rt_topic 이 켜져 있어도 "없음" 이라고 보고했다.
_MSG_TYPES = {
    "std_msgs/msg/Float64MultiArray": Float64MultiArray,
    "std_msgs/msg/Float32MultiArray": Float32MultiArray,
}

ROBOT_ID = contract.ROBOT_ID   #: 단일 원천은 contract.py
Z = 2  # 힘·위치 배열에서 Z 성분 인덱스


class SessionCheck(Node):
    def __init__(self):
        super().__init__("session_check", namespace=ROBOT_ID)
        self.declare_parameter("mode", "check")
        self.declare_parameter("seconds", 10.0)
        self.declare_parameter("robot_id", ROBOT_ID)
        self.declare_parameter("out", "")

        self.mode = str(self.get_parameter("mode").value)
        self.seconds = float(self.get_parameter("seconds").value)
        self.robot_id = str(self.get_parameter("robot_id").value)
        self.out = str(self.get_parameter("out").value)

        self.force = []   # (t, fz)
        self.pos = []     # (t, z_mm)
        self.t0 = time.monotonic()

        # **이름도 타입도 그래프에서 찾는다.** 계약의 기본값은 두산 소스
        # (dsr_controller2.cpp) 기준이지만 설치 버전이 다를 수 있고,
        # 짐작이 틀리면 구독이 조용히 죽어서 "rt_topic 이 꺼져 있나 보다" 로
        # 오진하게 된다 — 실제로 그렇게 헤맸다.
        self.force_topic, force_type = self._resolve(contract.RT_FORCE)
        self.pos_topic, pos_type = self._resolve(contract.RT_POSITION)

        if force_type:
            self.create_subscription(force_type, self.force_topic, self._on_force, 50)
        if pos_type:
            self.create_subscription(pos_type, self.pos_topic, self._on_pos, 50)

    def _resolve(self, key):
        """그래프에서 key 로 끝나는 토픽을 찾아 (이름, 메시지 클래스) 반환.

        못 찾으면 계약의 기본 이름과 기본 타입으로 돌려준다 — 아직 안 떠
        있을 수도 있으니 구독은 걸어둔다.
        """
        want = contract.rt_topic(key, self.robot_id)
        found = []
        for name, types in self.get_topic_names_and_types():
            if name.rsplit("/", 1)[-1] == key:
                found.append((name, types[0] if types else ""))
        if not found:
            return want, _MSG_TYPES.get(contract.RT_MSG_TYPE)

        # 계약이 기대한 이름이 있으면 그것을, 없으면 찾은 첫 번째를 쓴다
        name, tname = next((f for f in found if f[0] == want), found[0])
        cls = _MSG_TYPES.get(tname)
        log = self.get_logger()
        if name != want:
            log.warn(f"  {key}: 계약은 {want} 인데 실제는 {name}")
            log.warn(f"    맞추려면  export RT_TOPIC_PREFIX={name.rsplit('/', 1)[0]}")
        if tname != contract.RT_MSG_TYPE:
            log.warn(f"  {key}: 계약은 {contract.RT_MSG_TYPE} 인데 실제는 {tname}")
        if cls is None:
            log.error(f"  {key}: 모르는 타입 {tname} — 구독할 수 없습니다")
        return name, cls

    def _on_force(self, msg):
        if len(msg.data) > Z:
            self.force.append((time.monotonic() - self.t0, float(msg.data[Z])))

    def _on_pos(self, msg):
        if len(msg.data) > Z:
            self.pos.append((time.monotonic() - self.t0, float(msg.data[Z])))

    # ── 공통 ──────────────────────────────────────────────────────────
    def collect(self, seconds, label):
        log = self.get_logger()
        log.info(f"{label} — {seconds:.0f}초 수집 시작. 로봇을 건드리지 마세요.")
        self.force.clear()
        self.pos.clear()
        self.t0 = time.monotonic()
        deadline = self.t0 + seconds
        while rclpy.ok() and time.monotonic() < deadline:
            rclpy.spin_once(self, timeout_sec=0.05)
            left = deadline - time.monotonic()
            if int(left) != int(left + 0.05):
                log.info(f"  {left:.0f}초 남음  (힘 {len(self.force)} / 위치 {len(self.pos)} 샘플)")
        log.info(f"{label} — 수집 종료")

    @staticmethod
    def rate_of(series):
        """실제 수신 주기 [Hz] 와 최대 간격 [ms]."""
        if len(series) < 3:
            return None, None
        gaps = [b[0] - a[0] for a, b in zip(series, series[1:])]
        mean_gap = sum(gaps) / len(gaps)
        return (1.0 / mean_gap if mean_gap > 0 else None), max(gaps) * 1000.0

    # ── 모드 ──────────────────────────────────────────────────────────
    def run_check(self):
        log = self.get_logger()
        log.info("=" * 62)
        log.info(" rt_topic 진단 — 로봇을 움직이지 않습니다")
        log.info("=" * 62)

        graph = dict(
            (n, t[0] if t else "?") for n, t in self.get_topic_names_and_types())
        for label, topic in (("힘", self.force_topic), ("위치", self.pos_topic)):
            if topic in graph:
                log.info(f"  {label:4} {topic}")
                log.info(f"       타입 {graph[topic]}")
            else:
                log.info(f"  {label:4} {topic}  없음 ←")

        if self.force_topic not in graph or self.pos_topic not in graph:
            # 이름이 아예 다른 곳에 있는지 한 번 더 훑어준다
            hits = [n for n in graph if "rt_topic" in n or "tcp_force" in n
                    or "tcp_position" in n]
            if hits:
                log.error("")
                log.error("비슷한 이름이 그래프에 있습니다 — 계약 이름이 틀린 것입니다:")
                for h in sorted(hits):
                    log.error(f"    {h}   [{graph[h]}]")
                log.error(f"  export RT_TOPIC_PREFIX={sorted(hits)[0].rsplit('/', 1)[0]}")
            log.error("")
            log.error("rt_topic 이 발행되지 않고 있습니다. 컨트롤러에서 켜야 합니다.")
            log.error("  dsr_controller2 파라미터:")
            log.error("    use_rt_topic_pub: true")
            log.error("    rt_timer_ms: 10                 # 100 Hz")
            log.error("    rt_topic_keys: ['external_tcp_force', 'actual_tcp_position']")
            log.error("  브링업 런치의 params 파일에 넣거나 --ros-args -p 로 넘기세요.")
            log.error("  켠 뒤 다시 실행하면 실제 주기를 재줍니다.")
            return False

        self.collect(min(self.seconds, 10.0), "주기 측정")

        ok = True
        for label, series in (("힘", self.force), ("위치", self.pos)):
            hz, gap = self.rate_of(series)
            if hz is None:
                log.error(f"  {label}: 샘플이 {len(series)}개뿐 — 토픽은 있는데 데이터가 안 옵니다")
                ok = False
                continue
            log.info(f"  {label}: {hz:6.1f} Hz  (최대 간격 {gap:.0f} ms, {len(series)} 샘플)")
            if hz < 20:
                log.warn(f"  {label}: 20 Hz 미만입니다. 가압 속도를 낮춰 샘플 밀도를 확보하세요.")
                ok = False

        log.info("")
        log.info("판정: " + ("rt_topic 사용 가능 — 이 경로로 간다" if ok
                             else "부족 — 가압 속도 하향 또는 서비스 폴링 병행 검토"))
        return ok

    def run_resolution(self):
        log = self.get_logger()
        log.info("=" * 62)
        log.info(" 힘 분해능 실측 — Go/No-Go 판정용")
        log.info("=" * 62)
        log.info(" 로봇을 정지 상태로 두세요. 진동·접촉이 있으면 값이 오염됩니다.")

        self.collect(self.seconds, "정지 상태 잡음")

        if len(self.force) < 10:
            log.error(f"샘플이 {len(self.force)}개뿐입니다. mode:=check 로 토픽부터 확인하세요.")
            return False

        fz = [v for _, v in self.force]
        mean = statistics.mean(fz)
        sd = statistics.pstdev(fz)
        pp = max(fz) - min(fz)
        hz, _ = self.rate_of(self.force)

        log.info("")
        log.info(f"  샘플 수      {len(fz)}  ({hz:.1f} Hz)" if hz else f"  샘플 수 {len(fz)}")
        log.info(f"  평균         {mean:+8.3f} N")
        log.info(f"  표준편차 σ   {sd:8.3f} N")
        log.info(f"  peak-to-peak {pp:8.3f} N")
        log.info("")
        log.info(f"  실질 분해능 ≈ 3σ = {3 * sd:.3f} N")
        log.info("   (이보다 작은 힘 차이는 잡음과 구분되지 않는다고 본다)")
        log.info("")
        log.info(" 다음 단계 — 알고 있는 무게를 매달고 다시 실행하세요.")
        log.info("   500 g = 4.90 N / 200 g = 1.96 N / 100 g = 0.98 N")
        log.info("   두 번의 평균 차이가 실제 하중과 맞으면 측정이 신뢰할 만합니다.")

        target = 0.2  # 제안서가 가정한 분해능
        if 3 * sd <= target:
            log.info(f"\n  GO — 3σ 가 가정값 {target} N 이내입니다.")
        else:
            log.warn(f"\n  주의 — 3σ 가 가정값 {target} N 을 넘습니다 ({3 * sd:.3f} N).")
            log.warn("  이동 평균 필터, 가압 속도 하향, 로드셀 병설을 검토하세요.")
            log.warn("  다만 시린지 힘 범위는 5~20 N 이므로, 이 수준이 곧 실패는 아닙니다.")
        return True

    def run_capture(self):
        log = self.get_logger()
        log.info("=" * 62)
        log.info(" 곡선 캡처 — 리플레이·주말 작업용 원본을 만듭니다")
        log.info("=" * 62)
        log.info(" 수집 중에 플런저를 가압하세요 (티치펜던트 수동 또는 별도 노드).")

        self.collect(self.seconds, "곡선 캡처")

        if len(self.force) < 10 or len(self.pos) < 10:
            log.error(f"샘플 부족 (힘 {len(self.force)} / 위치 {len(self.pos)})")
            return False

        samples = self.merge()
        z0 = samples[0][1]
        # 눌러 들어간 거리를 양수로. 가압은 -Z 방향이므로 부호를 뒤집는다.
        rows = [contract.pack_sample(t, -(z - z0), f) for t, z, f in samples]

        path = self.out or f"/tmp/capture_{time.strftime('%Y%m%d_%H%M%S')}.csv"
        hz, _ = self.rate_of(self.force)
        contract.write_csv(path, rows, {
            "source": "session_check capture",
            "robot_id": self.robot_id,
            "rate_hz": f"{hz:.1f}" if hz else "?",
            "n": len(rows),
        })
        log.info(f"\n  {len(rows)} 샘플 저장 → {path}")
        log.info(f"  변위 {min(r[1] for r in rows):.1f} ~ {max(r[1] for r in rows):.1f} mm")
        log.info(f"  힘   {min(r[2] for r in rows):.1f} ~ {max(r[2] for r in rows):.1f} N")
        log.info("\n  이 파일을 레포에 넣으면 주말에 로봇 없이 웹을 만들 수 있습니다.")
        log.info(f"  ros2 run syringe_inspection replay_node --ros-args -p csv:={path}")
        return True

    def merge(self):
        """힘과 위치를 시간 기준으로 맞춘다. 위치를 힘 시각에 최근접 매칭한다."""
        out = []
        pi = 0
        for t, f in self.force:
            while pi + 1 < len(self.pos) and abs(self.pos[pi + 1][0] - t) <= abs(self.pos[pi][0] - t):
                pi += 1
            out.append((t, self.pos[pi][1], f))
        return out


def main(args=None):
    rclpy.init(args=args)
    node = SessionCheck()
    log = node.get_logger()
    try:
        runner = {
            "check": node.run_check,
            "resolution": node.run_resolution,
            "capture": node.run_capture,
        }.get(node.mode)
        if runner is None:
            log.error(f"모르는 mode: {node.mode} (check / resolution / capture)")
        else:
            runner()
    except KeyboardInterrupt:
        log.warn("사용자 중단")
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
