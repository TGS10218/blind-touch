#!/usr/bin/env python3
"""판정 로직 — **rclpy 없이 import 된다.**

judgment_node.py 에서 떼어냈다. 그 파일은 맨 위에서 rclpy 를 import 하는데,
판정 자체는 ROS 가 필요 없다. 붙여두면 **ROS 를 소싱하지 않은 환경에서
판정을 아예 못 부른다** — 웹 백엔드의 합성 모드(USE_ROS=0)와 CI 가 정확히
그 환경이다.

    backend/app/node_contract.py 가 이 모듈을 읽어 화면 판정에 쓴다.
    노드와 화면이 같은 함수를 부르게 하려는 것이라, 여기 로직을 고치면
    양쪽이 같이 바뀐다 (그게 의도다).

노드 쪽(JudgmentNode)은 judgment_node.py 에 그대로 있고, 여기서 import 한다.
"""

import random
from typing import Any, Dict, List, Optional, Tuple

from m0609_syringe_inspection import contract, metrics


# 기본 관리한계 (Specification Limits)
#
# **2026-08-26 실기 실측으로 다시 잡은 값이다.** 5개 상태를 각 1개씩 측정했다
# (정상 / 코팅불량 / 결합불량 / 이물질 / 배럴손상, ws_cobot1/data/curve_*.csv).
# 그 전 값은 합성 곡선(플런저 행정 20mm 전제)에 맞춰져 있어서, 실측 곡선
# (TCP 하강 127mm, 접촉까지 자유 하강 약 17mm)에서는 5개 중 1개도 못 맞췄다.
#
#   지표          정상    코팅    결합   이물질    배럴    -> 채택
#   break_loose   8.22   11.28   30.18    6.98    7.16     [3.0, 30.0]
#   glide_mean    9.20   13.69      -     9.54    7.40     [3.0, 11.5]
#   bump          2.67    2.39    0.00    1.29   11.93     < 7.0
#   stop_z      -110.7  -104.5    -6.4   -88.4  -112.0     <= -96.0
#   (참고) max_force 32.12  18.29  30.18  46.92  45.52 — 상태를 못 가른다
#
# ⚠ **상태당 시료 1개다.** 상·하한은 그 하나와 경계 사이를 가른 값이라 개체
# 산포를 반영하지 못한다. 정상품 5~10개를 더 돌려 재조정할 것
# (m0609_force_log_test 의 force_logger 로 곡선을 모은다).
DEFAULT_LIMITS = {
    "z_bottom_threshold": -100.5,  #: 정상 바닥 도달 높이 임계치 (mm)
    "break_loose_min": 3.0,        #: 정지마찰 피크 하한 (N)
    #: 정지마찰 피크 상한 (N) — **제동 임계 force_limit_z(30) 아래에 둔다.**
    #:
    #: 조립 불량은 "30N 으로 눌러도 플런저가 안 밀리는" 개체다. 하강 감시 루프가
    #: 30N 에서 제동하므로 그런 개체의 break_loose 는 **30N + 제동 오버슈트**로
    #: 찍힌다 (실측 30.176N). 15.0 이던 시절에는 15~30N 에서 멈춘 개체까지 조립
    #: 불량으로 걸러졌고, 30.0 으로 올렸더니 이번엔 오버슈트 0.176N 에만 기대는
    #: 상태가 됐다 — 제동이 조금만 덜 튀면 Code 2 가 안 나온다.
    #:
    #: 25.0 은 그 여유를 없앤다. 제동에 걸린 개체는 상한을 확실히 넘고, 반대편
    #: 으로는 코팅 불량(11.28N)까지 13.7N 이 남아 정상품을 끌어들이지 않는다.
    #:
    #: ⚠ 이 값을 force_limit_z 보다 **높이면** 제동이 걸린 개체도 상한을 못 넘어
    #:   Code 2 가 안 나오고, 그다음 규칙인 stop_z 에 걸려 Code 3(폐기)으로 샌다.
    #:   에러 없이 **박스만 갈린다.** test_params_wiring.py 가 막고 있다.
    "break_loose_max": 25.0,
    "glide_mean_min": 3.0,         #: 등속 활강력 하한 (N)
    "glide_mean_max": 11.5,        #: 등속 활강력 상한 (N)
    "ripple_pp_max": 5.0,          #: 등속 리플 P-P 상한 (N)
    #: 배럴 파손 — **활강 중 일시적 융기의 최대 폭** (N).
    #: 배럴 중간이 변형되면 플런저가 그 지점을 지날 때만 힘이 튀었다가 돌아온다.
    "bump_prominence_max": 7.0,
    #: 위험 과하중 **이상값 그물** (N). 제품 기준이 아니다.
    #: 실측 최대는 46.92N(이물질)이었고 5개 중 어느 것도 이 값에 닿지 않았다.
    #: 30N 제동이 이미 걸린 뒤의 오버슈트라, 여기 닿으면 제품이 아니라 제어를 의심할 것.
    "force_damage_limit": 55.0,
}


#: **지표를 자르는 창** — 관리한계와 따로 둔다.
#:
#: 관리한계(`DEFAULT_LIMITS`)가 "얼마를 넘으면 NG 냐" 라면, 이쪽은 "곡선의 어디를
#: 재느냐" 다. 지금까지 `metrics.extract_metrics(samples)` 를 인자 없이 불러서
#: 이 값들만 yaml 에 안 닿았다 — yaml 에 "여기가 단일 원천" 이라고 적어두고
#: 정작 지표 창은 코드에 박혀 있었다.
#:
#: **관리한계와 섞지 않는 이유**: 웹이 `DEFAULT_LIMITS` 를 읽어 화면의 관리한계
#: 패널을 그린다(`backend/app/node_contract.py`). mm 단위 구간창을 그 딕셔너리에
#: 넣으면 N 단위 기준과 같은 표에 섞여 뜬다.
#:
#: ⚠ 창은 **접촉 지점이 원점**이다. 절대 변위가 아니다.
DEFAULT_WINDOWS = {
    #: 접촉으로 보는 힘 상승폭 [N] — **모든 창의 원점을 정하는 값이다.**
    #: 이게 흔들리면 break-loose·glide·융기가 통째로 이동한다.
    "contact_rise_n": 3.0,
    #: 노이즈 스파이크를 거르기 위해 그 상승이 유지돼야 하는 샘플 수.
    "contact_hold_samples": 5,
    #: 정지마찰 피크를 볼 창 [mm] (접촉 기준).
    "break_loose_disp_min": 0.2,
    "break_loose_disp_max": 4.0,
    #: 등속 활강 평균·리플을 볼 창 [mm] (접촉 기준).
    "glide_disp_min": 4.0,
    "glide_disp_max": 40.0,
    #: 융기를 볼 구간의 시작 [mm] (접촉 기준).
    "bump_region_start_mm": 4.0,
    #: 융기 판정에서 바닥 충돌 직전 상승 램프를 걷어낼 여유 [N].
    "bump_tail_margin_n": 2.0,
}


def metric_kwargs(windows: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """`DEFAULT_WINDOWS` 스칼라 키 -> `metrics.extract_metrics` 인자.

    yaml 파라미터는 스칼라만 담을 수 있어서 구간을 `_min`/`_max` 두 키로 쪼갠다.
    되돌리는 자리는 여기 하나뿐이다.
    """
    win = dict(DEFAULT_WINDOWS)
    if windows:
        win.update(windows)
    return {
        "break_loose_disp_range": (
            float(win["break_loose_disp_min"]), float(win["break_loose_disp_max"])),
        "glide_disp_range": (
            float(win["glide_disp_min"]), float(win["glide_disp_max"])),
        "contact_rise_n": float(win["contact_rise_n"]),
        "contact_hold_samples": int(win["contact_hold_samples"]),
        "bump_region_start_mm": float(win["bump_region_start_mm"]),
        "bump_tail_margin_n": float(win["bump_tail_margin_n"]),
    }


def evaluate_inspection(
    samples: List[List[float]],
    stop_z: Optional[float],
    limits: Optional[Dict[str, float]] = None,
    mock_random: bool = False,
    windows: Optional[Dict[str, float]] = None,
) -> Tuple[int, str, Dict[str, float], str]:
    """샘플 곡선과 최종 Z좌표를 분석하여 5대 판정 코드 산출.

    Args:
        samples: 가압 샘플 시계열 [[t, disp, force], ...]
        stop_z: 최종 Z 정지 변위 (mm). **None 이면 측정 실패**이며 Code 3 로 분류된다
        limits: 관리한계 딕셔너리
        windows: 지표 창 딕셔너리 (`DEFAULT_WINDOWS` 키). 곡선의 **어디를**
            재는지를 정한다 — 관리한계가 "얼마를 넘으면 NG" 라면 이쪽은
            "어디를 보고 재는가" 다
        mock_random: True일 경우 5대 판정 코드 중 랜덤 결과 도출 (테스트용)

    Returns:
        (code, verdict, metrics_data, message)
    """
    lim = dict(DEFAULT_LIMITS)
    if limits:
        lim.update(limits)

    # ── [테스트 모드] 랜덤 판정 결과 도출 ──
    if mock_random:
        # 5대 코드 중 하나를 확률 가중치로 랜덤 선택 (OK: 40%, Recycle: 30%, Discard: 30%)
        chosen_code = random.choices(
            [
                contract.CODE_OK,
                contract.CODE_RECYCLE_COATING,
                contract.CODE_RECYCLE_PEAK,
                contract.CODE_DISCARD_FOREIGN,
                contract.CODE_DISCARD_DAMAGE,
            ],
            weights=[40, 15, 15, 15, 15],
            k=1,
        )[0]

        verdict = contract.CODE_NAMES[chosen_code]

        # 코드별 현실적인 가상 지표 데이터 생성
        if chosen_code == contract.CODE_OK:
            mock_met = {
                "break_loose_n": round(random.uniform(3.0, 6.0), 3),
                "glide_mean_n": round(random.uniform(2.0, 3.5), 3),
                "ripple_pp_n": round(random.uniform(0.2, 0.8), 3),
                "max_force_n": 30.5,
                "final_disp_mm": 20.0,
            }
            msg = "[랜덤 테스트] 전 구간 정상 마찰력 (양품 OK)"
        elif chosen_code == contract.CODE_RECYCLE_COATING:
            mock_met = {
                "break_loose_n": round(random.uniform(3.0, 6.0), 3),
                "glide_mean_n": round(random.uniform(6.0, 7.5), 3),
                "ripple_pp_n": round(random.uniform(2.5, 4.0), 3),
                "max_force_n": 30.5,
                "final_disp_mm": 20.0,
            }
            msg = "[랜덤 테스트] 실리콘 코팅 부족/불균일 (재활용 NG)"
        elif chosen_code == contract.CODE_RECYCLE_PEAK:
            mock_met = {
                # 30N 제동에 걸린 개체의 값이어야 한다. 10~13N 이던 값은
                # 새 상한(30.0) 아래라, 화면에 "Code 2 인데 기준 안" 인
                # 모순된 지표가 뜬다.
                "break_loose_n": round(random.uniform(30.5, 33.0), 3),
                "glide_mean_n": round(random.uniform(2.0, 3.5), 3),
                "ripple_pp_n": round(random.uniform(0.3, 1.0), 3),
                "max_force_n": 30.5,
                "final_disp_mm": 20.0,
            }
            msg = "[랜덤 테스트] 초기 정지마찰 피크 이상 (재활용 NG)"
        elif chosen_code == contract.CODE_DISCARD_FOREIGN:
            mock_met = {
                "break_loose_n": round(random.uniform(3.0, 6.0), 3),
                "glide_mean_n": round(random.uniform(2.0, 3.5), 3),
                "ripple_pp_n": round(random.uniform(0.3, 1.0), 3),
                "max_force_n": 30.5,
                "final_disp_mm": 11.5,
            }
            msg = "[랜덤 테스트] 내부 이물질 혼입/조기 정지 (폐기 NG)"
        else:  # CODE_DISCARD_DAMAGE
            mock_met = {
                "break_loose_n": round(random.uniform(3.0, 6.0), 3),
                "glide_mean_n": round(random.uniform(4.0, 6.0), 3),
                "ripple_pp_n": round(random.uniform(1.0, 2.5), 3),
                "max_force_n": round(random.uniform(35.0, 42.0), 3),
                "final_disp_mm": 16.0,
            }
            msg = "[랜덤 테스트] 배럴 크랙/위험 과하중 (폐기 NG)"

        return (chosen_code, verdict, mock_met, msg)

    # ── [실제 룰 베이스 판정 모드] ──
    met = metrics.extract_metrics(samples, **metric_kwargs(windows))
    break_loose = met["break_loose_n"]
    glide_mean = met["glide_mean_n"]
    ripple_pp = met["ripple_pp_n"]
    max_force = met["max_force_n"]
    bump_prominence = met["bump_prominence_n"]

    # ── 판정 순서 ──────────────────────────────────────────────────
    # **순서가 결과를 가른다.** 2026-08-26 실측에서 이물질의 max_force(46.92N)가
    # 배럴손상(45.52N)보다 컸다. 과하중을 먼저 보면 이물질이 Code 4 가 되고,
    # 조기 정지를 먼저 보면 결합불량(stop_z -6.4mm)이 Code 3 이 된다.
    # 그래서 **먼저 일어난 사건** 순으로 본다:
    #   접촉 직후 피크 -> 도달 깊이 -> 활강 중 융기 -> 활강 구간 평균
    #
    # 안전은 이 순서와 무관하다. 30N 제동(force_limit_z)은 노드의 하강 감시
    # 루프가 이미 걸었고, 여기는 그 뒤에 **처분을 정할 뿐**이다.

    # 0. 빈 슬롯 (Code 5) — **모든 규칙보다 먼저 본다.**
    #    아무것도 안 닿았다면 잴 것이 없다. 아래 규칙은 전부 "실린지가 있다" 를
    #    전제로 지표를 해석하므로, 부재를 먼저 걸러내지 않으면 0 에 가까운
    #    지표가 하한에 걸려 **조립 불량(Code 2)** 으로 둔갑한다. 그러면 배출이
    #    허공을 집으러 내려가고, 강제 조립이 빈 슬롯 바닥을 45N 으로 누른다.
    #
    #    판별은 `metrics.find_contact_disp` 가 접촉을 못 찾았다는 것 하나다
    #    (contact_rise_n 을 연속 contact_hold_samples 만큼 넘긴 적이 없다).
    #    실측 5개는 전부 14.0~17.3mm 에서 접촉이 잡혔다 — 있는 개체가 여기
    #    걸릴 여지는 없다. 못 찾으면 -1.0 이 들어온다 (샘플 자체가 모자라면
    #    0.0 이라 여기 안 걸린다 — 그건 부재가 아니라 곡선 수집 실패다).
    if met["contact_disp_mm"] < 0.0:
        return (
            contract.CODE_EMPTY,
            contract.CODE_NAMES[contract.CODE_EMPTY],
            met,
            f"빈 슬롯 — 하강 내내 접촉이 없었습니다 "
            f"(최대 외력 {max_force:.2f}N, 접촉 기준 {metric_kwargs(windows)['contact_rise_n']:.1f}N)",
        )

    # 1. 정지 마찰 피크 결함 (Code 2)
    #    닿자마자 과대한 힘 = 플런저가 아예 안 밀린다 (결합 불량).
    if break_loose < lim["break_loose_min"] or break_loose > lim["break_loose_max"]:
        return (
            contract.CODE_RECYCLE_PEAK,
            contract.CODE_NAMES[contract.CODE_RECYCLE_PEAK],
            met,
            f"초기 피크 이상 (break_loose={break_loose:.2f}N, 기준: [{lim['break_loose_min']}, {lim['break_loose_max']}])",
        )

    # 2-0. 정지 Z 를 아예 못 쟀을 때 (Code 3 — fail-safe)
    #      None 은 "측정 실패" 다. 숫자로 때우면 그 숫자가 정상 범위에 들어가는
    #      순간 걸린 개체가 양품으로 나간다. 바닥 도달을 확인하지 못했으므로
    #      폐기 쪽으로 보낸다 — 양품 트레이에 넣는 것보다 안전하다.
    if stop_z is None:
        return (
            contract.CODE_DISCARD_FOREIGN,
            contract.CODE_NAMES[contract.CODE_DISCARD_FOREIGN],
            met,
            "정지 Z 측정 실패 (posx 조회 실패) — 바닥 도달을 확인할 수 없어 폐기로 분류합니다",
        )

    # 2. 조기 정지 및 이물질 결함 (Code 3)
    #    피크는 정상인데 바닥까지 못 갔다 = 가는 길에 뭔가 걸렸다.
    if stop_z > lim["z_bottom_threshold"]:
        return (
            contract.CODE_DISCARD_FOREIGN,
            contract.CODE_NAMES[contract.CODE_DISCARD_FOREIGN],
            met,
            f"조기 정지 감지 (stop_z={stop_z:.2f}mm > {lim['z_bottom_threshold']:.2f}mm)",
        )

    # 3. 배럴 파손 (Code 4)
    #    **활강 중 힘이 튀었다가 원래대로 돌아왔다** = 배럴 중간이 변형돼 있어
    #    플런저가 그 지점을 지날 때만 걸린 것이다.
    #
    #    예전에는 max_force 로 봤는데 그건 **바닥 충돌**이라 정상품에도 있다.
    #    실측에서 정상 32.12N · 배럴 45.52N 이었지만 이물질이 46.92N 으로 더 컸다 —
    #    같은 축 위의 값이라 애초에 못 가른다. 융기는 11.93 vs 2.67N 로 갈린다.
    if bump_prominence >= lim["bump_prominence_max"]:
        return (
            contract.CODE_DISCARD_DAMAGE,
            contract.CODE_NAMES[contract.CODE_DISCARD_DAMAGE],
            met,
            f"배럴 변형 의심 — 활강 중 일시적 힘 융기 "
            f"(bump={bump_prominence:.2f}N >= {lim['bump_prominence_max']:.2f}N)",
        )

    # 3-1. 관측 범위 밖 과하중 (Code 4, 이상값 그물)
    #      제품 기준이 아니다. 여기 닿으면 제어나 티칭을 먼저 의심할 것.
    if max_force >= lim["force_damage_limit"]:
        return (
            contract.CODE_DISCARD_DAMAGE,
            contract.CODE_NAMES[contract.CODE_DISCARD_DAMAGE],
            met,
            f"관측 범위 밖 과하중 (max_force={max_force:.2f}N >= {lim['force_damage_limit']:.2f}N)"
            " — 제어·티칭 확인 필요",
        )

    # 4. 코팅 부족 및 활강 저항/리플 결함 (Code 1)
    if (
        glide_mean < lim["glide_mean_min"]
        or glide_mean > lim["glide_mean_max"]
        or ripple_pp > lim["ripple_pp_max"]
    ):
        reasons = []
        if glide_mean < lim["glide_mean_min"] or glide_mean > lim["glide_mean_max"]:
            reasons.append(f"활강력={glide_mean:.2f}N (기준: [{lim['glide_mean_min']}, {lim['glide_mean_max']}])")
        if ripple_pp > lim["ripple_pp_max"]:
            reasons.append(f"리플={ripple_pp:.2f}N (기준: <={lim['ripple_pp_max']})")

        return (
            contract.CODE_RECYCLE_COATING,
            contract.CODE_NAMES[contract.CODE_RECYCLE_COATING],
            met,
            f"코팅/활강 불량 ({', '.join(reasons)})",
        )

    # 5. 양품 (Code 0)
    return (
        contract.CODE_OK,
        contract.CODE_NAMES[contract.CODE_OK],
        met,
        "전 구간 정상 (양품)",
    )


