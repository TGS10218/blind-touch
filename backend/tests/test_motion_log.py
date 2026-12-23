#!/usr/bin/env python3
"""움직임 이벤트 — 누가 시켰든 잡히는지.

    cd backend && python3 -m pytest tests/test_motion_log.py -q

로봇도 ROS 도 없이 돈다. 위치 스트림만 넣으면 된다.
"""

from app.motion_log import MotionLog, STILL_S, pick_joints, pick_pose


def pose(x, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0):
    return [x, y, z, rx, ry, rz]


def drive(log, points, t0=1000.0, step=0.1, busy=False):
    """점들을 순서대로 넣고, 나온 이벤트를 모은다."""
    out, t = [], t0
    for p in points:
        ev = log.feed(p, now=t, busy=busy)
        if ev:
            out.append(ev)
        t += step
    # 마지막에 조용해진 것을 닫는다
    ev = log.tick(now=t + STILL_S + 0.1, busy=busy)
    if ev:
        out.append(ev)
    return out


def test_가만히_있으면_이벤트가_없다():
    log = MotionLog()
    assert drive(log, [pose(100.0)] * 20) == []


def test_흔들림은_남기지_않는다():
    """rt_topic 위치에는 미세한 떨림이 있다. 그걸 다 남기면 목록이 죽는다."""
    log = MotionLog()
    pts = [pose(100.0 + (i % 2) * 0.3) for i in range(30)]
    assert drive(log, pts) == []


def test_한_번_움직이면_한_건_남는다():
    log = MotionLog()
    pts = [pose(100.0 + i * 5.0) for i in range(11)]      # 100 -> 150mm
    evs = drive(log, pts)
    assert len(evs) == 1
    ev = evs[0]
    assert ev["dist_mm"] == 50.0
    assert ev["from"][0] == 100.0 and ev["to"][0] == 150.0
    assert ev["duration_s"] > 0
    assert ev["peak_mm_s"] > 0


def test_멈췄다_다시_움직이면_두_건():
    log = MotionLog()
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)])
    # 충분히 조용한 뒤 다시
    evs += drive(log, [pose(150.0 + i * 5.0) for i in range(11)], t0=2000.0)
    assert len(evs) == 2
    assert evs[1]["from"][0] == 150.0


def test_제자리에서_자세만_바꿔도_잡힌다():
    """펜던트 티칭에서 흔하다. 위치는 그대로고 각도만 도는 경우."""
    log = MotionLog()
    pts = [pose(100.0, rx=i * 3.0) for i in range(11)]
    evs = drive(log, pts)
    assert len(evs) == 1
    assert evs[0]["rot_deg"] >= 20.0
    assert evs[0]["dist_mm"] == 0.0


# ── 출처 추정 ─────────────────────────────────────────────────────────

def test_웹이_시킨_것은_웹으로_표시된다():
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)])
    assert evs[0]["source"] == "web"
    assert evs[0]["label"] == "조그 X+"


def test_검사_중_움직임은_노드로_본다():
    log = MotionLog()
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)], busy=True)
    assert evs[0]["source"] == "node"


def test_아무_표시도_없으면_외부다():
    """**이 테스트가 이 모듈의 존재 이유다.**

    펜던트로 움직이거나 남의 SSH 에서 움직이면 웹은 명령을 낸 적이 없다.
    그래도 컨트롤러가 위치를 내보내므로 여기 잡힌다.
    """
    log = MotionLog()
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)])
    assert evs[0]["source"] == "external"
    assert "펜던트" in evs[0]["label"]


def test_오래된_표시는_가져가지_않는다():
    """웹이 한참 전에 낸 명령이 뒤늦은 외부 조작을 자기 것으로 삼으면 안 된다."""
    log = MotionLog()
    log.note("web", "홈 이동", now=0.0)          # 아주 오래전
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)])
    assert evs[0]["source"] == "external"


# ── 자세 (관절값) ─────────────────────────────────────────────────────
#
# TCP 만 남기면 히스토리에서 팔 모양을 되돌릴 수 없다. 같은 TCP 자리를
# 팔꿈치가 선 자세로도 접힌 자세로도 잡기 때문이다.

def joints(j2, j3=0.0, j5=0.0):
    return [0.0, j2, j3, 0.0, j5, 0.0]


def test_시작_자세와_끝_자세가_남는다():
    log = MotionLog()
    t = 1000.0
    for i in range(11):
        log.feed(pose(100.0 + i * 5.0), now=t, joints=joints(10.0 + i))
        t += 0.1
    ev = log.tick(now=t + STILL_S + 0.1)
    assert ev is not None
    assert ev["from_joints"][1] == 10.0, "시작 자세가 시작 것이 아니다"
    assert ev["to_joints"][1] == 20.0


def test_관절을_못_받으면_비워둔다():
    """관절은 위치와 다른 채널(joint_states)이라 한쪽만 죽는 경우가 있다.
    그때 움직임 기록 자체가 멈추면 안 된다 — 자세만 없는 것으로 남는다."""
    log = MotionLog()
    evs = drive(log, [pose(100.0 + i * 5.0) for i in range(11)])
    assert len(evs) == 1
    assert evs[0]["from_joints"] is None and evs[0]["to_joints"] is None


def test_관절이_끊기면_직전_값을_물려주지_않는다():
    """직전 값을 그대로 쓰면 "그때 이 자세였다" 는 거짓말이 된다."""
    log = MotionLog()
    t = 1000.0
    for i in range(11):
        # 중간부터 관절이 안 들어온다
        log.feed(pose(100.0 + i * 5.0), now=t,
                 joints=joints(10.0) if i < 5 else None)
        t += 0.1
    ev = log.tick(now=t + STILL_S + 0.1)
    assert ev["to_joints"] is None
    assert ev["from_joints"] is not None      # 시작은 받고 있었다


def test_pick_joints_는_신선한_것만_쓴다():
    import time as t

    now = t.time()
    fresh = {"joints": [1.0] * 6, "t_joints": now}
    assert pick_joints(fresh, now) == [1.0] * 6
    stale = {"joints": [1.0] * 6, "t_joints": now - 30.0}
    assert pick_joints(stale, now) is None
    assert pick_joints({}, now) is None
    assert pick_joints({"joints": [1.0, 2.0], "t_joints": now}, now) is None


# ── 살림살이 ──────────────────────────────────────────────────────────

def test_위치가_멎어도_동작이_닫힌다():
    """rt_topic 이 끊기면 feed 가 안 불린다. 그러면 영원히 '움직이는 중'이 된다."""
    log = MotionLog()
    t = 1000.0
    for i in range(6):
        log.feed(pose(100.0 + i * 5.0), now=t)
        t += 0.1
    assert log.moving()
    assert log.tick(now=t + STILL_S + 0.1) is not None
    assert not log.moving()


def test_보관_개수를_넘지_않는다():
    log = MotionLog(keep=5)
    for k in range(8):
        drive(log, [pose(k * 1000.0 + i * 5.0) for i in range(11)], t0=1000.0 + k * 100)
    assert len(log.events) == 5
    assert len(log.recent(50)) == 5
    assert log.recent(50)[0]["id"] > log.recent(50)[-1]["id"]   # 최신이 먼저


def test_이상한_입력에_안_죽는다():
    log = MotionLog()
    for bad in (None, [], [1.0], [1.0, 2.0]):
        assert log.feed(bad) is None


def test_느린_이동을_놓치지_않는다():
    """**이 테스트가 첫 판을 잡아냈다.**

    실기에서 로봇은 20mm/s 로 가고 rt_topic 은 100Hz 다. 샘플 하나에
    0.2mm 다. 처음에는 연속한 두 샘플을 비교했는데, 그러면 어떤 임계값을
    잡아도 이런 이동은 통째로 안 잡힌다 — 합성 모드에서 하강 104mm 를
    한 건도 못 남기고, 사이클 사이 순간이동만 잡혔다.

    지금은 "쉬고 있던 기준점" 에서 누적으로 잰다. 0.2mm 씩 쌓여 1.5mm 를
    넘으면 그때 움직인 것으로 본다.
    """
    log = MotionLog()
    # 0.2mm 씩 500번 = 100mm. 샘플 간격은 0.01초 (100Hz).
    pts = [pose(100.0 + i * 0.2) for i in range(500)]
    evs = drive(log, pts, step=0.01)
    assert len(evs) == 1, "느린 이동을 못 잡았다"
    assert evs[0]["dist_mm"] > 95.0
    assert evs[0]["peak_mm_s"] > 5.0, "속도가 계산되지 않았다"
    assert evs[0]["duration_s"] > 4.0


def test_아주_느린_이동도_한_건으로_묶인다():
    """1mm/s 로 가면 샘플 간 0.01mm 다. 조각조각 쪼개지면 안 된다."""
    log = MotionLog()
    pts = [pose(100.0 + i * 0.01) for i in range(1000)]   # 10mm
    evs = drive(log, pts, step=0.01)
    assert len(evs) == 1
    assert evs[0]["dist_mm"] > 9.0


def test_멈춘_동안_기준점이_따라온다():
    """움직이다 멈춘 뒤 그 자리에서 흔들려도 새 이벤트가 나면 안 된다."""
    log = MotionLog()
    evs = drive(log, [pose(100.0 + i * 0.5) for i in range(40)], step=0.05)
    assert len(evs) == 1
    # 끝난 자리에서 미세하게 흔들린다
    evs += drive(log, [pose(120.0 + (i % 3) * 0.2) for i in range(50)],
                 t0=5000.0, step=0.05)
    assert len(evs) == 1, "흔들림에 이벤트가 났다"


def test_flush_는_시계를_망가뜨리지_않는다():
    """미래 시각으로 tick() 을 속여 닫았더니 뒤 이벤트의 속도·시간이 전부
    0 이 됐다. flush() 는 실제 시각으로 닫는다."""
    log = MotionLog()
    t = 1000.0
    for i in range(20):
        log.feed(pose(100.0 + i * 2.0), now=t); t += 0.05
    first = log.flush(now=t)
    assert first and first["duration_s"] > 0

    t += 5.0
    for i in range(20):
        log.feed(pose(140.0 + i * 2.0), now=t); t += 0.05
    second = log.flush(now=t)
    assert second, "두 번째 동작이 아예 안 잡혔다"
    assert second["duration_s"] > 0, "시계가 오염됐다"
    assert second["peak_mm_s"] > 0, "속도가 계산되지 않았다"


def test_왕복은_순변위가_아니라_지나온_거리로_잰다():
    """내려갔다 올라오면 순변위는 0 이다. 그걸로 판단하면 이벤트가 통째로
    사라진다 — 합성 모드에서 실제로 그렇게 됐다."""
    log = MotionLog()
    down = [pose(100.0 - i * 2.0) for i in range(26)]     # 100 -> 50
    up = [pose(50.0 + i * 2.0) for i in range(26)]        # 50 -> 100
    evs = drive(log, down + up, step=0.05)
    assert len(evs) == 1
    ev = evs[0]
    assert ev["dist_mm"] < 3.0, "순변위는 0 에 가까워야 한다"
    assert ev["path_mm"] > 90.0, f"지나온 거리를 못 쟀다: {ev['path_mm']}"


# ── 위치를 어디서 받아오나 ─────────────────────────────────────────────
#
# **이게 실기에서 실제로 물린 자리다.** rt_topic 한 곳만 보고 있었는데,
# 브링업의 use_rt_topic_pub 이 꺼져 있으면 그 채널이 아예 안 온다. 그래서
# 마스터 PC 로 로봇을 움직여도 움직임이 한 건도 안 잡혔다. 이 레포가 posx
# 폴링을 따로 두고 있는 것 자체가 "rt_topic 은 없을 수 있다" 는 뜻이었다.

NOW = 1000.0


def test_rt_topic_이_있으면_그걸_쓴다():
    tel = {"pos": [1, 2, 3, 0, 0, 0], "t_pos": NOW - 0.1,
           "posx": [9, 9, 9, 0, 0, 0], "t_posx": NOW - 0.1}
    assert pick_pose(tel, NOW) == ([1, 2, 3, 0, 0, 0], "pos")


def test_rt_topic_이_없으면_posx_로_떨어진다():
    """use_rt_topic_pub 이 꺼진 현장이 이 경우다."""
    tel = {"posx": [9, 9, 9, 0, 0, 0], "t_posx": NOW - 0.4}
    pose, src = pick_pose(tel, NOW)
    assert pose == [9, 9, 9, 0, 0, 0] and src == "posx"


def test_rt_topic_이_낡으면_posx_로_떨어진다():
    """켜져 있다가 멎는 경우. 낡은 값을 계속 쓰면 움직임이 멈춘 것처럼 보인다."""
    tel = {"pos": [1, 2, 3, 0, 0, 0], "t_pos": NOW - 30.0,
           "posx": [9, 9, 9, 0, 0, 0], "t_posx": NOW - 0.4}
    assert pick_pose(tel, NOW)[1] == "posx"


def test_둘_다_낡으면_아무것도_안_준다():
    tel = {"pos": [1, 2, 3], "t_pos": NOW - 30.0,
           "posx": [9, 9, 9], "t_posx": NOW - 30.0}
    assert pick_pose(tel, NOW) == (None, None)


def test_비어_있어도_안_죽는다():
    assert pick_pose({}, NOW) == (None, None)
    assert pick_pose({"pos": [], "t_pos": NOW}, NOW) == (None, None)
    assert pick_pose({"posx": [1, 2], "t_posx": NOW}, NOW) == (None, None)


def test_posx_만_있어도_움직임이_잡힌다():
    """폴링은 0.5초마다다. 그 성긴 표본으로도 동작이 잡혀야 한다."""
    log = MotionLog()
    t = NOW
    for i in range(20):                       # 0.5초 간격으로 10mm 씩 = 200mm
        tel = {"posx": [100.0 + i * 10.0, 0, 0, 0, 0, 0], "t_posx": t}
        pose, _ = pick_pose(tel, t)
        log.feed(pose, now=t)
        t += 0.5
    ev = log.tick(now=t + STILL_S + 0.1)
    assert ev is not None, "폴링 표본으로는 못 잡았다"
    assert ev["path_mm"] > 180.0


# ── 그리퍼 개폐 기록 ────────────────────────────────────────────────
#
# 히스토리의 자세 개략도가 "이 동작 중에 집었다/놓았다" 를 그리는 값이다
# (frontend/public/history.js). 값 자체는 웹이 마지막으로 **보낸 명령**이라,
# 노드나 펜던트가 만졌으면 낡아 있다 — 그래서 웹이 낸 동작에만 남긴다.


def drive_grip(log, points, grips, t0=1000.0, step=0.1, busy=False):
    """위치와 그리퍼를 짝지어 넣는다. 나온 이벤트를 모은다."""
    out, t = [], t0
    for p, g in zip(points, grips):
        ev = log.feed(p, now=t, busy=busy, grip=g)
        if ev:
            out.append(ev)
        t += step
    ev = log.tick(now=t + STILL_S + 0.1, busy=busy)
    if ev:
        out.append(ev)
    return out


def test_웹이_낸_동작이면_시작_끝_그리퍼가_남는다():
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["open", "open", "closed", "closed"])
    assert len(evs) == 1
    assert evs[0]["source"] == "web"
    assert evs[0]["from_grip"] == "open"
    assert evs[0]["to_grip"] == "closed"


def test_노드가_낸_동작이면_그리퍼를_남기지_않는다():
    """gripper_state 는 웹이 보낸 명령이다. 노드가 dsr_task.grasp() 로 집으면
    그 값이 그대로 낡는다 — 낡은 값을 남기면 화면이 단정하게 된다."""
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["open"] * 4, busy=True)
    assert len(evs) == 1
    assert evs[0]["source"] == "node"
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_외부_조작이면_그리퍼를_남기지_않는다():
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["closed"] * 4)
    assert evs[0]["source"] == "external"
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_그리퍼를_안_넘겨도_그대로_돈다():
    """합성 모드와 그리퍼 서비스가 없는 현장이 이 경우다."""
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    evs = drive(log, [pose(x) for x in (0.0, 10.0, 20.0, 30.0)])
    assert len(evs) == 1
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_이상한_값은_모름으로_떨어진다():
    """None 도 아니고 open/closed 도 아닌 것이 오면 모름이다 —
    그림이 아는 척하지 않게."""
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["열림", "열림", "열림", "열림"])
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_시작_그리퍼는_기준점의_값이다():
    """시작 자세를 '지금 값' 으로 잡으면 이미 움직인 뒤가 되는 것과 같은
    이유다 (feed 의 _anchor_joints 주석). 첫 표본의 상태가 남아야 한다."""
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    pts = [pose(x) for x in (0.0, 0.1, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["open", "open", "closed", "closed", "closed"])
    assert evs[0]["from_grip"] == "open", "움직이기 시작한 뒤의 값을 썼다"


# ── 되읽은 그리퍼는 출처와 무관하게 남는다 ──────────────────────────
#
# 노드가 dsr_task.grasp() 로 집는 것을 웹은 못 본다 — 그게 실습3 에서
# 화면이 얼어 있던 원인이다. 컨트롤러 DO 를 되읽으면(app/gripper_do.py)
# 누가 시켰든 맞으므로, 그때는 web 제한을 걸지 않는다.


def drive_grip_measured(log, points, grips, t0=1000.0, step=0.1, busy=False):
    """되읽은 값으로 넣는다 (grip_measured=True)."""
    out, t = [], t0
    for p, g in zip(points, grips):
        ev = log.feed(p, now=t, busy=busy, grip=g, grip_measured=True)
        if ev:
            out.append(ev)
        t += step
    ev = log.tick(now=t + STILL_S + 0.1, busy=busy)
    if ev:
        out.append(ev)
    return out


def test_되읽은_값이면_노드가_낸_동작에도_남는다():
    """실습3 이 정확히 이 경우다 — 노드가 집는데 웹은 명령을 안 냈다."""
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip_measured(log, pts, ["open", "open", "closed", "closed"],
                              busy=True)
    assert len(evs) == 1
    assert evs[0]["source"] == "node"
    assert evs[0]["from_grip"] == "open"      # 예전에는 None 이었다
    assert evs[0]["to_grip"] == "closed"


def test_되읽은_값이면_외부_조작에도_남는다():
    """펜던트로 그리퍼를 만져도 DO 는 바뀐다."""
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip_measured(log, pts, ["closed", "closed", "open", "open"])
    assert evs[0]["source"] == "external"
    assert evs[0]["from_grip"] == "closed" and evs[0]["to_grip"] == "open"


def test_되읽기가_안_되면_예전_규칙_그대로다():
    """되읽기 없는 환경(구버전 dsr_msgs2)에서는 명령 기준뿐이라 못 믿는다."""
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip(log, pts, ["open"] * 4, busy=True)   # grip_measured=False
    assert evs[0]["source"] == "node"
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_되읽기_중_극성_미확정이면_None_이_남는다():
    """DO 는 읽히는데 어느 쪽이 닫힘인지 모르는 상태. 단정하지 않는다."""
    log = MotionLog()
    pts = [pose(x) for x in (0.0, 10.0, 20.0, 30.0)]
    evs = drive_grip_measured(log, pts, [None] * 4, busy=True)
    assert evs[0]["from_grip"] is None and evs[0]["to_grip"] is None


def test_되읽기_플래그를_안_넘겨도_돈다():
    """기존 호출부(합성 소스 등)가 그대로 동작해야 한다."""
    log = MotionLog()
    log.note("web", "조그 X+", now=1000.0)
    evs = drive(log, [pose(x) for x in (0.0, 10.0, 20.0, 30.0)])
    assert len(evs) == 1
