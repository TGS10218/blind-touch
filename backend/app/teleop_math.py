#!/usr/bin/env python3
"""마우스 텔레옵의 순수 계산부 — ROS 없이 테스트할 수 있어야 한다.

동작 원리 (latest-wins chase):
  프론트는 "세션 시작점 기준 목표 오프셋"을 계속 갱신하고, 체이스 루프는
  동기 소스텝 하나가 끝날 때마다 **그 시점의 최신 목표**를 향해 다음
  스텝을 간다. 중간 목표는 버려진다 — 마우스 이벤트가 큐로 쌓이지 않는다.
  (08/21 실기: 컨트롤러는 async 명령을 큐에 쌓아 연타가 나중에 끼어
  나왔다. 그 사고를 구조적으로 막는 방식이다.)
"""

import math

#: 세션 시작점 기준 최대 이동 범위 [mm]. 서버가 자른다 — 화면 값을 믿지 않는다.
RANGE_MM = 80.0
#: Z 는 **일부러 훨씬 좁다.** XY 는 헛돌아도 허공이지만 Z 아래는 작업대·지그·
#: 주사기다. 80mm 를 내리꽂으면 지그가 부서진다.
RANGE_Z_MM = 20.0
#: 소스텝 하나의 최대 길이 [mm]. 크면 빨라지지만 한 번에 그만큼 간다.
STEP_MM = 8.0
#: 이 거리 안이면 도착으로 본다 [mm]. 너무 작으면 목표 주변에서 떨린다.
DEADBAND_MM = 0.6
#: 목표 갱신이 이만큼 끊기면 자동 정지 [s]. 데드맨 — 마우스를 떼거나
#: 네트워크가 끊기면 로봇도 서야 한다.
WATCHDOG_S = 0.6


def clamp_target(dx_mm, dy_mm, dz_mm=0.0,
                 range_mm=RANGE_MM, range_z_mm=RANGE_Z_MM):
    """목표 오프셋을 작업 범위 상자 안으로 자른다.

    Z 만 범위가 다르다 — 위 RANGE_Z_MM 주석 참고.
    """
    def clip(v, r):
        return max(-r, min(r, float(v)))
    return clip(dx_mm, range_mm), clip(dy_mm, range_mm), clip(dz_mm, range_z_mm)


#: M0609 관절 가동 범위 [±deg] (두산 데이터시트: J1~J6). 실제로는 DART 의
#: 소프트 리밋이 더 좁게 설정돼 있을 수 있다 — 펜던트 설정과 다르면
#: .env 의 JOINT_LIMITS_DEG 로 맞춘다. 한계를 실제로 넘기면 컨트롤러가
#: 보호 정지를 걸어버리므로(복구에 펜던트 필요), 웹이 먼저 서야 한다.
JOINT_LIMITS_DEG = (360.0, 95.0, 135.0, 360.0, 135.0, 360.0)
#: 한계까지 이 여유 안으로 들어오면 텔레옵을 세운다 [deg].
JOINT_MARGIN_DEG = 10.0


def joint_limit_alert(joints_deg, limits=JOINT_LIMITS_DEG,
                      margin=JOINT_MARGIN_DEG):
    """한계 여유(margin) 안에 든 첫 관절의 경고 문자열. 없으면 None.

    joints_deg 는 J1~J6 [deg]. 비어 있으면 판단 불가 — None 을 돌려주므로
    수신 여부(신선도)는 호출 쪽에서 따로 확인해야 한다.
    """
    if not joints_deg:
        return None
    for i, (v, lim) in enumerate(zip(joints_deg, limits)):
        if lim - abs(v) <= margin:
            return f"J{i + 1} {v:+.1f}° (한계 ±{lim:.0f}°)"
    return None


#: 하강 스텝은 더 짧게 자른다. 같은 길이여도 아래로 갈 때만 위험하다 —
#: 한 스텝이 끝나야 힘을 다시 보므로, 스텝이 길수록 접촉을 늦게 안다.
#:
#: **부호 주의.** 텔레옵은 DR_BASE 기준이라 -Z 가 아래다. 조그 버튼은
#: DR_TOOL 기준이라 +Z 가 아래("Z+ 내리기") — 둘이 반대다.
STEP_DOWN_MM = 3.0


def chase_step(cmd, target, step_mm=STEP_MM, deadband_mm=DEADBAND_MM,
               step_down_mm=STEP_DOWN_MM):
    """누적 명령 위치(cmd)에서 목표를 향한 다음 소스텝 (dx, dy, dz).

    도착(데드밴드 이내)이면 None. 스텝 길이는 step_mm 을 넘지 않고,
    **내려가는 스텝은 step_down_mm 을 넘지 않는다.**

    cmd/target 은 2요소(XY)여도 받는다 — Z 는 0 으로 본다.
    """
    def get(v, i):
        return float(v[i]) if len(v) > i else 0.0

    dx = get(target, 0) - get(cmd, 0)
    dy = get(target, 1) - get(cmd, 1)
    dz = get(target, 2) - get(cmd, 2)
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    if dist <= deadband_mm:
        return None

    limit = step_mm
    if dz < 0:                      # 베이스 기준 -Z = 아래로
        limit = min(limit, step_down_mm * dist / -dz)
    scale = min(1.0, limit / dist)
    return dx * scale, dy * scale, dz * scale
