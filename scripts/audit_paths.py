#!/usr/bin/env python3
"""회피 경로를 **모든 트레이 상태 조합**으로 전수 검증한다.

`ws_cobot1/src/m0609_syringe_inspection/test/test_path_planner.py` 의 회귀
테스트는 상태를 **한 가지**만 씁니다 (배출은 슬롯이 전부 차 있음, 보충은 특정
소진 패턴). 그런데 실제 공정은 슬롯을 하나씩 배출하면서 장애물 배치가 계속
바뀝니다. 그 조합까지 매번 pytest 로 돌리면 느려서, 필요할 때만 이 스크립트로
돌립니다.

**언제 돌리나**

- `poses.py` 의 플래너나 keep-out 상수를 고쳤을 때
- `config/poses.yaml` 을 재티칭했을 때
- 실기에서 회피가 이상하게 동작했을 때

**무엇을 보나** — 세 가지 전부 위반이 0 이어야 합니다.

1. **경로 없음** — `NoPathFound`. 그 상태에서는 공정이 멈춥니다
2. **접촉** — 계획된 폴리라인이 실린지에 닿음. 플래너의 판정을 믿지 않고
   폴리라인을 촘촘히 샘플링해 실제 틈(`max(|Δx|,|Δy|) − 32mm`)을 직접 잽니다
3. **블렌드 위반** — `moveb` 가 거부될 반경. 컨트롤러 조건 **두 가지**를 모두
   봅니다. 거부되면 로봇은 한 점도 안 움직이는데 예외가 안 나고, 이어지는
   `movel` 이 목표까지 직선으로 가면서 장애물을 관통합니다

   - 반경 ≤ 인접 구간 절반 (`CheckUnavailableBlendRad`)
   - 원호 접점이 구간 안 (`InterSect Point ... is out of range`)

**사용법** — 레포 루트에서. ROS 없이 돕니다.

    python3 scripts/audit_paths.py           # 요약만
    python3 scripts/audit_paths.py -v        # 위반 케이스를 하나씩 출력

위반이 있으면 종료코드 1 을 냅니다.
"""

import argparse
import itertools
import math
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(REPO, "ws_cobot1", "src", "m0609_syringe_inspection")
sys.path.insert(0, PKG)

import yaml  # noqa: E402

from m0609_syringe_inspection import poses as P  # noqa: E402

CONFIG = os.path.join(PKG, "config", "poses.yaml")

#: 두 실린지가 실제로 맞닿는 중심 거리 (정사각형 모델)
TOUCH = P.SYRINGE_HALF + P.PAYLOAD_HALF


def slot(tray, idx):
    return P.calc_slot_pose(
        tray["origin_pose"], idx, cols=tray["cols"], dx=tray["dx"], dy=tray["dy"]
    )


def min_real_gap(path, obstacles):
    """폴리라인과 실린지 사이의 최소 실제 틈 (mm). 음수면 접촉."""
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


def blend_violations(path):
    """컨트롤러가 moveb 를 거부할 반경을 찾는다. 빈 목록이면 정상."""
    pts = [(p[0], p[1]) for p in path]
    seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])]
    bad = []
    for i, r in enumerate(P.calc_blend_radii(path), start=1):
        if r == 0.0 or i == len(pts) - 1:
            continue
        shorter = min(seg[i - 1], seg[i])
        if r > 0.5 * shorter:
            bad.append(f"wp{i} 반경 {r:.2f}mm > 구간절반 {0.5 * shorter:.2f}mm")
        ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
        bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        cos_turn = (ax * bx + ay * by) / (seg[i - 1] * seg[i])
        interior = math.pi - math.acos(max(-1.0, min(1.0, cos_turn)))
        need = r / math.tan(interior / 2.0)
        if need > shorter:
            bad.append(
                f"wp{i} 내각 {math.degrees(interior):.1f}° 접점 {need:.2f}mm > 가용 {shorter:.2f}mm"
            )
    return bad


def live(obstacles, start, goal):
    """플래너 자신의 면제 규칙(출발·목표 10mm)을 적용하고 남는 진짜 장애물."""
    return [
        c for c in obstacles
        if math.hypot(c[0] - start[0], c[1] - start[1]) > 10.0
        and math.hypot(c[0] - goal[0], c[1] - goal[1]) > 10.0
    ]


def plan(start, goal, obstacles, **kw):
    """노드의 `_plan_transfer` 와 같은 규칙 — 전 마진 우선, 실패하면 축소 마진."""
    try:
        return P.plan_astar_los_path(start, goal, obstacles=obstacles, **kw), "full"
    except P.NoPathFound:
        return (
            P.plan_astar_los_path(
                start, goal, obstacles=obstacles,
                half=P.FALLBACK_KEEP_OUT_HALF, **kw
            ),
            "fallback",
        )


def empty_patterns(n, full):
    """검사 트레이의 '이미 배출된 슬롯' 조합.

    전수는 2^n 이라 8슬롯이면 255개 × 나머지 = 36,720 케이스, 3분이 넘는다.
    기본은 표본만 돌린다. 무엇을 뺐는지 아래에서 출력한다.

    표본에 넣는 것:
      · 0·1·2개 배출  — 초기 상태와 그 직후
      · 순차 배출     — 실제 공정이 낮은 인덱스부터 배출하는 진행
      · 하나만 남음   — 가장 비어 있는 상태
    """
    if full:
        return list(itertools.chain.from_iterable(
            itertools.combinations(range(n), k) for k in range(n)
        ))

    pats = set()
    for k in (0, 1, 2):
        pats.update(itertools.combinations(range(n), k))
    for k in range(n):
        pats.add(tuple(range(k)))            # 순차 배출 진행
    for i in range(n):
        pats.add(tuple(j for j in range(n) if j != i))   # 하나만 남음
    return sorted(pats)


def ptr_values(n_g, full):
    """양품 트레이 소진 정도. 표본에서는 처음·중간·끝만."""
    if full:
        return list(range(n_g + 1))
    return sorted({0, n_g // 2, n_g})


def audit(cfg, verbose, full):
    itray, gtray = cfg["inspect_tray"], cfg["good_tray"]
    n_i = itray["rows"] * itray["cols"]
    n_g = gtray["rows"] * gtray["cols"]
    isl = [slot(itray, i) for i in range(n_i)]
    gsl = [slot(gtray, i) for i in range(n_g)]
    xy = lambda p: (p[0], p[1])                                    # noqa: E731

    boxes = (
        ("recycle", cfg["recycle_box"]["via_pose"]),
        ("discard", cfg["discard_box"]["via_pose"]),
    )

    stats = {"total": 0, "nopath": 0, "contact": 0, "blend": 0, "fallback": 0}
    worst = ("", float("inf"))

    def record(name, start, goal, obstacles, kw):
        stats["total"] += 1
        try:
            path, tier = plan(start, goal, obstacles, **kw)
            if tier == "fallback":
                stats["fallback"] += 1
        except P.NoPathFound as exc:
            stats["nopath"] += 1
            if verbose:
                print(f"  ✗ 경로없음  {name}: {exc}")
            return
        obs = live(obstacles, start, goal)
        gap = min_real_gap(path, obs) if obs else float("inf")
        bad = blend_violations(path)
        nonlocal worst
        if gap < worst[1]:
            worst = (name, gap)
        if gap <= 0.0:
            stats["contact"] += 1
            if verbose:
                print(f"  ❌ 접촉 {gap:+.2f}mm  {name}")
        if bad:
            stats["blend"] += 1
            if verbose:
                print(f"  ❌ 블렌드  {name}: {'; '.join(bad)}")

    # ── 2단계 배출 — 빈 슬롯 조합 × 양품 소진 정도 ─────────────────────────
    for empty in empty_patterns(n_i, full):
        for ptr in ptr_values(n_g, full):
            obstacles = (
                [xy(p) for p in gsl[ptr:]]
                + [xy(p) for i, p in enumerate(isl) if i not in empty]
            )
            for s in range(n_i):
                if s in empty:
                    continue
                for box_name, via in boxes:
                    record(
                        f"배출 empty={empty} ptr={ptr} slot{s}->{box_name}",
                        isl[s], via, obstacles,
                        {"start_escape": P.escape_direction(s, itray["rows"], itray["cols"])},
                    )

    # ── 3단계 보충 — 비어 있는 슬롯을 채운다 ────────────────────────────────
    for empty in empty_patterns(n_i, full):
        for t in empty:
            for g in range(n_g):
                obstacles = (
                    [xy(p) for p in gsl[g:]]
                    + [xy(p) for i, p in enumerate(isl) if i not in empty]
                )
                record(
                    f"보충 empty={empty} good{g}->slot{t}",
                    gsl[g], isl[t], obstacles,
                    {
                        "start_escape": P.escape_direction(g, gtray["rows"], gtray["cols"]),
                        "goal_escape": P.escape_direction(t, itray["rows"], itray["cols"]),
                    },
                )

    return stats, worst


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-v", "--verbose", action="store_true", help="위반 케이스를 하나씩 출력")
    ap.add_argument("--full", action="store_true",
                    help="빈 슬롯 조합을 전수로 (8슬롯이면 3분 이상)")
    args = ap.parse_args()

    with open(CONFIG, "r") as f:
        cfg = yaml.safe_load(f)

    print(f"좌표: {CONFIG}")
    print(
        f"keep-out: 장애물 {P.SYRINGE_HALF} + 운반 {P.PAYLOAD_HALF} + 마진 "
        f"{P.SAFETY_MARGIN} = {P.CARRY_KEEP_OUT_HALF}mm · 격자 {P.GRID_RES}mm\n"
    )

    n_i = cfg["inspect_tray"]["rows"] * cfg["inspect_tray"]["cols"]
    n_g = cfg["good_tray"]["rows"] * cfg["good_tray"]["cols"]
    pats = len(empty_patterns(n_i, args.full))
    ptrs = len(ptr_values(n_g, args.full))
    total_pats = 2 ** n_i
    print(f"검사 {n_i}슬롯 · 양품 {n_g}슬롯")
    if args.full:
        print(f"전수: 빈 슬롯 조합 {pats}개 × 양품 소진 {ptrs}개\n")
    else:
        print(f"표본: 빈 슬롯 조합 {pats}/{total_pats}개 (0·1·2개 배출 + 순차 배출 + 하나만 남음), "
              f"양품 소진 {ptrs}/{n_g+1}개 (처음·중간·끝)")
        print("      전수는 --full (느립니다)\n")

    stats, worst = audit(cfg, args.verbose, args.full)

    print(
        f"{stats['total']}케이스 · 경로없음 {stats['nopath']} · "
        f"접촉 {stats['contact']} · 블렌드위반 {stats['blend']} · "
        f"축소마진 {stats['fallback']}"
    )
    print(f"최악 실물 틈: {worst[1]:+.2f}mm  ({worst[0]})")

    failed = stats["nopath"] + stats["contact"] + stats["blend"]
    if failed:
        print(f"\n위반 {failed}건. -v 로 상세를 보세요.")
        return 1
    print("\n위반 없음.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
