#!/usr/bin/env python3
"""실린지 가압 곡선 특성 지표(Metrics) 계산 모듈.

- Break-loose Force Peak: 정지 마찰 극복 시 발생하는 초기 최대 하중
- Glide Force Mean: 등속 활강(Glide) 구간의 평균 마찰력
- Ripple Peak-to-Peak: 활강 구간의 마찰력 변동폭 (코팅 불균일성 지표)
- Max Force: 가압 중 발생한 절대 최대 외력
"""

import statistics
from typing import Dict, List, Optional, Tuple
from m0609_syringe_inspection.contract import S_DISP, S_FORCE


#: 접촉으로 보는 힘 상승폭 [N].
#:
#: 2026-08-26 실기에서 **빈 슬롯**으로 한 번 내려본 결과 자유 하강 구간의 배경
#: 노이즈가 최대 2.05N 이었다. 실제 접촉은 0.2N -> 5.7N 로 튄다. 그 사이를 잡는다.
CONTACT_RISE_N = 3.0
#: 노이즈 스파이크를 거르기 위해 연속으로 유지돼야 하는 샘플 수.
CONTACT_HOLD_SAMPLES = 5


def find_contact_disp(
    samples: List[List[float]],
    rise_n: float = CONTACT_RISE_N,
    hold: int = CONTACT_HOLD_SAMPLES,
) -> Optional[float]:
    """툴이 실린지에 **처음 닿은 변위** [mm]. 끝까지 안 닿으면 None.

    왜 필요한가
    -----------
    `disp` 는 `inspection_node` 에서 `cur_t * press_speed`, 즉 **TCP 하강 거리**다
    (슬롯 상공에서 0). 툴이 플런저에 닿기까지 자유 하강하는 구간이 앞에 붙는데,
    2026-08-26 실기에서 그게 **약 17mm** 였다 (5개 시료 14.0~17.3mm).

    아래 지표 창은 "접촉이 0" 을 전제로 잡혀 있다. 보정하지 않으면 창이 통째로
    허공을 봐서 break-loose·glide 가 0 에 가깝게 나오고, **정상 실린지도
    Code 2 로 떨어진다** (실기에서 확인).
    """
    run = 0
    start_idx = None
    for i, s in enumerate(samples):
        if s[S_FORCE] >= rise_n:
            if run == 0:
                start_idx = i
            run += 1
            if run >= hold:
                return float(samples[start_idx][S_DISP])
        else:
            run = 0
            start_idx = None
    return None


#: 융기 판정에서 **바닥 충돌 직전 상승 램프**를 걷어낼 때 쓰는 여유 [N].
#: 기준선 + 이 값을 넘는 꼬리를 뒤에서부터 잘라낸다. 실측 5개에서 1.0~3.0N 어디로
#: 두어도 결과가 같아 둔감하다.
TAIL_RAMP_MARGIN_N = 2.0

#: 융기를 볼 활강 구간의 시작 (접촉 기준) [mm].
BUMP_REGION_START_MM = 4.0


def bump_prominence(
    samples: List[List[float]],
    contact_disp: Optional[float] = None,
    region_start_mm: float = BUMP_REGION_START_MM,
    tail_margin_n: float = TAIL_RAMP_MARGIN_N,
    min_samples: int = 20,
) -> float:
    """활강 중 힘이 기준선 위로 **융기했다가 다시 내려오는** 최대 폭 [N].

    배럴 중간이 파손·변형되면 플런저가 그 지점을 지날 때만 힘이 튀었다가
    지나고 나면 원래대로 돌아온다. 그 일시적 융기를 재는 값이다.

    끝까지 올라간 채 멈추는 것(이물질에 걸려 제동)이나 전 구간이 높은 것
    (코팅 부족)과 구분된다 — **뒤에서 얼마나 내려왔는지로 높이를 깎기** 때문이다.

    바닥 충돌은 융기가 아니다. 모든 정상품에도 있다. 그래서 기준선 위로 올라간
    채 끝나는 꼬리(=바닥 직전 램프)를 먼저 걷어낸다. 배럴 융기는 그 앞에서
    기준선으로 복귀하므로 걷어내도 살아남는다.

    2026-08-26 실측: 배럴손상 11.93N vs 나머지 최대 2.67N (정상).
    """
    if not samples:
        return 0.0
    if contact_disp is None:
        contact_disp = find_contact_disp(samples) or 0.0

    region = [
        (s[S_DISP] - contact_disp, s[S_FORCE])
        for s in samples
        if s[S_DISP] - contact_disp >= region_start_mm
    ]
    if len(region) < min_samples:
        return 0.0

    baseline = statistics.median(f for _, f in region)

    # 바닥 충돌 직전 상승 램프를 뒤에서부터 걷어낸다
    end = len(region)
    while end > min_samples and region[end - 1][1] > baseline + tail_margin_n:
        end -= 1
    region = region[:end]
    if len(region) < min_samples:
        return 0.0

    # 각 지점의 융기 높이 = 기준선 대비 높이를, **그 뒤로 얼마나 내려왔는지**로 깎는다.
    # 올라간 채 끝나면 뒤쪽 최소값이 높아서 높이가 남지 않는다.
    forces = [f for _, f in region]
    best = 0.0
    min_after = float("inf")
    for i in range(len(forces) - 1, -1, -1):
        if min_after != float("inf"):
            best = max(best, forces[i] - max(baseline, min_after))
        min_after = min(min_after, forces[i])
    return round(best, 3)


def extract_metrics(
    samples: List[List[float]],
    break_loose_disp_range: Tuple[float, float] = (0.2, 4.0),
    glide_disp_range: Tuple[float, float] = (4.0, 40.0),
    contact_rise_n: float = CONTACT_RISE_N,
    contact_hold_samples: int = CONTACT_HOLD_SAMPLES,
    bump_region_start_mm: float = BUMP_REGION_START_MM,
    bump_tail_margin_n: float = TAIL_RAMP_MARGIN_N,
) -> Dict[str, float]:
    """가압 곡선 샘플 시계열로부터 핵심 품질 지표를 산출.

    지표 창(`*_disp_range`)은 **접촉 지점을 원점으로** 적용된다. 자유 하강
    구간의 길이는 티칭 높이와 실린지 길이에 따라 달라지므로, 창을 절대 변위로
    박아두면 재티칭 한 번에 지표가 통째로 어긋난다.

    **여기 있는 기본값은 어디까지나 기본값이다.** 검사 노드는
    `inspection_params.yaml` 의 값을 `judgment.evaluate_inspection(windows=...)`
    로 넘겨 덮어쓴다 — 관리한계와 마찬가지로 yaml 이 단일 원천이다.
    """
    if not samples or len(samples) < 5:
        return {
            "bump_prominence_n": 0.0,
            "break_loose_n": 0.0,
            "glide_mean_n": 0.0,
            "ripple_pp_n": 0.0,
            "max_force_n": 0.0,
            "final_disp_mm": 0.0,
            "contact_disp_mm": 0.0,
            "sample_count": len(samples) if samples else 0,
        }

    # 접촉 지점을 찾아 변위 원점을 옮긴다. 못 찾으면(=아무것도 안 닿았다)
    # 0 으로 두어 지표가 배경값으로 깔리게 한다 — 그래야 NG 로 걸린다.
    contact_disp = find_contact_disp(
        samples, rise_n=contact_rise_n, hold=contact_hold_samples)
    origin = contact_disp if contact_disp is not None else 0.0
    windowed = [s for s in samples if s[S_DISP] >= origin]
    if len(windowed) < 5:
        windowed = samples

    forces = [s[S_FORCE] for s in samples]
    disps = [s[S_DISP] for s in samples]

    max_force_n = max(forces)
    final_disp_mm = disps[-1] if disps else 0.0

    # 1. Break-loose Peak (초기 변위 구간 내 최대 힘)
    bl_min, bl_max = break_loose_disp_range
    bl_forces = [s[S_FORCE] for s in windowed if bl_min <= s[S_DISP] - origin <= bl_max]
    if bl_forces:
        break_loose_n = max(bl_forces)
    else:
        # 구간 샘플이 부족하면 초기 10개 샘플 중 최대치
        break_loose_n = max(forces[:min(10, len(forces))])

    # 2. Glide Mean & Ripple P-P (등속 활강 구간)
    gl_min, gl_max = glide_disp_range
    gl_forces = [s[S_FORCE] for s in windowed if gl_min <= s[S_DISP] - origin <= gl_max]
    if not gl_forces:
        # 활강 구간이 부족하면 전체 중 피크를 제외한 후반부
        gl_forces = forces[min(10, len(forces)):]

    if gl_forces:
        glide_mean_n = sum(gl_forces) / len(gl_forces)
        ripple_pp_n = max(gl_forces) - min(gl_forces)
    else:
        glide_mean_n = break_loose_n
        ripple_pp_n = 0.0

    return {
        "bump_prominence_n": bump_prominence(
            samples,
            contact_disp=origin,
            region_start_mm=bump_region_start_mm,
            tail_margin_n=bump_tail_margin_n,
        ),
        "break_loose_n": round(break_loose_n, 3),
        "glide_mean_n": round(glide_mean_n, 3),
        "ripple_pp_n": round(ripple_pp_n, 3),
        "max_force_n": round(max_force_n, 3),
        "final_disp_mm": round(final_disp_mm, 3),
        "contact_disp_mm": round(contact_disp, 3) if contact_disp is not None else -1.0,
        "sample_count": len(samples),
    }
