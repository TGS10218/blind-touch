#!/usr/bin/env python3
"""곡선 데이터 소스. ROS 가 있으면 토픽을, 없으면 합성 곡선을 흘린다.

**ROS 없이도 백엔드가 뜬다.** 웹 담당자가 ROS 2 를 소싱하지 않고도
프론트엔드를 만들 수 있어야 하기 때문이다. 계약(contract.py)이 같으므로
나중에 소스만 바뀐다.

판정 로직과 곡선 생성기는 ROS 패키지의 것을 **그대로 가져다 쓴다.**
두 벌로 만들면 화면과 노드의 판정이 갈린다.
"""

import asyncio
import json
import os
import time

#: 판정·전송 계층은 전부 node_contract 를 지난다. 여기서 ROS 패키지를 직접
#: import 하지 않는다 — 어느 패키지를 보는지가 한 곳에만 적혀 있어야
#: 화면과 노드의 판정이 갈리지 않는다 (2026-08-25 통일 결정).
from app import node_contract  # noqa: E402
from app import node_contract as contract  # noqa: E402  (토픽·샘플 상수)
from app.motion_log import MotionLog  # noqa: E402


def _offer(q, msg):
    """구독자 큐에 넣는다. 가득 차면 **가장 오래된 것을 버리고** 새 것을 넣는다.

    예전에는 느린 구독자를 subscribers 에서 잘라냈다. 그런데 WebSocket 은 열린
    채로 남아서, stream() 이 `await q.get()` 에서 영영 깨지 않고 브라우저의
    onclose 도 안 떴다 — 화면은 "연결됨" 인 채로 데이터만 얼어붙고 재연결도
    돌지 않았다. 곡선은 실시간이 중요하니, 버릴 것은 구독자가 아니라
    오래된 점이다.
    """
    while True:
        try:
            q.put_nowait(msg)
            return
        except asyncio.QueueFull:
            try:
                q.get_nowait()          # 가장 오래된 것을 흘려보내고 다시 시도
            except asyncio.QueueEmpty:
                return                  # 그 사이 소비자가 비웠다 — 다음 것에 실린다


class Source:
    """샘플·상태·결과를 구독자에게 밀어주는 공통 인터페이스."""

    def __init__(self):
        self.subscribers = set()
        self.latest_state = {"state": "idle", "index": None, "message": ""}
        self.latest_result = None
        self.latest_contact = None  # 마지막 접촉 감지 (하강 정지 지점)
        self.latest_force = None    # 마지막 원시 외력. 하강 중 화면이 비지 않게
        #: 그 값을 받은 시각(monotonic). 페이로드에 시각이 없으면 "얼어붙은
        #: 마지막 값" 과 "방금 들어온 값" 을 구분할 방법이 없다 — 안전 판단을
        #: 타임스탬프 없는 캐시로 하던 것이 여러 가드의 공통 뿌리였다.
        self.latest_force_at = 0.0
        self.limits = None
        self.store = None          # main 이 붙여준다. 없으면 저장하지 않는다
        self.ros_error = None      # 합성으로 떨어졌을 때 그 이유. /api/status 로 노출
        self._buffer = []          # 진행 중인 곡선. pressing 에서 비우고 result 에서 저장
        #: 로봇이 실제로 움직인 기록. ROS 모드에서는 rt_topic 위치가, 합성
        #: 모드에서는 가짜 하강 궤적이 들어온다 — 로봇 없이도 화면을 확인할
        #: 수 있어야 한다.
        self.motion = MotionLog()

    async def publish(self, kind, payload):
        # 곡선 버퍼링은 여기 한 곳에서만 한다. 소스가 합성이든 ROS 든 같게 동작한다.
        if kind == "sample":
            self._buffer.append(
                [payload["t_s"], payload["disp_mm"], payload["force_n"]])
        elif kind == "state":
            self.latest_state = payload
            # 어느 노드가 보낸 상태인지에 따라 이름이 다르다 (node_contract).
            # 구 pressing / 신 inspecting 이 같은 자리다.
            st = payload.get("state")
            if st in node_contract.CURVE_START_STATES:
                self._buffer = []
            if st in node_contract.DESCENT_START_STATES:
                # 새 하강이 시작됐다. 이전 접촉 지점을 남겨두면 화면이 거짓말을 한다.
                self.latest_contact = None
        elif kind == "contact":
            self.latest_contact = payload
        elif kind == "force":
            # 원시 외력은 보관만 한다. 버퍼링 대상이 아니다 (곡선이 아니라 상시 스트림).
            self.latest_force = payload
            self.latest_force_at = time.monotonic()
        elif kind == "motion":
            # 곡선과 달리 검사와 무관한 움직임도 남는다. 화면 목록은
            # 메모리에서 그리지만, 나중에 되돌아볼 것은 DB 에 있어야 한다
            # (하루 1회 git 백업이 DB 전체를 덤프한다 — docs/db-backup.md).
            payload["run_id"] = self._save_motion(payload)
        elif kind == "result":
            # 이 검사의 변위 원점을 결과에 박아둔다. 나중에 곡선을 다시 볼 때
            # "어느 높이에서 잰 것인가"를 되찾을 방법이 이것뿐이다.
            if self.latest_contact and payload.get("contact_z_mm") is None:
                payload["contact_z_mm"] = self.latest_contact.get("z_mm")
            # 신 노드는 slot_idx/code 로 준다. store 와 화면이 아는 형태로 맞춘다.
            # (payload 자체는 그대로 흘려보낸다 — destination 같은 저쪽 필드를
            #  화면이 그대로 쓸 수 있어야 한다.)
            payload.update(node_contract.normalize_result(payload))
            self.latest_result = payload
            payload["run_id"] = self._save(payload)

        msg = json.dumps({"kind": kind, "data": payload}, ensure_ascii=False)
        for q in self.subscribers:
            _offer(q, msg)

    def _save_motion(self, ev):
        """움직임 저장. 실패해도 로봇은 계속 움직여야 하므로 삼킨다."""
        if not self.store:
            return None
        try:
            return self.store.save_motion(ev)
        except Exception as exc:
            print(f"[source] 움직임 저장 실패 (동작은 계속됩니다): {exc}")
            return None

    def _save(self, result):
        """이력 저장. 실패해도 검사는 계속되어야 하므로 삼킨다."""
        if not self.store or not self._buffer:
            return None
        try:
            return self.store.save(result, self._buffer)
        except Exception as exc:
            print(f"[source] 이력 저장 실패 (검사는 계속됩니다): {exc}")
            return None

    def telemetry_snapshot(self):
        """로봇 텔레메트리 한 장. ROS 소스가 아니면 없다."""
        return None

    def subscribe(self):
        q = asyncio.Queue(maxsize=2000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q):
        self.subscribers.discard(q)


#: 합성 하강의 파라미터. 실제 노드(force_publisher_logger / inspection_node)의
#: 기본값과 같은 수를 쓴다 — 화면 눈금이 실물과 다르면 리허설이 의미가 없다.
SYNTH_STANDBY_Z_MM = 412.0    # 준비 위치 TCP Z
SYNTH_CONTACT_Z_MM = 287.4    # 플런저 상단에 닿는 높이
SYNTH_THRESHOLD_N = 30.0      # |ΔFz| 임계치
SYNTH_DESCENT_MM_S = 20.0     # 하강 속도 (VEL_X)
SYNTH_NOISE_N = 0.9           # 접촉 전 센서 잡음 (실측이 아니라 눈대중)

#: 합성 하강이 서 있는 자리의 TCP X·Y [mm]. 검사 트레이의 티칭 좌표를 그대로
#: 쓴다 (ws_cobot1/src/m0609_syringe_inspection/config/poses.yaml 의
#: inspect_tray.origin_pose). 0,0 으로 두면 로봇 회전축 위에 서 있는 셈이라
#: 히스토리의 개략도가 실물과 전혀 다른 그림(제자리에 선 막대)이 된다.
SYNTH_TRAY_XY = (425.5, -53.5)


class SyntheticSource(Source):
    """ROS 없이 도는 소스. 정상 3 + 불량 3 을 순환한다."""

    def __init__(self, rate_hz=100.0, gap_sec=2.0):
        super().__init__()
        self.rate_hz = rate_hz
        self.gap_sec = gap_sec
        self.running = True
        self.index = 0
        self._tick = 0
        # 5대 코드를 돌아가며 흘린다. 화면에서 양품·재활용·폐기가 다 나와야
        # 색과 문구를 로봇 없이 리허설할 수 있다.
        self._codes = [0, 1, 2, 3, 4]
        self._curves = []
        for code in self._codes:
            made = node_contract.synth_curve(code)
            if made:
                self._curves.append((code, made))
        self.limits = node_contract.spec_limits()
        if not self._curves:
            self.ros_error = (f"합성 곡선을 만들지 못했습니다 "
                              f"({node_contract.load_error})")

    def start(self):
        self.running = True

    def stop(self):
        self.running = False

    def estop(self):
        """ok=False 다 — 로봇에 move_stop 이 **나가지 않았다.**

        합성 소스는 스트림만 멈춘다. 실기 브링업이 떠 있는데 백엔드가
        (소싱 실수 등으로) 합성으로 떨어져 있으면, 웹 긴급 정지는 아무것도
        세우지 못한다. 그걸 성공으로 보고하면 조작자는 세워졌다고 믿는다.
        """
        self.running = False
        return False, ("합성 모드 — 로봇에 정지 명령이 나가지 않았습니다. "
                       "로봇이 움직이고 있다면 물리 E-Stop 을 누르세요")

    async def run(self):
        dt = 1.0 / self.rate_hz
        while True:
            if not self.running:
                await asyncio.sleep(0.2)
                continue

            if not self._curves:
                await asyncio.sleep(1.0)
                continue
            code, (curve, stop_z) = self._curves[self.index % len(self._curves)]
            label = f"#{self.index}"

            # 가압 전에 접촉 탐색 하강을 먼저 흘린다. 실제 순서와 같아야
            # 화면(게이지 → 접촉 → 곡선)을 로봇 없이 리허설할 수 있다.
            #
            # 상태는 여기서 **한 번만** 낸다. inspecting 은 곡선 버퍼와 접촉
            # 지점을 둘 다 비우는 신호라(node_contract), 가압 직전에 또 내면
            # 방금 잡은 접촉 Z 가 지워진다.
            if not await self._descend(label):
                continue

            t0 = time.monotonic()
            for row in curve:
                if not self.running:
                    break
                await self.publish("sample", contract.unpack_sample(row))
                await asyncio.sleep(dt)

            if self.running:
                await self._judge(curve, stop_z, time.monotonic() - t0)
            self.index += 1
            await asyncio.sleep(self.gap_sec)

    async def _descend(self, label):
        """순응 하강 → 접촉 감지 → 정지. 실패(중단)하면 False."""
        # slot_idx·total_slots 는 신 검사 노드가 보내는 필드다. 합성 소스도
        # 같이 보낸다 — 화면의 슬롯 진행 표시를 로봇 없이 리허설하려면
        # 여기서도 나와야 한다. 리허설에서 못 본 것은 실기에서 처음 본다.
        await self.publish("state", {
            "state": "inspecting", "index": self.index, "message": label,
            "slot_idx": self.index % max(1, len(self._curves)),
            "total_slots": max(1, len(self._curves)),
            "phase": 1,
        })

        # 개체마다 플런저 높이가 조금씩 다르다. 접촉 Z 를 흔들어 둬야
        # 화면이 "매번 같은 숫자"라는 착각을 주지 않는다.
        contact_z = SYNTH_CONTACT_Z_MM + ((self.index * 37) % 41 - 20) * 0.12

        dt, z = 1.0 / 30.0, SYNTH_STANDBY_Z_MM
        step = SYNTH_DESCENT_MM_S * dt
        while self.running and z > contact_z - 2.0:
            z -= step
            # 접촉 전에는 잡음뿐, 닿는 순간부터 급격히 선다.
            gap = z - contact_z
            # 닿기 전에도 센서 잡음은 있다. 0 에 딱 붙어 있으면 임계치를
            # 얼마로 잡을지 리허설할 수 없다 (실측 3σ 는 session_check 가 잰다).
            noise = SYNTH_NOISE_N * (((self._tick * 7919) % 101) / 100.0)
            self._tick += 1
            dfz = noise if gap > 0 else min(SYNTH_THRESHOLD_N * 1.15,
                                            (-gap) * 22.0 + noise)
            await self.publish("force", {
                "fz_n": round(dfz, 3),
                "delta_fz_n": round(dfz, 3),
                "threshold_n": SYNTH_THRESHOLD_N,
                "z_mm": round(z, 3),
            })
            # 실기에서는 rt_topic 위치가 이 자리를 채운다. 합성에서도 흘려야
            # 움직임 기록 화면을 로봇 없이 확인할 수 있다.
            # 관절값은 넣지 않는다. 합성 모드에는 joint_states 가 없고,
            # 없는 자세를 지어내면 히스토리가 "기록된 관절값" 이라고 말하게
            # 된다. 자세 개략도는 이 TCP 로 역산해서 근사로 그린다.
            ev = self.motion.feed(
                [*SYNTH_TRAY_XY, z, 0.0, 180.0, 0.0], busy=True)
            if ev:
                await self.publish("motion", ev)
            if dfz >= SYNTH_THRESHOLD_N:
                ev = self.motion.flush(busy=True)   # 접촉으로 하강이 멎었다
                if ev:
                    await self.publish("motion", ev)
                await self.publish("contact", {
                    "index": self.index,
                    "z_mm": round(z, 3),
                    "delta_fz_n": round(dfz, 3),
                    "threshold_n": SYNTH_THRESHOLD_N,
                    "stopped_by_force": True,
                })
                return True
            await asyncio.sleep(dt)

        if not self.running:
            return False

        # 임계치에 닿지 못한 채 목표 깊이까지 내려간 경우 — 빈 지그·미삽입.
        await self.publish("contact", {
            "index": self.index, "z_mm": round(z, 3), "delta_fz_n": 0.0,
            "threshold_n": SYNTH_THRESHOLD_N, "stopped_by_force": False,
        })
        return True

    async def _judge(self, curve, stop_z, elapsed):
        """노드가 쓰는 그 판정 함수를 그대로 부른다 (node_contract.evaluate).

        예전에는 여기서 기준선 ± kσ 로 따로 판정했다. 화면과 노드가 다른
        기준을 쓰던 시절의 잔재라, 리허설에서 본 판정이 실기에서 달랐다.
        """
        out = node_contract.evaluate(curve, stop_z)
        if out is None:
            await self.publish("state", {"state": "error", "index": self.index,
                                         "message": f"판정 모듈을 읽지 못했습니다 "
                                                    f"({node_contract.load_error})"})
            return
        out["index"] = self.index
        out["label"] = f"#{self.index}"
        out["elapsed_s"] = round(elapsed, 2)
        out["limits"] = self.limits          # 판정에 쓴 기준을 결과에 박아둔다
        await self.publish("result", out)
        # 한 개체가 끝났다. idle 로 돌려놔야 수동 조작 잠금이 풀린다.
        await self.publish("state", {"state": "idle", "index": self.index,
                                     "message": out.get("verdict", "")})


def make_source():
    """환경에 맞는 소스를 만든다. ROS 가 안 붙으면 이유를 남기고 합성으로 간다."""
    ros_error = None
    if os.environ.get("USE_ROS", "1") == "1":
        try:
            from app.ros_bridge import RosSource
            return RosSource(), "ros"
        except Exception as exc:      # rclpy 없음 · 소싱 안 됨 등
            import traceback
            traceback.print_exc()
            ros_error = f"{type(exc).__name__}: {exc}"
            print(f"[source] ROS 연동 불가 → 합성 곡선으로 돕니다: {exc}")
    src = SyntheticSource()
    src.ros_error = ros_error         # 화면·curl 에서 원인을 볼 수 있게
    return src, "synthetic"
