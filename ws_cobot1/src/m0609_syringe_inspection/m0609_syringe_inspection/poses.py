#!/usr/bin/env python3
"""4대 작업 스테이션 티칭 좌표 및 A* & 가시선(LOS) 최단 경로 연산 모듈.

- 32mm x 32mm 정사각형 실린지 장애물 모델 (AABB Keep-Out Box)
- Slab Method 기반 선분-정사각형 교차 판정
- A* 탐색 + 가시선(Line-of-Sight) 스무딩을 통한 진짜 최단 회피 궤적 산출
"""

import heapq
import math
from typing import List, Optional, Tuple

# ── 1. 기본 티칭 기준점 및 박스 좌표 (x, y, z, rx, ry, rz) ─────────────────
DEFAULT_INSPECT_ORIGIN = [476.0, -118.0, 315.5, 0.0, 180.0, 0.0]
DEFAULT_INSPECT_DX = 70.5
DEFAULT_INSPECT_DY = 35.0
DEFAULT_INSPECT_ROWS = 4
DEFAULT_INSPECT_COLS = 2

DEFAULT_GOOD_ORIGIN = [357.0, -118.0, 315.5, 0.0, 180.0, 0.0]
DEFAULT_GOOD_DX = 70.5
DEFAULT_GOOD_DY = 35.0
DEFAULT_GOOD_ROWS = 8
DEFAULT_GOOD_COLS = 1

# ② 재활용 박스 (Recycle Box: Code 1, 2)
DEFAULT_RECYCLE_BOX = [436.5, 226.5, 300.5, 0.0, 180.0, 0.0]
DEFAULT_RECYCLE_VIA = [436.5, 226.5, 315.5, 0.0, 180.0, 0.0]

# ③ 폐기 박스 (Discard Box: Code 3, 4)
DEFAULT_DISCARD_BOX = [436.5, -205.0, 300.5, 0.0, 180.0, 0.0]
DEFAULT_DISCARD_VIA = [436.5, -205.0, 315.5, 0.0, 180.0, 0.0]

# ⑤ 시작 대기 관절 위치 (posj [deg])
DEFAULT_STANDBY_POSJ = [4.62828949e-02, 2.75082922e+00, 6.68925781e+01, -6.17855638e-02, 1.10178551e+02, 4.14482951e-02]

# 모션 오프셋 파라미터 (mm)
APPROACH_HEIGHT_OFFSET = 50.0  #: 슬롯 상공 대기 높이 오프셋
GRIP_DEPTH_OFFSET = -35.0      #: 시린지 바디 파지 하강 오프셋
PRESS_START_OFFSET = -10.0     #: 가압 시작 플런저 접촉 전 접근 오프셋

# 실린지 정사각형 장애물 사양
SYRINGE_SIZE = 32.0         # mm (정사각형 한 변)
SYRINGE_HALF = 16.0         # mm (중심에서 반폭)
PAYLOAD_HALF = SYRINGE_HALF  # mm (그리퍼가 운반 중인 실린지의 반폭)
SAFETY_MARGIN = 14.0        # mm (그리퍼 및 실린지 안전 마진)

#: 운반물을 점으로 볼 때의 keep-out 반폭 (30.0mm). 참고용 — 실제 이송 계획에는
#: 쓰지 않는다. 운반 중에는 그리퍼가 32mm 실린지를 물고 지나가므로 이 값으로는
#: 이웃 실린지와 실제로 접촉한다.
KEEP_OUT_HALF = SYRINGE_HALF + SAFETY_MARGIN

#: 운반 중 keep-out 반폭 (46.0mm). 민코프스키 합 — 장애물 반폭 + 운반물 반폭 + 마진.
CARRY_KEEP_OUT_HALF = SYRINGE_HALF + PAYLOAD_HALF + SAFETY_MARGIN

#: keep-out 경계에 정확히 얹힌 점을 피하기 위한 여유 (mm).
#: 이게 없으면 탈출점이 박스 경계에 놓여 이후 모든 간선이 '교차'로 판정되고
#: A* 가 통째로 실패한다.
KEEP_OUT_EPS = 0.5

GRID_RES = 5.0              # mm (A* 탐색 격자 해상도)

#: 슬롯 탈출 시 한 방향으로 탐색할 최대 거리 (mm)
ESCAPE_MAX = 300.0

#: moveb 블렌드 반경 상한 (mm)
BLEND_RADIUS_MAX = 10.0

#: 전 마진 경로가 없을 때만 쓰는 축소 마진 (mm).
#:
#: 검사 두 열 간격이 70.5mm 라 전 마진(반폭 46) 으로는 열 사이 통로가 -21.5mm,
#: 즉 존재하지 않는다. 3행 이상이 되면 **가운데 행 + 바깥 열** 슬롯은 y 로도
#: (이웃이 35mm) x 바깥으로도 (도달 한계) 못 나가서 경로가 아예 없어진다.
#:
#: 실제 하드웨어는 두 열 사이 중앙을 지나갈 수 있다 — 중앙이면 각 열에서
#: 35.25mm, 실린지 두 개 반폭 32mm 를 빼면 3.25mm 가 남는다. 슬롯 탈출이
#: 이미 3.00mm 로 지나는 것과 같은 수준이다.
#:
#: 전역으로 마진을 줄이면 손해가 크다 (24케이스 기준 최소 틈 3.00 -> 1.01mm,
#: 여유 14mm 미만 주행 566 -> 2311mm). 그래서 **전 마진으로 못 찾을 때만**
#: 이 값으로 다시 계산한다. 호출자가 반드시 로그를 남겨야 한다.
FALLBACK_MARGIN = 1.0

#: 축소 마진 keep-out 반폭 (mm)
FALLBACK_KEEP_OUT_HALF = SYRINGE_HALF + PAYLOAD_HALF + FALLBACK_MARGIN

#: A* 탐색 영역 (min_x, max_x, min_y, max_y) — **로봇이 실제로 갈 수 있는 범위**여야 한다.
#:
#: 플래너는 로봇의 도달 가능 영역을 모른다. 여기를 넓게 두면 갈 수 없는 좌표를
#: 경유점으로 내고, 컨트롤러가 moveb 를 통째로 거부한다. 거부되면 이어지는
#: movel 이 목표까지 직선으로 가면서 장애물을 관통한다.
#:
#:     [ERR] Pose(595.00mm, -130.00mm, 315.50mm, 0, 180, 0) is NOT REACHABLE
#:
#: 2026-08-26 실기에서 x=595 가 도달 불가로 확인됐다. 검사 2열(x=546.5) 우측
#: 자유 복도는 x >= 592.5 부터라, 그 복도는 쓸 수 없다. max_x 를 592.5 아래로
#: 두면 A* 가 아래로 돌아 좌측 복도로 우회한다 (448케이스 전부 성공, 여유 동일).
#:
#: 이 기본값에서 경유점이 실제로 쓰는 범위는 x [345.0, 558.5] · y [-205.0, 226.5]
#: 로, 티칭된 스테이션에서 12mm 이상 벗어나지 않는다.
#: 격자 원점이 min_x / min_y 이므로, 이 값이 **격자가 어디에 찍히는지**를 정한다.
#: 좁은 통로에서는 이 정렬이 여유를 좌우한다.
#:   min_x = 321.25 -> 검사 두 열 중앙 (476 + 546.5) / 2 = 511.25 가 격자 위
#:   min_y = -218.0 -> 검사 행 -118 / -83 / -48 이 격자 위
#: 3행 구성에서 (2,2) 슬롯이 열 사이를 지날 때, 이 정렬이 없으면 여유가
#: 3.00 -> 1.18mm 로 떨어진다. 재티칭하면 여기도 다시 맞출 것.
DEFAULT_PATH_BOUNDS = (321.25, 580.0, -218.0, 245.0)

def calc_slot_pose(
    origin_pose: List[float],
    slot_idx: int,
    cols: int = 2,
    dx: float = 70.5,
    dy: float = 35.0,
    dz: float = 0.0,
) -> List[float]:
    """팔레트 그리드 수식 기반 슬롯 6자유도 자세 계산."""
    row = slot_idx // cols
    col = slot_idx % cols

    pose = list(origin_pose)
    pose[0] += col * dx
    pose[1] += row * dy
    pose[2] += dz
    return [round(v, 4) for v in pose]


def offset_pose(
    base_pose: List[float],
    dx: float = 0.0,
    dy: float = 0.0,
    dz: float = 0.0,
    drx: float = 0.0,
    dry: float = 0.0,
    drz: float = 0.0,
) -> List[float]:
    """베이스 자세에 6차원 오프셋을 더한 좌표 반환."""
    return [
        round(base_pose[0] + dx, 4),
        round(base_pose[1] + dy, 4),
        round(base_pose[2] + dz, 4),
        round(base_pose[3] + drx, 4),
        round(base_pose[4] + dry, 4),
        round(base_pose[5] + drz, 4),
    ]


# ── 2. 선분-정사각형(AABB) 교차 검사 및 A* & 가시선(LOS) 플래너 ──────────────

def segment_intersects_aabb(
    x1: float, y1: float, x2: float, y2: float,
    ox: float, oy: float, half: float = KEEP_OUT_HALF
) -> bool:
    """Slab Method: 선분 (x1,y1)-(x2,y2)와 정사각형 AABB [ox-half, ox+half]x[oy-half, oy+half]의 교차 검사."""
    b_min_x, b_max_x = ox - half, ox + half
    b_min_y, b_max_y = oy - half, oy + half
    dx = x2 - x1
    dy = y2 - y1
    t_min, t_max = 0.0, 1.0

    if abs(dx) < 1e-6:
        if x1 < b_min_x or x1 > b_max_x:
            return False
    else:
        t1 = (b_min_x - x1) / dx
        t2 = (b_max_x - x1) / dx
        t_near = min(t1, t2)
        t_far = max(t1, t2)
        t_min = max(t_min, t_near)
        t_max = min(t_max, t_far)
        if t_min > t_max:
            return False

    if abs(dy) < 1e-6:
        if y1 < b_min_y or y1 > b_max_y:
            return False
    else:
        t1 = (b_min_y - y1) / dy
        t2 = (b_max_y - y1) / dy
        t_near = min(t1, t2)
        t_far = max(t1, t2)
        t_min = max(t_min, t_near)
        t_max = min(t_max, t_far)
        if t_min > t_max:
            return False

    return True


class NoPathFound(RuntimeError):
    """A* 가 경로를 찾지 못함.

    직선 폴백은 장애물을 관통하므로, 호출자가 잡아서 공정을 멈춰야 한다.
    """


def escape_direction(slot_idx: int, rows: int, cols: int) -> Tuple[int, int]:
    """슬롯이 트레이 바깥으로 빠져나갈 방향 (x부호, y부호).

    행 간격(dy)이 실린지 두 개 폭보다 좁아 y 로는 빠져나갈 수 없으므로,
    탈출은 항상 넉넉한 x 축 바깥쪽으로 한다. y 는 바깥 행일 때만 거들어서
    이웃 행과의 여유가 즉시 벌어지게 한다.

    cols == 1 인 트레이(양품 버퍼)는 양쪽이 모두 바깥이므로 +x 를 준다.
    """
    row = slot_idx // cols
    col = slot_idx % cols

    if cols <= 1:
        x_dir = 1
    else:
        x_dir = -1 if col * 2 < cols - 1 else 1

    if rows <= 1:
        y_dir = 0
    elif row == 0:
        y_dir = -1
    elif row == rows - 1:
        y_dir = 1
    else:
        y_dir = 0

    return x_dir, y_dir


def _is_free(px: float, py: float, obstacles, half: float) -> bool:
    """점이 모든 keep-out 박스 밖(경계 여유 포함)에 있는가."""
    lim = half + KEEP_OUT_EPS
    for ox, oy in obstacles:
        if abs(px - ox) < lim and abs(py - oy) < lim:
            return False
    return True


def _edge_free(p1, p2, obstacles, half: float) -> bool:
    """두 점을 잇는 선분이 어떤 keep-out 박스도 지나지 않는가."""
    for ox, oy in obstacles:
        if segment_intersects_aabb(p1[0], p1[1], p2[0], p2[1], ox, oy, half):
            return False
    return True


def _clearance(px: float, py: float, obstacles) -> float:
    """점에서 가장 가까운 실린지까지의 실제 틈 (mm). 음수면 접촉."""
    best = float("inf")
    for ox, oy in obstacles:
        best = min(best, max(abs(px - ox), abs(py - oy)) - (SYRINGE_HALF + PAYLOAD_HALF))
    return best


def _escape_candidates(point, obstacles, half, bounds, hint):
    """슬롯에서 자유 복도로 빠져나오는 후보점 목록.

    여유(SAFETY_MARGIN) 아래로 붙어서 주행하는 거리가 짧은 순으로 돌려준다.
    이미 자유 공간에 있는 점(박스 경유지 등)은 자기 자신만 돌려준다.
    """
    px, py = point[0], point[1]
    min_x, max_x, min_y, max_y = bounds

    if _is_free(px, py, obstacles, half):
        return [(0.0, (px, py), (0, 0))]

    hx, hy = hint if hint else (0, 0)
    dirs = []
    for sx in ((hx, -hx) if hx else (-1, 1)):
        for sy in ((hy, 0) if hy else (0,)):
            if (sx, sy) not in dirs:
                dirs.append((sx, sy))
    for sx in (-1, 1):
        for sy in (-1, 0, 1):
            if (sx, sy) not in dirs:
                dirs.append((sx, sy))

    out = []
    for sx, sy in dirs:
        norm = math.hypot(sx, sy)
        if norm == 0.0:
            continue
        ux, uy = sx / norm, sy / norm
        step = 1.0
        dist = step
        while dist <= ESCAPE_MAX:
            ex, ey = px + ux * dist, py + uy * dist
            if ex < min_x or ex > max_x or ey < min_y or ey > max_y:
                break
            if _is_free(ex, ey, obstacles, half):
                # 탈출 구간 중 안전 마진에 못 미치는 주행거리
                risky = 0.0
                samples = max(2, int(dist * 4))
                for i in range(samples + 1):
                    t = dist * i / samples
                    if _clearance(px + ux * t, py + uy * t, obstacles) < SAFETY_MARGIN:
                        risky += dist / samples
                out.append((round(risky, 3), (ex, ey), (sx, sy)))
                break
            dist += step

    out.sort(key=lambda c: (c[0], math.hypot(c[1][0] - px, c[1][1] - py)))
    return out[:3]


def _astar_grid(start, goal, obstacles, half, bounds):
    """자유 공간 두 점 사이의 A* + LOS 스무딩. 실패하면 None."""
    min_x, max_x, min_y, max_y = bounds

    def to_grid(x, y):
        return int(round((x - min_x) / GRID_RES)), int(round((y - min_y) / GRID_RES))

    def to_world(g_col, g_row):
        return round(min_x + g_col * GRID_RES, 3), round(min_y + g_row * GRID_RES, 3)

    def snap(p):
        """격자 위의, 자유롭고 p 에서 직선으로 닿는 가장 가까운 노드."""
        base = to_grid(p[0], p[1])
        for ring in range(0, 13):
            for d_col in range(-ring, ring + 1):
                for d_row in range(-ring, ring + 1):
                    if max(abs(d_col), abs(d_row)) != ring:
                        continue
                    node = (base[0] + d_col, base[1] + d_row)
                    w = to_world(*node)
                    if w[0] < min_x or w[0] > max_x or w[1] < min_y or w[1] > max_y:
                        continue
                    if _is_free(w[0], w[1], obstacles, half) and _edge_free(p, w, obstacles, half):
                        return node, w
        return None, None

    start_n, start_w = snap(start)
    goal_n, goal_w = snap(goal)
    if start_n is None or goal_n is None:
        return None

    neighbors_8 = [
        (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
        (1, 1, 1.41421), (-1, 1, 1.41421), (1, -1, 1.41421), (-1, -1, 1.41421),
    ]

    open_set = [(0.0, start_n)]
    came_from = {}
    g_score = {start_n: 0.0}
    found = None

    while open_set:
        _, current = heapq.heappop(open_set)
        if current == goal_n:
            found = current
            break

        c_w = to_world(*current)
        for d_col, d_row, cost in neighbors_8:
            nxt = (current[0] + d_col, current[1] + d_row)
            n_w = to_world(*nxt)
            if n_w[0] < min_x or n_w[0] > max_x or n_w[1] < min_y or n_w[1] > max_y:
                continue
            if not _is_free(n_w[0], n_w[1], obstacles, half):
                continue
            # 격자 '점'만 보면 대각선이 정사각형 모서리를 잘라먹는다 — 간선도 검사
            if not _edge_free(c_w, n_w, obstacles, half):
                continue

            tentative = g_score[current] + cost * GRID_RES
            if nxt not in g_score or tentative < g_score[nxt]:
                g_score[nxt] = tentative
                came_from[nxt] = current
                h = math.hypot(n_w[0] - goal_w[0], n_w[1] - goal_w[1])
                heapq.heappush(open_set, (tentative + h, nxt))

    if found is None:
        return None

    raw = []
    curr = found
    while curr in came_from:
        raw.append(to_world(*curr))
        curr = came_from[curr]
    raw.append(start_w)
    raw.reverse()

    pts = [tuple(start)] + raw + [tuple(goal)]

    # 가시선(LOS) 스무딩 — 검증되지 않은 점은 절대 붙이지 않는다
    smoothed = [pts[0]]
    idx = 0
    while idx < len(pts) - 1:
        for nxt_idx in range(len(pts) - 1, idx, -1):
            if _edge_free(pts[idx], pts[nxt_idx], obstacles, half):
                smoothed.append(pts[nxt_idx])
                idx = nxt_idx
                break
        else:
            return None
    return smoothed


def plan_astar_los_path(
    start_pose: List[float],
    goal_pose: List[float],
    obstacles: Optional[List[Tuple[float, float]]] = None,
    half: float = CARRY_KEEP_OUT_HALF,
    bounds: Tuple[float, float, float, float] = DEFAULT_PATH_BOUNDS,
    start_escape: Optional[Tuple[int, int]] = None,
    goal_escape: Optional[Tuple[int, int]] = None,
) -> List[List[float]]:
    """운반 중 실린지 폭을 반영한 최단 회피 궤적 생성.

    행 간격(35mm)이 실린지 두 개 폭(32mm)보다 겨우 3mm 넓어서, 슬롯에서
    y 방향으로 빠져나오는 경로는 존재하지 않는다. 그래서 3단계로 나눈다.

    1. 탈출 — 슬롯에서 넉넉한 x 축 바깥으로 직선으로 빠져나온다
    2. 이송 — 자유 공간에서 A* (격자 점과 간선을 모두 검사)
    3. 진입 — 목표 슬롯으로 같은 규칙을 거꾸로 적용

    Args:
        start_pose: [x, y, z, rx, ry, rz]
        goal_pose: [x, y, z, rx, ry, rz]
        obstacles: [(ox, oy), ...] 현재 실제로 꽂혀 있는 실린지 좌표 목록
        half: keep-out 정사각형 반폭. 기본값은 운반물 폭을 포함한 46.0mm
        bounds: (min_x, max_x, min_y, max_y)
        start_escape: 출발 슬롯의 탈출 방향 (x부호, y부호). `escape_direction()` 참고
        goal_escape: 목표 슬롯의 진입 방향

    Returns:
        순차 이동할 6자유도 웨이포인트 목록 [[x, y, z, rx, ry, rz], ...]

    Raises:
        NoPathFound: 회피 경로가 없을 때. 직선 폴백은 관통하므로 내지 않는다.
    """
    sx, sy, sz = start_pose[0], start_pose[1], start_pose[2]
    gx, gy, gz = goal_pose[0], goal_pose[1], goal_pose[2]
    rx, ry, rz = start_pose[3], start_pose[4], start_pose[5]

    obs_list = list(obstacles or [])

    # 출발·목표 슬롯의 실린지는 각각 '지금 들고 있는 것'과 '비어 있는 자리'이므로
    # 장애물에서 뺀다. 나머지는 전부 남긴다.
    active_obs = [
        (ox, oy) for ox, oy in obs_list
        if math.hypot(ox - sx, oy - sy) > 10.0 and math.hypot(ox - gx, oy - gy) > 10.0
    ]

    # 1. 다이렉트 가시선(LOS) 통과 가능 시 즉시 2점 최단 직항
    if _edge_free((sx, sy), (gx, gy), active_obs, half):
        return [list(start_pose), list(goal_pose)]

    starts = _escape_candidates((sx, sy), active_obs, half, bounds, start_escape)
    goals = _escape_candidates((gx, gy), active_obs, half, bounds, goal_escape)
    if not starts or not goals:
        raise NoPathFound(
            f"슬롯 탈출 불가: ({sx:.1f},{sy:.1f}) -> ({gx:.1f},{gy:.1f})"
        )

    for _, s_pt, _s_dir in starts:
        for _, g_pt, _g_dir in goals:
            if not _edge_free((sx, sy), s_pt, active_obs, half - SAFETY_MARGIN):
                continue
            if not _edge_free(g_pt, (gx, gy), active_obs, half - SAFETY_MARGIN):
                continue
            mid = _astar_grid(s_pt, g_pt, active_obs, half, bounds)
            if mid is None:
                continue

            pts = [(sx, sy)] + list(mid) + [(gx, gy)]
            # 연속 중복 제거
            path = [pts[0]]
            for p in pts[1:]:
                if math.hypot(p[0] - path[-1][0], p[1] - path[-1][1]) > 1e-6:
                    path.append(p)

            waypoints = []
            for i, pt in enumerate(path):
                if i == len(path) - 1:
                    waypoints.append([pt[0], pt[1], gz, goal_pose[3], goal_pose[4], goal_pose[5]])
                else:
                    waypoints.append([pt[0], pt[1], sz, rx, ry, rz])
            return waypoints

    raise NoPathFound(f"경로 없음: ({sx:.1f},{sy:.1f}) -> ({gx:.1f},{gy:.1f})")


def calc_blend_radii(
    waypoints: List[List[float]],
    max_radius: float = BLEND_RADIUS_MAX,
    min_radius: float = 1.0,
    safety: float = 0.9,
) -> List[float]:
    """`moveb` 에 넘길 구간별 블렌드 반경. `waypoints[1:]` 에 대응한다.

    컨트롤러가 걸리는 조건이 **두 가지**다. 하나만 맞추면 moveb 가 통째로
    거부되고, 거부돼도 파이썬에는 예외가 오지 않는다. 로봇은 한 점도
    움직이지 않고 이어지는 `movel` 이 목표까지 직선으로 가면서 장애물을
    관통한다.

    1. **반경 자체가 인접 구간 절반을 넘으면 안 된다**

           [CheckUnavailableBlendRad] Blend Radius EXCEEDS LIMIT-DIST!!!!
           Input-Rad(10.000)mm > Cur.max_dist(8.500)mm

    2. **원호의 접점이 구간 안에 들어와야 한다.** 꺾임이 급하면 반경이
       구간 절반보다 작아도 접점이 구간 밖으로 나간다.

           [Seg-0] InterSect Point(358.045,-81.955,315.500)mm is out of range
                   (357.000,-83.000,315.500)mm~(344.979,-95.021,315.500)mm

       내각 θ 인 모서리에서 접점까지 필요한 거리는 ``r / tan(θ/2)`` 다.
       2026-08-26 실기의 그 지점은 θ=45°, 구간 17.0mm, 반경 7.65mm 여서
       ``7.65 / tan(22.5°) = 18.47mm`` 가 필요했고 1.47mm 모자랐다.
       컨트롤러가 보고한 초과량 1.478mm 와 같은 값이다.

    슬롯 탈출 구간은 이웃 실린지를 벗어나는 데 필요한 만큼만 짧게(17mm 내외)
    나오고, 탈출 직후 목표 쪽으로 돌아서면서 꺾임이 급해진다. 두 조건이 겹치는
    자리라 여기서 제일 자주 걸린다.

    마지막 점은 정확히 도달해야 하므로 0.0 을 준다.
    """
    pts = [(p[0], p[1]) for p in waypoints]
    if len(pts) < 2:
        return []

    seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]

    radii: List[float] = []
    for i in range(1, len(pts)):
        if i == len(pts) - 1:
            radii.append(0.0)
            continue

        shorter = min(seg[i - 1], seg[i])
        if shorter <= 0.0:
            radii.append(0.0)
            continue

        # 조건 1 — 인접 구간 절반
        by_length = safety * 0.5 * shorter

        # 조건 2 — 원호 접점이 구간 안에 들어오려면 r <= L * tan(θ/2)
        ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
        bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        cos_turn = (ax * bx + ay * by) / (seg[i - 1] * seg[i])
        interior = math.pi - math.acos(max(-1.0, min(1.0, cos_turn)))
        half_tan = math.tan(interior / 2.0)
        by_angle = safety * shorter * half_tan if half_tan > 1e-6 else 0.0

        r = min(max_radius, by_length, by_angle)
        radii.append(round(r, 2) if r >= min_radius else 0.0)
    return radii
