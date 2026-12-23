#!/usr/bin/env python3
"""운반 회피 경로(A* + LOS) 회귀 테스트.

여기서 막으려는 것은 하나입니다 — **계획된 경로가 실린지에 닿는 것**.

플래너가 "피했다"고 판정하는 기준(keep-out 46mm)과, 실제로 닿는 기준
(실린지 반폭 16 + 운반 중 실린지 반폭 16 = 32mm)은 다릅니다. 아래 테스트는
플래너의 판정을 믿지 않고, 계획된 폴리라인을 촘촘히 샘플링해서 **실제
틈**을 직접 잽니다.

좌표는 `config/poses.yaml`(SSOT)에서 읽습니다. 재티칭하면 이 테스트가
같이 따라갑니다.
"""

import math
import os

import pytest
import yaml

from m0609_syringe_inspection import poses


CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "poses.yaml"
)

#: 두 실린지가 실제로 맞닿는 중심 거리 (정사각형 모델)
TOUCH = poses.SYRINGE_HALF + poses.PAYLOAD_HALF


@pytest.fixture(scope="module")
def cfg():
    with open(CONFIG, "r") as f:
        return yaml.safe_load(f)


def slot(tray, idx):
    return poses.calc_slot_pose(
        tray["origin_pose"], idx, cols=tray["cols"], dx=tray["dx"], dy=tray["dy"]
    )


def real_gap(path, obstacles):
    """계획된 폴리라인과 실린지 사이의 최소 실제 틈 (mm). 음수면 접촉."""
    worst = float("inf")
    for a, b in zip(path, path[1:]):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        steps = max(1, int(length * 4))
        for i in range(steps + 1):
            px = a[0] + (b[0] - a[0]) * i / steps
            py = a[1] + (b[1] - a[1]) * i / steps
            for ox, oy in obstacles:
                worst = min(worst, max(abs(px - ox), abs(py - oy)) - TOUCH)
    return worst


def live_obstacles(obstacles, start, goal):
    """플래너 자신의 면제 규칙(출발·목표 슬롯 10mm)을 적용하고 남는 진짜 장애물."""
    return [
        c for c in obstacles
        if math.hypot(c[0] - start[0], c[1] - start[1]) > 10.0
        and math.hypot(c[0] - goal[0], c[1] - goal[1]) > 10.0
    ]



def plan(start, goal, obstacles, **kw):
    """노드의 `_plan_transfer` 와 같은 규칙 — 전 마진 우선, 실패하면 축소 마진.

    검사 두 열 간격(70.5mm)은 전 마진(반폭 46)으로는 통로가 안 나온다.
    3행 이상 트레이의 **가운데 행 + 바깥 열** 슬롯은 그래서 전 마진 경로가
    없고, 두 열 사이 중앙을 축소 마진으로 지난다.

    Returns:
        (경로, "full" | "fallback")
    """
    try:
        return poses.plan_astar_los_path(start, goal, obstacles=obstacles, **kw), "full"
    except poses.NoPathFound:
        return (
            poses.plan_astar_los_path(
                start, goal, obstacles=obstacles,
                half=poses.FALLBACK_KEEP_OUT_HALF, **kw
            ),
            "fallback",
        )


def transfer_cases(cfg):
    """실제 좌표 기준 24개 이송 케이스: 배출 8 + 보충 16."""
    itray, gtray = cfg["inspect_tray"], cfg["good_tray"]
    n_i = itray["rows"] * itray["cols"]
    n_g = gtray["rows"] * gtray["cols"]
    isl = [slot(itray, i) for i in range(n_i)]
    gsl = [slot(gtray, i) for i in range(n_g)]
    xy = lambda p: (p[0], p[1])

    for s in range(n_i):
        obstacles = [xy(p) for p in gsl] + [xy(p) for p in isl]
        for name, via in (
            ("recycle", cfg["recycle_box"]["via_pose"]),
            ("discard", cfg["discard_box"]["via_pose"]),
        ):
            yield (
                f"배출 slot{s}->{name}", isl[s], via, obstacles,
                {"start_escape": poses.escape_direction(s, itray["rows"], itray["cols"])},
            )

    for g in range(n_g):
        for t in range(n_i):
            # 양품 g 를 집는 시점: g 이전 슬롯은 이미 소진, 검사 t 는 비어 있음
            obstacles = (
                [xy(p) for p in gsl[g:]] + [xy(p) for i, p in enumerate(isl) if i != t]
            )
            yield (
                f"보충 good{g}->inspect{t}", gsl[g], isl[t], obstacles,
                {
                    "start_escape": poses.escape_direction(g, gtray["rows"], gtray["cols"]),
                    "goal_escape": poses.escape_direction(t, itray["rows"], itray["cols"]),
                },
            )


# ── keep-out 정의 ───────────────────────────────────────────────────────────

def test_carry_keep_out_includes_payload():
    """운반 중 keep-out 은 장애물 반폭 + **운반물 반폭** + 마진이어야 한다.

    운반물을 점으로 보면(=KEEP_OUT_HALF) 이웃 실린지와 실제로 접촉한다.
    """
    assert poses.PAYLOAD_HALF == poses.SYRINGE_HALF
    assert poses.CARRY_KEEP_OUT_HALF == (
        poses.SYRINGE_HALF + poses.PAYLOAD_HALF + poses.SAFETY_MARGIN
    )
    assert poses.CARRY_KEEP_OUT_HALF > poses.KEEP_OUT_HALF


def test_default_half_is_carry_aware():
    """기본 인자가 운반 폭을 반영해야 한다 — 호출자가 잊어도 안전한 쪽으로."""
    import inspect

    sig = inspect.signature(poses.plan_astar_los_path)
    assert sig.parameters["half"].default == poses.CARRY_KEEP_OUT_HALF


def test_grid_res_finer_than_corridor():
    """격자가 자유 복도보다 성기면 통과 여부가 위상 운에 걸린다.

    양품↔검사 복도 폭 = (검사x - 양품x) - 2 * CARRY_KEEP_OUT_HALF.
    """
    corridor = (476.0 - 357.0) - 2 * poses.CARRY_KEEP_OUT_HALF
    assert poses.GRID_RES < corridor


# ── 실제 좌표 전수 검증 ─────────────────────────────────────────────────────

def test_every_transfer_has_a_path(cfg):
    """24개 이송 케이스 전부 경로가 나와야 한다."""
    failed = []
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        try:
            plan(start, goal, obstacles, **kw)
        except poses.NoPathFound as exc:
            failed.append(f"{name}: {exc}")
    assert not failed, "경로 산출 실패:\n" + "\n".join(failed)


def test_no_planned_path_touches_a_syringe(cfg):
    """계획된 경로가 실린지에 닿으면 안 된다.

    이게 이 파일의 본 목적입니다. 운반물 폭을 빼먹은 플래너는 여기서 음수
    틈이 나옵니다 (수정 전: 최악 -3.93mm).
    """
    worst = ("", float("inf"))
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        gap = real_gap(path, live_obstacles(obstacles, start, goal))
        if gap < worst[1]:
            worst = (name, gap)
    assert worst[1] > 0.0, f"경로가 실린지에 접촉: {worst[0]} 최소 틈 {worst[1]:.2f}mm"


def test_every_segment_passes_line_of_sight(cfg):
    """모든 세그먼트가 keep-out 을 통과하지 않아야 한다.

    격자 '점'만 검사하면 대각선 간선이 정사각형 모서리를 잘라먹는다.
    출발·목표 슬롯을 빠져나오는 구간은 행 간격(35mm)이 물리적으로 좁아
    마진을 다 줄 수 없으므로, 접촉 기준(TOUCH)으로만 검사한다.
    """
    violations = []
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        live = live_obstacles(obstacles, start, goal)
        for a, b in zip(path, path[1:]):
            for ox, oy in live:
                if poses.segment_intersects_aabb(a[0], a[1], b[0], b[1], ox, oy, TOUCH):
                    violations.append(
                        f"{name}: ({a[0]:.1f},{a[1]:.1f})->({b[0]:.1f},{b[1]:.1f}) "
                        f"가 실린지 ({ox:.1f},{oy:.1f}) 관통"
                    )
    assert not violations, "\n".join(violations)


def test_path_starts_at_start_and_ends_at_goal(cfg):
    """첫 점은 출발 자세, 끝 점은 목표 자세여야 한다 (노드가 [1:] 로 자른다)."""
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        assert path[0][:2] == pytest.approx(start[:2]), name
        assert path[-1][:2] == pytest.approx(goal[:2]), name
        assert len(path[0]) == 6 and len(path[-1]) == 6, name


# ── 실패를 값으로 숨기지 않기 ───────────────────────────────────────────────

def test_no_path_raises_instead_of_returning_a_straight_line():
    """해가 없으면 예외를 올려야 한다.

    조용히 2점 직선을 돌려주면 노드가 그대로 moveb 로 실행해서 장애물을
    관통한다. 로그에도 "총 2개 웨이포인트"라고만 찍혀 직항과 구분되지 않는다.
    """
    goal = [476.0, -118.0, 315.5, 0.0, 180.0, 0.0]
    start = [357.0, -118.0, 315.5, 0.0, 180.0, 0.0]
    # 목표를 사방에서 포위
    blocked = [(476.0, -190.0), (476.0, -46.0), (404.0, -118.0), (548.0, -118.0)]

    with pytest.raises(poses.NoPathFound):
        poses.plan_astar_los_path(start, goal, obstacles=blocked)


def test_direct_path_when_nothing_is_in_the_way():
    """장애물이 없으면 2점 직항이어야 한다 (불필요한 우회 금지)."""
    start = [476.0, -118.0, 315.5, 0.0, 180.0, 0.0]
    goal = [436.5, -205.0, 315.5, 0.0, 180.0, 0.0]
    path = poses.plan_astar_los_path(start, goal, obstacles=[])
    assert len(path) == 2


# ── 탈출 방향 규칙 ──────────────────────────────────────────────────────────

def test_escape_direction_leaves_the_tray_sideways():
    """검사 트레이(2열): 0열은 -x, 1열은 +x. 두 열 사이에는 복도가 없다."""
    assert poses.escape_direction(0, 2, 2)[0] == -1   # row0 col0
    assert poses.escape_direction(1, 2, 2)[0] == +1   # row0 col1
    assert poses.escape_direction(2, 2, 2)[0] == -1   # row1 col0
    assert poses.escape_direction(3, 2, 2)[0] == +1   # row1 col1


def test_escape_direction_uses_outer_row_for_y():
    """바깥 행은 y 도 바깥으로 거들어 이웃 행과의 여유를 즉시 벌린다."""
    assert poses.escape_direction(0, 2, 2)[1] == -1   # 첫 행 -> 아래로
    assert poses.escape_direction(2, 2, 2)[1] == +1   # 마지막 행 -> 위로
    assert poses.escape_direction(1, 4, 1)[1] == 0    # 가운데 행 -> x 만


def test_single_column_tray_escapes_toward_the_cell():
    """양품 트레이는 1열이라 양쪽이 모두 바깥 — 작업 공간 쪽(+x)으로 뺀다."""
    assert poses.escape_direction(0, 4, 1)[0] == +1


# ── 두 열 사이로는 못 지나간다 ──────────────────────────────────────────────

def test_inter_column_gap_is_not_a_corridor(cfg):
    """검사 두 열 간격(70.5mm)은 운반 통로가 되지 못한다.

    복도가 되려면 2 * CARRY_KEEP_OUT_HALF = 92mm 가 필요하다. 이 사실이
    깨지면(재티칭 등) 탈출 방향 규칙을 다시 생각해야 한다.
    """
    assert cfg["inspect_tray"]["dx"] < 2 * poses.CARRY_KEEP_OUT_HALF


# ── moveb 블렌드 반경 ────────────────────────────────────────────────────────

def test_blend_radius_never_exceeds_controller_limit(cfg):
    """블렌드 반경이 인접 구간의 절반을 넘으면 컨트롤러가 moveb 를 통째로 거부한다.

    거부돼도 파이썬에는 예외가 오지 않는다. 로봇은 한 점도 안 움직이고,
    이어지는 movel 이 목표까지 직선으로 가면서 장애물을 관통한다.
    2026-08-26 실기에서 실제로 이 경로로 사고가 났다:

        [CheckUnavailableBlendRad](B-C) Blend Radius EXCEEDS LIMIT-DIST!!!!
        Input-Rad(10.000)mm > Cur.max_dist(8.500)mm

    슬롯 탈출 구간은 이웃 실린지를 벗어나는 데 필요한 만큼만 짧게 나오므로
    (17mm 내외) 고정 10mm 로는 항상 걸린다.
    """
    violations = []
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        radii = poses.calc_blend_radii(path)
        assert len(radii) == len(path) - 1, name

        seg = [
            math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(path, path[1:])
        ]
        for i, r in enumerate(radii, start=1):
            if r == 0.0:
                continue
            limit = 0.5 * min(seg[i - 1], seg[i])
            if r > limit:
                violations.append(
                    f"{name}: 웨이포인트 {i} 반경 {r:.2f}mm > 한계 {limit:.2f}mm"
                )
    assert not violations, "\n".join(violations)


def test_blend_radius_arc_tangent_stays_inside_the_segment(cfg):
    """급한 꺾임에서는 반경이 구간 절반보다 작아도 원호 접점이 구간 밖으로 나간다.

    컨트롤러가 거부하는 두 번째 조건이다. 반경만 줄여서는 안 잡힌다.

        [Seg-0] InterSect Point(358.045,-81.955,315.500)mm is out of range
                (357.000,-83.000,315.500)mm~(344.979,-95.021,315.500)mm

    내각 θ 인 모서리에서 접점까지 필요한 거리는 r / tan(θ/2) 다.
    """
    violations = []
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        pts = [(p[0], p[1]) for p in path]
        seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
        radii = poses.calc_blend_radii(path)

        for i, r in enumerate(radii, start=1):
            if r == 0.0 or i == len(pts) - 1:
                continue
            ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
            bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
            cos_turn = (ax * bx + ay * by) / (seg[i - 1] * seg[i])
            interior = math.pi - math.acos(max(-1.0, min(1.0, cos_turn)))
            need = r / math.tan(interior / 2.0)
            avail = min(seg[i - 1], seg[i])
            if need > avail:
                violations.append(
                    f"{name}: 웨이포인트 {i} 내각 {math.degrees(interior):.1f}° "
                    f"반경 {r:.2f}mm → 접점 {need:.2f}mm 필요, 가용 {avail:.2f}mm"
                )
    assert not violations, "\n".join(violations)


def test_blend_radius_matches_the_second_field_failure():
    """실기에서 거부된 그 모서리(내각 45°, 구간 17.0mm)가 한계 안으로 들어와야 한다.

    반경 7.65mm 는 7.65/tan(22.5°) = 18.47mm 를 요구해서 17.0mm 를 1.47mm
    넘겼다. 컨트롤러가 보고한 초과량 1.478mm 와 같다.
    """
    wps = [
        [357.000, -83.000, 315.5, 0, 180, 0],
        [344.979, -95.021, 315.5, 0, 180, 0],
        [405.000, -95.000, 315.5, 0, 180, 0],
        [430.000, -35.000, 315.5, 0, 180, 0],
        [525.000, -35.000, 315.5, 0, 180, 0],
        [558.521, -70.979, 315.5, 0, 180, 0],
        [546.500, -83.000, 315.5, 0, 180, 0],
    ]
    r = poses.calc_blend_radii(wps)[0]
    need = r / math.tan(math.radians(45.0) / 2.0)
    assert need <= 17.0, f"반경 {r}mm → 접점 {need:.2f}mm 필요, 구간은 17.0mm"


def test_blend_radius_last_point_is_exact():
    """마지막 점은 블렌드하지 않는다 — 배출지·슬롯에 정확히 도달해야 한다."""
    wps = [
        [546.5, -118.0, 315.5, 0, 180, 0],
        [558.5, -130.0, 315.5, 0, 180, 0],
        [525.0, -165.0, 315.5, 0, 180, 0],
        [436.5, -205.0, 315.5, 0, 180, 0],
    ]
    assert poses.calc_blend_radii(wps)[-1] == 0.0


def test_blend_radius_matches_the_field_failure():
    """실기에서 거부된 그 경로가 이제는 한계 안으로 들어와야 한다.

    로그의 `Cur.max_dist(8.500)mm` 는 첫 구간 17.00mm 의 절반이다.
    """
    wps = [
        [546.5, -118.0, 315.5, 0, 180, 0],
        [558.5, -130.0, 315.5, 0, 180, 0],
        [525.0, -165.0, 315.5, 0, 180, 0],
        [436.5, -205.0, 315.5, 0, 180, 0],
    ]
    first = poses.calc_blend_radii(wps)[0]
    assert first < 8.5, f"첫 웨이포인트 반경 {first}mm 가 한계 8.5mm 를 넘는다"


def test_direct_two_point_path_needs_no_blend():
    """2점 직항이면 블렌드할 중간점이 없다."""
    assert poses.calc_blend_radii([[0, 0, 0, 0, 0, 0], [100, 0, 0, 0, 0, 0]]) == [0.0]
    assert poses.calc_blend_radii([[0, 0, 0, 0, 0, 0]]) == []


# ── 도달 가능 영역 ──────────────────────────────────────────────────────────

def test_waypoints_stay_near_taught_stations(cfg):
    """경유점이 티칭된 스테이션에서 크게 벗어나면 안 된다.

    플래너는 로봇의 도달 가능 영역을 모른다. 티칭된 좌표는 실기에서 가 본
    곳이므로, 그 껍데기에서 크게 벗어난 경유점은 도달 불가일 수 있다.
    2026-08-26 실기에서 검사 2열 우측 복도 x=595 (가장 오른쪽 티칭점보다
    48.5mm 밖)가 실제로 거부됐다.

        [ERR] Pose(595.00mm, -130.00mm, 315.50mm, 0, 180, 0) is NOT REACHABLE
    """
    itray, gtray = cfg["inspect_tray"], cfg["good_tray"]
    taught = (
        [slot(itray, i) for i in range(itray["rows"] * itray["cols"])]
        + [slot(gtray, i) for i in range(gtray["rows"] * gtray["cols"])]
        + [cfg["recycle_box"]["via_pose"], cfg["discard_box"]["via_pose"]]
    )
    min_x = min(p[0] for p in taught)
    max_x = max(p[0] for p in taught)
    min_y = min(p[1] for p in taught)
    max_y = max(p[1] for p in taught)

    #: 슬롯 탈출에 필요한 만큼만 허용한다 (실측 최대 12.0mm)
    MARGIN = 20.0

    violations = []
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        for p in plan(start, goal, obstacles, **kw)[0]:
            if not (min_x - MARGIN <= p[0] <= max_x + MARGIN):
                violations.append(f"{name}: x={p[0]:.1f} 이 티칭 범위 [{min_x},{max_x}] ±{MARGIN} 밖")
            if not (min_y - MARGIN <= p[1] <= max_y + MARGIN):
                violations.append(f"{name}: y={p[1]:.1f} 이 티칭 범위 [{min_y},{max_y}] ±{MARGIN} 밖")
    assert not violations, "\n".join(sorted(set(violations)))


def test_default_bounds_exclude_the_unreachable_right_corridor(cfg):
    """검사 2열 우측 자유 복도는 도달 불가라 기본 bounds 가 배제해야 한다."""
    corridor_start = cfg["inspect_tray"]["origin_pose"][0] + cfg["inspect_tray"]["dx"] + poses.CARRY_KEEP_OUT_HALF
    assert poses.DEFAULT_PATH_BOUNDS[1] < corridor_start, (
        f"max_x {poses.DEFAULT_PATH_BOUNDS[1]} 가 우측 복도 시작 {corridor_start} 이상이면 "
        f"도달 불가 좌표를 낸다"
    )


def test_direct_paths_give_moveb_too_few_via_points(cfg):
    """직항 2점 경로는 `moveb` 의 경유점 하한(2개)을 못 채운다.

    노드는 `waypoints[1:]` 를 `moveb` 에 넘긴다. 2점 경로면 경유점이 1개가
    되는데 매뉴얼상 `moveb` 는 2~50개를 요구한다.

        Too small Via points(1) are Requested. Be sure total number is in the range, 2~50

    거부되면 로봇이 안 움직이고, 노드는 미도달로 판단해 공정을 멈춘다. 2점
    경로는 직선이므로 `movel` 로 따라가면 계획 그대로 간다 — 노드는 경유점이
    2개 미만이면 `movel` 을 써야 한다.

    슬롯이 전부 차 있는 24케이스에는 2점 경로가 없다. **일부 슬롯이 이미
    배출된 상태**에서 나오므로, 그 상황을 만들어 확인한다.
    """
    itray = cfg["inspect_tray"]
    n_i = itray["rows"] * itray["cols"]
    isl = [slot(itray, i) for i in range(n_i)]
    gtray = cfg["good_tray"]
    gsl = [slot(gtray, i) for i in range(gtray["rows"] * gtray["cols"])]
    xy = lambda p: (p[0], p[1])                                    # noqa: E731

    # 검사 트레이가 거의 비었을 때 — 막는 것이 없으니 직항이 나온다
    empty = set(range(n_i)) - {0}
    obstacles = [xy(p) for p in gsl] + [xy(p) for i, p in enumerate(isl) if i not in empty]
    path = poses.plan_astar_los_path(
        isl[0], cfg["discard_box"]["via_pose"], obstacles=obstacles,
        start_escape=poses.escape_direction(0, itray["rows"], itray["cols"]),
    )
    assert len(path) == 2, f"이 상태에서는 직항이 나와야 한다 (실제 {len(path)}점)"
    assert len(path) - 1 < 2, "경유점이 1개 — 노드는 moveb 가 아니라 movel 을 써야 한다"


def test_moveb_via_point_count_stays_within_manual_limits(cfg):
    """경유점이 2개 이상인 경로는 50개를 넘지 않아야 한다 (매뉴얼 상한)."""
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        path, _tier = plan(start, goal, obstacles, **kw)
        via = len(path) - 1
        assert via <= 50, f"{name}: 경유점 {via}개 > 50"


# ── 배출 관절 경로 (poses.yaml) ─────────────────────────────────────────────

def test_box_joint_paths_are_well_formed(cfg):
    """배출·복귀 관절 경로가 6축 값으로 채워져 있어야 한다.

    `via_pose` 까지는 A* 회피 경로로 가고, 박스로 들어가는 구간은 관절 좌표로
    간다. 티칭 시점에 특이점·도달 한계를 확인한 경로라 자세가 보장된다.
    """
    for box in ("recycle_box", "discard_box"):
        b = cfg[box]
        for key in ("drop_posj", "return_posj"):
            path = b.get(key)
            assert path, f"{box}.{key} 가 비어 있다"
            for i, j in enumerate(path):
                assert len(j) == 6, f"{box}.{key}[{i}] 가 6축이 아니다: {j}"
                for v in j:
                    assert isinstance(v, (int, float)), f"{box}.{key}[{i}] 에 숫자가 아닌 값: {j}"


def test_standby_is_defined_for_the_return_path(cfg):
    """복귀 경로 끝에 붙일 standby_posj 가 있어야 한다."""
    standby = cfg.get("standby_posj")
    assert standby and len(standby) == 6, f"standby_posj 가 6축이 아니다: {standby}"


def test_recycle_uses_a_spline_and_discard_a_single_point(cfg):
    """점 개수가 곧 명령 종류다 — 1점이면 movej, 2점 이상이면 movesj.

    현재 티칭은 재활용이 3점 스플라인, 폐기가 1점이다. 개수가 바뀌면 명령도
    바뀌므로, 바뀐 것을 알아채라고 고정해 둔다.
    """
    assert len(cfg["recycle_box"]["drop_posj"]) >= 2, "재활용 배출은 movesj 를 기대한다"
    assert len(cfg["discard_box"]["drop_posj"]) == 1, "폐기 배출은 movej 를 기대한다"


def test_grid_aligns_with_tray_rows_and_column_midline(cfg):
    """격자가 슬롯 행과 두 열 중앙에 맞아야 좁은 통로에서 여유가 살아난다.

    격자 원점은 `bounds` 의 min_x / min_y 다. 3행 구성에서 (2,2) 슬롯이 검사
    두 열 사이를 지날 때, 이 정렬이 없으면 여유가 3.00 -> 1.18mm 로 떨어진다.
    재티칭으로 좌표가 바뀌면 `path_bounds` 도 같이 맞춰야 한다.
    """
    itray = cfg["inspect_tray"]
    min_x, _, min_y, _ = poses.DEFAULT_PATH_BOUNDS
    res = poses.GRID_RES

    on_grid = lambda v, origin: abs((v - origin) / res - round((v - origin) / res)) < 1e-9  # noqa: E731

    col0 = itray["origin_pose"][0]
    midline = col0 + itray["dx"] / 2.0
    assert on_grid(midline, min_x), (
        f"두 열 중앙 {midline} 이 격자에 없다 (min_x={min_x}, res={res})"
    )

    for r in range(itray["rows"]):
        y = itray["origin_pose"][1] + r * itray["dy"]
        assert on_grid(y, min_y), f"검사 행 y={y} 가 격자에 없다 (min_y={min_y}, res={res})"


def test_fallback_margin_is_smaller_than_the_full_one():
    """축소 마진은 전 마진보다 작아야 의미가 있다 — 그리고 접촉보다는 커야 한다."""
    assert poses.FALLBACK_KEEP_OUT_HALF < poses.CARRY_KEEP_OUT_HALF
    assert poses.FALLBACK_KEEP_OUT_HALF > poses.SYRINGE_HALF + poses.PAYLOAD_HALF


def test_only_middle_rows_of_the_outer_column_need_the_fallback(cfg):
    """축소 마진은 **바깥 열 + 가운데 행** 슬롯에서만 쓰여야 한다.

    그 슬롯은 y 로도(같은 열 이웃이 35mm) x 바깥으로도(도달 한계) 못 나가서
    전 마진 경로가 없다. 두 열 사이 중앙을 축소 마진으로 지난다.

    다른 슬롯까지 축소 마진을 쓰기 시작하면 여유가 조용히 줄어든 것이다.
    """
    itray = cfg["inspect_tray"]
    rows, cols = itray["rows"], itray["cols"]

    fallback_slots = set()
    for name, start, goal, obstacles, kw in transfer_cases(cfg):
        _path, tier = plan(start, goal, obstacles, **kw)
        if tier == "fallback":
            fallback_slots.add(name)

    # 바깥 열(마지막 열) + 가운데 행 = 축소 마진이 필요한 유일한 조합
    expected = {
        r * cols + (cols - 1) for r in range(1, rows - 1)
    } if rows > 2 else set()

    got = {int(n.split("slot")[1].split("-")[0]) for n in fallback_slots if n.startswith("배출 slot")}
    assert got == expected, (
        f"축소 마진을 쓰는 배출 슬롯이 예상과 다르다.\n"
        f"  예상 {sorted(expected)} / 실제 {sorted(got)}\n"
        f"  (전체: {sorted(fallback_slots)})"
    )


# ── 판정 모듈 import 경로 ───────────────────────────────────────────────────

def test_inspection_node_imports_judgment_directly():
    """검사 노드는 `judgment` 를 직접 읽어야 한다 — `judgment_node` 를 거치지 않는다.

    `judgment_node.py` 는 맨 위에서 `rclpy` 를 import 한다. 그걸 거쳐 판정을
    가져오면 그 파일이 import 사슬에 끼어서, 노드 쪽을 건드릴 때 검사 노드가
    같이 죽는다. 웹도 같은 이유로 `judgment` 를 직접 읽는다
    (`backend/app/node_contract.py:59-61`).

    소스 텍스트로 본다 — `inspection_node` 는 rclpy 없이 import 되지 않는다.
    """
    src = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "m0609_syringe_inspection", "inspection_node.py",
    )
    with open(src, "r") as f:
        text = f.read()

    assert "from m0609_syringe_inspection.judgment import" in text, (
        "inspection_node 가 judgment 를 직접 import 해야 한다"
    )
    assert "from m0609_syringe_inspection.judgment_node import" not in text, (
        "inspection_node 가 judgment_node 를 거쳐 판정을 가져오면 안 된다"
    )


def test_judgment_stays_free_of_rclpy():
    """`judgment.py` 는 ROS 없이 import 되어야 한다 (CLAUDE.md §2).

    웹의 합성 모드(USE_ROS=0)와 CI 가 정확히 그 환경이다.
    """
    src = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "m0609_syringe_inspection", "judgment.py",
    )
    with open(src, "r") as f:
        text = f.read()
    assert "import rclpy" not in text, "judgment.py 에 rclpy 를 붙이면 판정이 통째로 죽는다"


# ── 판정 관리한계 — 노드와 웹이 같은 값을 봐야 한다 ─────────────────────────

JUDGMENT_PARAMS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "inspection_params.yaml",
)


@pytest.fixture(scope="module")
def params():
    with open(JUDGMENT_PARAMS, "r") as f:
        return yaml.safe_load(f)


def test_yaml_limits_match_judgment_defaults(params):
    """`inspection_params.yaml` 의 관리한계 == `judgment.py` 의 `DEFAULT_LIMITS`.

    **노드**는 yaml 파라미터로 판정하고, **웹**은 `judgment.py` 의
    `DEFAULT_LIMITS` 를 통째로 읽는다 (`backend/app/node_contract.py:310`).
    두 값이 어긋나면 **같은 실린지에 화면과 노드가 다른 OK/NG 를 낸다** —
    CLAUDE.md §2 가 경고하는 바로 그 상태다.

    값을 바꿀 때는 두 곳을 같이 고칠 것.
    """
    from m0609_syringe_inspection.judgment import DEFAULT_LIMITS

    node_params = params["/**"]["ros__parameters"]
    mismatch = []
    for key, default in DEFAULT_LIMITS.items():
        if key not in node_params:
            mismatch.append(f"{key}: yaml 에 없음 (judgment.py = {default})")
        elif float(node_params[key]) != float(default):
            mismatch.append(f"{key}: yaml {node_params[key]} != judgment.py {default}")
    assert not mismatch, (
        "노드(yaml)와 웹(judgment.py)의 판정 기준이 다릅니다:\n  " + "\n  ".join(mismatch)
    )


def test_every_judgment_limit_is_a_node_parameter(params):
    """관리한계 여섯 개가 전부 검사 노드의 파라미터여야 한다.

    예전에는 `z_bottom_threshold` 하나만 파라미터였고 나머지는 `judgment.py`
    기본값이 그대로 쓰였다. 그래서 yaml 을 고쳐도 실판정이 안 바뀌는 함정이
    있었다.
    """
    src = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "m0609_syringe_inspection", "inspection_node.py",
    )
    with open(src, "r") as f:
        text = f.read()

    # 이름을 하나씩 적지 않고 DEFAULT_LIMITS 를 통째로 돈다 — 키가 늘어도 따라간다
    assert "for _key, _default in DEFAULT_LIMITS.items()" in text, (
        "관리한계를 DEFAULT_LIMITS 로 일괄 선언해야 한다"
    )
    assert "limits=self.limits" in text, (
        "판정 호출이 파라미터로 읽은 limits 를 써야 한다"
    )
    assert "limits=DEFAULT_LIMITS" not in text, (
        "판정에 DEFAULT_LIMITS 를 직접 넘기면 yaml 튜닝이 안 먹는다"
    )


def test_limits_live_in_one_block_only(params):
    """관리한계는 `/**:` 한 곳에만 있어야 한다.

    예전에는 `judgment_node:` 블록에도 같은 값이 두 벌 있었다. 판정은
    `inspection_node` 가 하므로 그 블록은 안 먹는데, 거기를 고치고 왜 판정이
    안 바뀌는지 헤매게 된다. 한쪽만 튜닝되면 화면과 실제 판정이 갈린다.
    """
    from m0609_syringe_inspection.judgment import DEFAULT_LIMITS

    assert "judgment_node" not in params, (
        "judgment_node 블록이 남아 있다 — 관리한계는 /** 한 곳에만 둘 것"
    )
    node_params = params["/**"]["ros__parameters"]
    for key in DEFAULT_LIMITS:
        assert key in node_params, f"{key} 가 /** 블록에 없다"


# ── 발행되는 지표가 판정 근거와 같아야 한다 ─────────────────────────────────

SAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "m0609_syringe_inspection", "sample_data",
)


def _load_curve(name):
    import csv
    path = os.path.join(SAMPLE_DIR, name)
    with open(path, "r") as f:
        rows = [r for r in csv.reader(f) if r and not r[0].startswith("#")]
    return [[float(x) for x in r] for r in rows[1:]]


def test_result_message_carries_the_metrics_used_for_judgment():
    """발행되는 지표가 판정이 실제로 본 값이어야 한다.

    예전에는 전체 최대힘(`f_max`)과 평균힘(`f_avg`)을 각각 `break_loose_n` /
    `glide_mean_n` 이라는 **다른 이름**으로 실었고, `ripple_pp_n` 은 넘기지
    않아 항상 0.0 이었다. 화면·이력이 판정 근거가 아닌 값을 보고 있었다.
    """
    import json

    from m0609_syringe_inspection import contract, metrics

    samples = _load_curve("curve_code1_recycle_coating.csv")
    met = metrics.extract_metrics(samples)
    payload = json.loads(
        contract.format_result_msg(0, 1, "recycle_coating", "recycle_box", met, -127.0)
    )

    for key in ("break_loose_n", "glide_mean_n", "ripple_pp_n"):
        assert payload[key] == pytest.approx(met[key]), (
            f"{key}: 발행 {payload[key]} != 판정 {met[key]}"
        )

    # 전체 최대힘이 아니라 정지마찰 피크여야 한다
    forces = [s[2] for s in samples]
    assert payload["break_loose_n"] != pytest.approx(max(forces)), (
        "break_loose_n 이 전 구간 최대힘과 같다 — 예전의 f_max 를 그대로 싣고 있다"
    )


def test_ripple_is_actually_published():
    """`ripple_pp_n` 이 계산되고 발행되어야 한다.

    다섯 판정 기준 중 하나인데, 발행 경로에서 빠져 있어 늘 0.0 이었다.
    """
    import json

    from m0609_syringe_inspection import contract, metrics

    samples = _load_curve("curve_code1_recycle_coating.csv")
    met = metrics.extract_metrics(samples)
    assert met["ripple_pp_n"] > 0.0, "기준 곡선인데 리플이 0 이면 계산이 죽은 것"

    payload = json.loads(
        contract.format_result_msg(0, 1, "x", "recycle_box", met, -127.0)
    )
    assert payload["ripple_pp_n"] > 0.0


def test_process_manager_records_the_same_metrics():
    """이력에 남는 값도 판정 근거와 같아야 한다."""
    from m0609_syringe_inspection import metrics
    from m0609_syringe_inspection.process_manager import InspectionProcessManager

    samples = _load_curve("curve_code2_recycle_peak.csv")
    met = metrics.extract_metrics(samples)

    mgr = InspectionProcessManager(inspect_tray_size=8, good_tray_size=8)
    res = mgr.record_inspection(0, 2, "recycle_peak", metrics=met, stop_z=-127.0)

    for key in ("break_loose_n", "glide_mean_n", "ripple_pp_n"):
        assert res[key] == pytest.approx(met[key]), f"{key} 가 기록에서 어긋난다"


# ── 노드가 실제로 뜨는지 ────────────────────────────────────────────────────

def test_inspection_node_constructs():
    """`InspectionNode()` 가 예외 없이 만들어져야 한다.

    파라미터 중복 선언, `__init__` 안의 NameError 처럼 **띄워봐야 나오는**
    오류를 잡는다. 나머지 테스트는 순수 함수만 보기 때문에 이 부류가 전부
    통과해서 실기에서 처음 터진다.

        rclpy.exceptions.ParameterAlreadyDeclaredException:
            Parameter(s) already declared: ['z_bottom_threshold']

    로봇에 붙지 않는다 — `setup_dsr()` 를 부르지 않으면 `self.dsr` 는 None 이다.
    """
    rclpy = pytest.importorskip("rclpy")
    pytest.importorskip("std_msgs")

    from m0609_syringe_inspection.inspection_node import InspectionNode

    # 노드가 기본 컨텍스트로 만들어지므로 전역 init 을 쓴다
    rclpy.init()
    try:
        node = InspectionNode()
        try:
            # 판정 한계가 파라미터에서 제대로 읽혔는지
            from m0609_syringe_inspection.judgment import DEFAULT_LIMITS

            assert set(node.limits) == set(DEFAULT_LIMITS)
            assert node.z_bottom_threshold == node.limits["z_bottom_threshold"]
        finally:
            node.destroy_node()
    finally:
        rclpy.shutdown()


def test_no_parameter_is_declared_twice():
    """같은 파라미터를 두 번 선언하면 노드가 안 뜬다.

    `JUDGMENT_LIMIT_KEYS` 루프가 선언하는 이름을 리터럴로도 선언하면 충돌한다.
    """
    import re

    src = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "m0609_syringe_inspection", "inspection_node.py",
    )
    with open(src, "r") as f:
        text = f.read()

    literal = re.findall(r'declare_parameter\(\s*"([^"]+)"', text)
    dupes = {n for n in literal if literal.count(n) > 1}
    assert not dupes, f"리터럴로 두 번 선언된 파라미터: {sorted(dupes)}"

    from m0609_syringe_inspection.judgment import DEFAULT_LIMITS

    clash = sorted(set(literal) & set(DEFAULT_LIMITS))
    assert not clash, (
        f"DEFAULT_LIMITS 루프가 선언하는데 리터럴로도 선언됨: {clash}"
    )
