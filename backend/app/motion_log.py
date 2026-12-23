#!/usr/bin/env python3
"""로봇이 움직였다는 사실을, **누가 시켰든** 잡아서 이벤트로 남긴다.

왜 필요한가
    웹 화면은 지금까지 "웹이 시킨 것" 만 알았다. 그런데 로봇은 웹 말고도
    움직인다 — 티칭 펜던트로 자세를 잡거나, 누가 자기 SSH 에서 노드를
    띄우거나, 검사 노드가 시퀀스를 돌거나. 그동안 화면은 조용했다.

    지켜보는 사람 입장에서는 그게 제일 답답한 구간이다. "지금 누가 뭘 하고
    있는지" 를 물어봐야만 알 수 있었다.

무엇을 보는가
    `rt_topic/actual_tcp_position` 하나다. 이건 **컨트롤러가 내보내는 실제
    위치**라 명령의 출처와 무관하다. 펜던트로 움직여도 값이 바뀐다.
    그래서 이 모듈은 "명령" 이 아니라 "결과" 를 본다.

출처는 어떻게 아는가
    확실히는 모른다. 추정한다.
    웹이 명령을 낼 때마다 note() 로 표시를 남기고, 움직임이 시작된 시각
    근처에 그 표시가 있으면 웹이 시킨 것으로 본다. 검사 노드가 busy 면
    노드로 본다. 둘 다 아니면 **"외부"** 다 — 펜던트이거나 남의 SSH 이거나.

    틀릴 수 있다. 그래서 화면에도 "외부" 라고만 쓰고 단정하지 않는다.
"""

import math
import os
import time

#: **기준점에서** 이만큼(mm) 넘게 벗어나면 움직인 것으로 본다.
#:
#: 연속한 두 샘플을 비교하면 안 된다. 로봇이 20mm/s 로 가고 rt_topic 이
#: 100Hz 면 샘플 하나에 0.2mm 라, 어떤 임계값을 잡아도 느린 이동을 통째로
#: 놓친다. 그래서 "쉬고 있던 기준점" 을 두고 거기서 누적으로 잰다 —
#: 0.2mm 씩 여덟 번이면 1.5mm 를 넘는다.
MOVE_MM = float(os.environ.get("MOTION_MOVE_MM", "1.5"))

#: **이미 움직이는 중일 때** 는 이 값으로 잰다. 시작 임계값보다 훨씬 작다.
#:
#: 검사 가압은 1.67mm/s 다. 그 속도로는 기준점이 1.5mm 쌓이는 데 0.9초가
#: 걸리고, 더 느리면 정지 판정(STILL_S)보다 느려져서 **한 동작이 여러 건으로
#: 쪼개진다.** 시작할 때만 잡음을 걸러내고, 일단 움직이기 시작하면 작은
#: 흐름도 "계속 움직이는 중" 으로 본다 — 틀릴 거면 길게 잡는 쪽이 낫다.
KEEP_MM = float(os.environ.get("MOTION_KEEP_MM", "0.3"))

#: 이만큼(도) 넘게 돌아도 움직인 것으로 본다. 제자리에서 자세만 바꾸는
#: 경우(펜던트 티칭에서 흔하다)를 놓치지 않으려는 것.
MOVE_DEG = float(os.environ.get("MOTION_MOVE_DEG", "2.0"))

#: 이 시간(초) 동안 더 안 움직이면 한 동작이 끝난 것으로 본다.
STILL_S = float(os.environ.get("MOTION_STILL_S", "1.2"))

#: 너무 짧은 것은 남기지 않는다. 흔들림 한 번에 이벤트가 쌓이면 목록이
#: 쓸모없어진다.
MIN_MM = float(os.environ.get("MOTION_MIN_MM", "3.0"))

#: 웹이 명령을 낸 뒤 이 시간(초) 안에 움직임이 시작되면 그 명령으로 본다.
#: 모션 명령은 컨트롤러까지 가는 데 시간이 걸린다.
CLAIM_S = float(os.environ.get("MOTION_CLAIM_S", "3.0"))

#: 메모리에 들고 있을 이벤트 수. 백엔드가 재시작되면 사라진다
#: (run_web.sh 는 --reload 라 코드를 저장하면 재시작된다).
KEEP = 200


#: TCP 포즈를 어느 채널에서 받아왔든 이 나이(초) 안이면 쓴다.
#:
#: rt_topic (`pos`)  100Hz 로 오지만 브링업의 use_rt_topic_pub 이 꺼져 있으면
#:                   아예 안 온다. 이 레포가 posx 폴링을 따로 두고 있는 이유다.
#: posx              get_current_posx 를 0.5초마다 부른다. rt_topic 없이도 온다.
POSE_SOURCES = (("pos", "t_pos", 1.5), ("posx", "t_posx", 3.0))

#: 관절값을 이 나이(초) 안이면 쓴다. joint_states 는 10Hz 상한으로 들어온다
#: (ros_bridge._on_joints). 위치보다 넉넉히 잡는다 — 관절이 잠깐 늦게 와도
#: 그 동작의 자세를 통째로 버릴 이유는 없다.
JOINT_FRESH_S = 2.0


def pick_joints(telemetry, now):
    """지금 쓸 관절값 J1~J6 [deg]. 신선하지 않으면 None.

    **TCP 만으로는 자세를 되살릴 수 없다.** 같은 TCP 자리를 팔꿈치가 선
    자세로도, 접힌 자세로도 잡을 수 있기 때문이다. 그래서 움직임 이벤트에
    관절값을 같이 남기고, 히스토리 화면이 그걸로 자세 개략도를 다시 그린다.

    위치(rt_topic·posx)와 관절(joint_states)은 **다른 채널**이다. 한쪽만
    살아 있는 현장이 실제로 있었으므로 (use_rt_topic_pub 이 꺼져 있던 건),
    관절이 없다고 움직임 기록 자체를 멈추지는 않는다 — 자세만 비운다.
    """
    v = telemetry.get("joints")
    t = telemetry.get("t_joints")
    if v and t is not None and (now - t) <= JOINT_FRESH_S and len(v) >= 6:
        try:
            return [float(x) for x in v[:6]]
        except (TypeError, ValueError):
            return None
    return None


def pick_pose(telemetry, now):
    """지금 쓸 TCP 포즈와 그 출처. 없으면 (None, None).

    **출처가 둘이라 신선한 쪽 하나만 고른다.** 둘을 같이 먹이면 값이 미세하게
    달라 기준점이 흔들려서, 가만히 있는데도 움직임이 잡힌다.

    rt_topic 만 보고 있었더니 그게 꺼진 현장에서 움직임이 한 건도 안 잡혔다.
    화면에는 "수신" 표시만 깜빡여서 더 헷갈렸다.
    """
    for key, stamp, fresh in POSE_SOURCES:
        v = telemetry.get(key)
        t = telemetry.get(stamp)
        if v and t is not None and (now - t) <= fresh and len(v) >= 3:
            return list(v), key
    return None, None


def _dist(a, b):
    """TCP 이동 거리 [mm]. 앞의 세 칸이 x, y, z 다."""
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _round6(joints):
    """관절값을 소수 둘째 자리로. 없으면 None 그대로."""
    return [round(float(v), 2) for v in joints] if joints else None


def _rot(a, b):
    """자세 변화량 [deg]. 뒤의 세 칸(rx, ry, rz) 중 제일 큰 것."""
    if len(a) < 6 or len(b) < 6:
        return 0.0
    return max(abs(a[i] - b[i]) for i in range(3, 6))


class MotionLog:
    """위치 스트림 → 움직임 이벤트.

    ROS 도 로봇도 필요 없다. feed() 에 위치를 넣으면 된다.
    """

    def __init__(self, keep=KEEP):
        self.events = []
        self._keep = keep
        self._anchor = None      # 이번 동작이 시작된 자세
        self._last = None        # 마지막으로 받은 자세
        self._ref = None         # 쉬고 있던 기준점. 여기서 누적으로 잰다
        self._ref_t = 0.0        # 기준점이 마지막으로 옮겨간 시각
        self._last_move_t = 0.0  # 마지막으로 "움직였다" 고 본 시각
        self._started_t = 0.0
        self._peak_mm_s = 0.0
        self._path_mm = 0.0      # 실제로 지나온 거리 (순변위와 다르다)
        # 자세 개략도를 되살리려고 같이 들고 다니는 관절값. 위치와 짝이
        # 맞아야 하므로 기준점(_ref)·마지막(_last) 과 같은 자리에서 옮긴다.
        self._anchor_joints = None
        self._last_joints = None
        self._ref_joints = None
        # 그리퍼 개폐도 같은 자리에서 옮긴다. 히스토리 재생이 "이 동작 중에
        # 집었다/놓았다" 를 그리는 값이다. 관절과 달리 **웹이 시킨 것만**
        # 믿을 수 있어서(_close 참고), 대부분의 동작에서는 None 이 된다.
        self._anchor_grip = None
        self._last_grip = None
        self._ref_grip = None
        #: 위 값이 DO 되읽기에서 온 것인가. 되읽은 값이면 출처와 무관하게
        #: 믿을 수 있다 (feed 의 grip_measured 주석 참고).
        self._last_grip_measured = False
        self._anchor_grip_measured = False
        self._ref_grip_measured = False
        self._note = None        # (source, label, t)
        self._seq = 0

    # ── 웹이 명령을 낼 때 남기는 표시 ────────────────────────────────
    def note(self, source, label, now=None):
        """지금 웹이 이런 명령을 냈다. 곧 움직이면 이걸로 이름 붙인다.

        now 는 feed() 와 같은 시계를 쓰라고 열어둔다 — 테스트가 가상 시계로
        돌 때 여기만 실제 시계를 보면 표시가 영영 안 맞는다.
        """
        self._note = (source, label, time.time() if now is None else now)

    def _claim(self, started_t, busy):
        """이번 동작의 출처를 추정한다."""
        if self._note:
            source, label, t = self._note
            if abs(started_t - t) <= CLAIM_S:
                return source, label
        if busy:
            return "node", "검사 시퀀스"
        return "external", "외부 조작 (펜던트 또는 SSH)"

    # ── 위치가 들어올 때마다 ─────────────────────────────────────────
    def feed(self, pos, now=None, busy=False, joints=None, grip=None,
             grip_measured=False):
        """위치 한 점. 동작이 끝났으면 그 이벤트를, 아니면 None 을 돌려준다.

        joints 는 그 순간의 J1~J6 [deg] (없으면 None). 위치와 **같은 순간의**
        값이어야 하므로 부르는 쪽에서 신선도를 걸러 넘긴다
        (ros_bridge._close_motion → pick_joints).

        grip 은 그 순간의 그리퍼 상태 "open"·"closed" (모르면 None).

        grip_measured 는 그 값이 **컨트롤러 DO 를 되읽은 것**인지다
        (app/gripper_do.py). 되읽은 값이면 누가 시켰든 맞으므로 출처와
        무관하게 남긴다. False 면 웹이 마지막으로 보낸 명령이라 노드나
        펜던트가 만졌을 때 낡아 있고, 그때는 웹이 낸 동작에만 남긴다.
        """
        if not pos or len(pos) < 3:
            return None
        now = time.time() if now is None else now
        # 관절이 잠깐 안 들어오면 None 으로 둔다. 직전 값을 물려주면 "그때
        # 이 자세였다" 는 거짓말이 된다 — 없으면 없다고 남기는 편이 낫다.
        joints = list(joints) if joints and len(joints) >= 6 else None
        self._last_joints = joints
        self._last_grip = grip if grip in ("open", "closed") else None
        self._last_grip_measured = bool(grip_measured)

        if self._last is None:
            self._last = list(pos)
            self._ref, self._ref_t = list(pos), now
            self._ref_joints = joints
            self._ref_grip = self._last_grip
            self._ref_grip_measured = self._last_grip_measured
            self._anchor = list(pos)
            self._anchor_joints = joints
            self._anchor_grip = self._last_grip
            self._anchor_grip_measured = self._last_grip_measured
            return None

        # **기준점에서** 얼마나 벗어났나. 연속 샘플 비교가 아니다 (위 MOVE_MM 주석).
        gap_mm = _dist(pos, self._ref)
        gap_deg = _rot(pos, self._ref)
        self._last = list(pos)

        # 시작할 때는 크게(잡음 제거), 움직이는 중에는 작게(쪼개짐 방지).
        need_mm = KEEP_MM if self._started_t else MOVE_MM
        if gap_mm >= need_mm or gap_deg >= MOVE_DEG:
            if self._started_t == 0.0:          # 이번 동작의 시작
                self._anchor = list(self._ref)
                # 시작 자세도 **기준점의 것**을 쓴다. 지금 값을 쓰면 이미
                # 움직이기 시작한 뒤라 시작 자세가 아니다.
                self._anchor_joints = self._ref_joints
                self._anchor_grip = self._ref_grip
                self._anchor_grip_measured = self._ref_grip_measured
                self._started_t = self._ref_t or now
                self._peak_mm_s = 0.0
                self._path_mm = 0.0
            self._path_mm += gap_mm
            dt = now - self._ref_t
            if dt > 0:
                self._peak_mm_s = max(self._peak_mm_s, gap_mm / dt)
            self._ref, self._ref_t = list(pos), now
            self._ref_joints = joints
            self._ref_grip = self._last_grip
            self._ref_grip_measured = self._last_grip_measured
            self._last_move_t = now
            return None
        # 움직이는 중이었는데 조용해졌다 — 끝난 것으로 본다.
        if self._started_t and (now - self._last_move_t) >= STILL_S:
            return self._close(now, busy)
        return None

    def tick(self, now=None, busy=False):
        """위치가 아예 안 들어와도 동작을 닫아준다.

        rt_topic 이 멎으면 feed() 가 안 불린다. 그러면 "움직이는 중" 으로
        영원히 남는다. 주기적으로 이걸 부른다.
        """
        now = time.time() if now is None else now
        if self._started_t and (now - self._last_move_t) >= STILL_S:
            return self._close(now, busy)
        return None

    def flush(self, now=None, busy=False):
        """진행 중인 동작을 지금 닫는다. 정지 판정을 기다리지 않는다.

        "여기서 확실히 끝났다" 를 부르는 쪽이 아는 경우가 있다 — 접촉 감지로
        하강이 멎은 순간 같은 것. 미래 시각을 넣어 tick() 을 속이면 기준점
        시계가 오염되므로 (실제로 그렇게 만들었다가 뒤 이벤트의 속도·시간이
        전부 깨졌다) 이 메서드를 쓴다.
        """
        now = time.time() if now is None else now
        return self._close(now, busy) if self._started_t else None

    def _close(self, now, busy):
        self._ref, self._ref_t = list(self._last), now
        self._ref_joints = self._last_joints
        self._ref_grip = self._last_grip
        self._ref_grip_measured = self._last_grip_measured
        dist_mm = _dist(self._last, self._anchor)
        rot_deg = _rot(self._last, self._anchor)
        started, self._started_t = self._started_t, 0.0
        path_mm, self._path_mm = self._path_mm, 0.0
        # 남길지 말지는 **지나온 거리**로 판단한다. 순변위로 보면 내려갔다
        # 올라온 왕복이 0mm 가 되어 통째로 사라진다.
        if path_mm < MIN_MM and rot_deg < MOVE_DEG:
            return None                     # 흔들림 — 남기지 않는다
        source, label = self._claim(started, busy)
        self._seq += 1
        ev = {
            "id": self._seq,
            "ts": started,
            "ended_ts": self._last_move_t,
            "duration_s": round(max(0.0, self._last_move_t - started), 2),
            "source": source,               # web · node · external
            "label": label,
            "from": [round(v, 2) for v in self._anchor],
            "to": [round(v, 2) for v in self._last],
            "path_mm": round(path_mm, 2),   # 실제로 지나온 거리
            "dist_mm": round(dist_mm, 2),   # 순변위 (시작 → 끝). 왕복이면 작다
            "rot_deg": round(rot_deg, 2),
            "peak_mm_s": round(self._peak_mm_s, 1),
            # 이 동작의 시작·끝 자세 (J1~J6 [deg]). 못 받고 있었으면 None 이다
            # — 히스토리 화면은 그때 TCP 로 역산한 근사라고 밝히고 그린다.
            "from_joints": _round6(self._anchor_joints),
            "to_joints": _round6(self._last_joints),
            # 이 동작의 시작·끝 그리퍼 상태.
            #
            # **DO 를 되읽은 값이면 누가 시켰든 맞으므로 그대로 남긴다** —
            # 노드가 dsr_task.grasp() 로 집은 것까지 잡힌다 (gripper_do.py).
            #
            # 되읽기가 안 되는 환경에서는 웹이 마지막으로 보낸 명령뿐이라,
            # 노드나 펜던트가 만졌으면 낡아 있다. 낡은 값을 그리면 화면이
            # "그때 열려 있었다" 고 단정하게 되므로 **웹이 낸 동작에만**
            # 남긴다. 모르는 것은 모른다고 남긴다 — 히스토리는 점선이다.
            "from_grip": (self._anchor_grip
                          if self._anchor_grip_measured or source == "web"
                          else None),
            "to_grip": (self._last_grip
                        if self._last_grip_measured or source == "web"
                        else None),
        }
        self._anchor = list(self._last)
        self._anchor_joints = self._last_joints
        self._anchor_grip = self._last_grip
        self._anchor_grip_measured = self._last_grip_measured
        self.events.append(ev)
        del self.events[:-self._keep]
        return ev

    def recent(self, limit=50):
        """최신 것부터."""
        limit = max(1, min(int(limit), self._keep))
        return list(reversed(self.events[-limit:]))

    def moving(self):
        return self._started_t != 0.0
