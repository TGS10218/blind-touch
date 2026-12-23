#!/usr/bin/env python3
"""**실기 실측 곡선**으로 판정을 검증한다 — 관리한계의 근거이자 회귀 방지선.

`test_synthetic_scenarios.py` 는 우리가 만든 합성 곡선을 본다. 그건 판정 기준을
바꾸면 같이 바꿀 수 있어서, **둘 다 맞는데 실물만 틀린 상태**를 못 잡는다.
실제로 그랬다 — 합성 곡선(플런저 행정 20mm 전제)은 통과하는데 실측 곡선
(TCP 하강 127mm, 접촉까지 자유 하강 17mm)은 5개 중 0개를 맞췄다.

여기 곡선은 2026-08-26 실기에서 **상태를 알고** 측정한 것이다
(1행 1열 슬롯, m0609_force_log_test 의 force_logger).
관리한계를 조정하면 이 테스트가 먼저 깨져야 한다.

⚠ 상태당 시료 1개다. 개체 산포는 반영돼 있지 않다.
"""

import glob
import os

import pytest

from m0609_syringe_inspection import contract
from m0609_syringe_inspection.judgment import DEFAULT_LIMITS, evaluate_inspection


MEASURED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "measured")

EXPECTED = {
    "code0_ok": (contract.CODE_OK, "정상"),
    "code1_recycle_coating": (contract.CODE_RECYCLE_COATING, "코팅 불량"),
    "code2_recycle_peak": (contract.CODE_RECYCLE_PEAK, "결합 불량"),
    "code3_discard_foreign": (contract.CODE_DISCARD_FOREIGN, "이물질"),
    "code4_discard_damage": (contract.CODE_DISCARD_DAMAGE, "배럴 손상"),
}


def _measured_files():
    return sorted(glob.glob(os.path.join(MEASURED_DIR, "*.csv")))


def test_all_five_states_were_captured():
    assert len(_measured_files()) == len(EXPECTED), "실측 곡선이 5개여야 한다"


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_measured_curve_is_classified_correctly(key):
    """상태를 알고 측정한 곡선이 그 상태로 판정돼야 한다."""
    matches = [f for f in _measured_files() if key in os.path.basename(f)]
    assert len(matches) == 1, f"{key} 곡선을 못 찾았다"

    samples, meta = contract.read_csv(matches[0])
    stop_z = float(meta["stop_z_mm"])          # 하강 시작점 대비 상대 변위
    code, verdict, met, msg = evaluate_inspection(samples, stop_z, DEFAULT_LIMITS)

    expected_code, label = EXPECTED[key]
    assert code == expected_code, (
        f"{label}: 기대 Code {expected_code}({contract.CODE_NAMES[expected_code]}) != "
        f"판정 Code {code}({verdict}) — {msg}\n"
        f"  지표: break_loose={met['break_loose_n']:.2f} glide={met['glide_mean_n']:.2f} "
        f"ripple={met['ripple_pp_n']:.2f} max={met['max_force_n']:.2f} "
        f"contact={met['contact_disp_mm']:.1f}mm stop_z={stop_z:.1f}mm"
    )


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_measured_curves_have_a_free_air_lead_in(key):
    """실측 disp 는 TCP 하강 거리라 접촉 전 자유 하강 구간이 앞에 붙는다.

    이게 지표 창 보정(metrics.find_contact_disp)이 필요한 이유다. 접촉이
    disp 0 이라면 보정이 필요 없고, 이 테스트도 의미가 없다.
    """
    from m0609_syringe_inspection import metrics

    matches = [f for f in _measured_files() if key in os.path.basename(f)]
    samples, _ = contract.read_csv(matches[0])
    contact = metrics.find_contact_disp(samples)

    assert contact is not None, "접촉을 못 찾았다"
    assert 10.0 <= contact <= 25.0, f"실기 5개 시료는 14.0~17.3mm 였다 (측정 {contact:.1f}mm)"


def test_uncorrected_windows_would_misclassify_the_good_syringe():
    """회귀 방지 — 접촉 보정을 끄면 정상품이 정상으로 안 나온다.

    보정을 빼는 변경이 들어오면 여기서 걸린다.
    """
    from m0609_syringe_inspection import metrics

    f = [x for x in _measured_files() if "code0_ok" in os.path.basename(x)][0]
    samples, meta = contract.read_csv(f)

    corrected = metrics.extract_metrics(samples)
    uncorrected = metrics.extract_metrics(samples, contact_rise_n=1e9)

    assert corrected["break_loose_n"] > 5.0, "보정하면 실제 가압력이 잡혀야 한다"
    assert uncorrected["break_loose_n"] < 1.0, "보정을 끄면 창이 허공을 본다"


# ── 배럴 손상은 "융기했다가 복귀" 다 ──────────────────────────────────
#
# 한때 max_force 로 판정했는데 그건 **바닥 충돌**이라 정상품에도 있다.
# 실측에서 이물질(46.92N)이 배럴손상(45.52N)보다 커서, 같은 축에서는 애초에
# 못 가른다. 아래 테스트가 그 사실과 올바른 신호를 같이 못 박는다.

def _load(key):
    f = [x for x in _measured_files() if key in os.path.basename(x)][0]
    return contract.read_csv(f)


def test_max_force_cannot_separate_damage_from_foreign():
    """회귀 방지 — max_force 로 되돌리면 안 되는 이유를 데이터로 남긴다."""
    from m0609_syringe_inspection import metrics

    damage, _ = _load("code4_discard_damage")
    foreign, _ = _load("code3_discard_foreign")

    m_damage = metrics.extract_metrics(damage)["max_force_n"]
    m_foreign = metrics.extract_metrics(foreign)["max_force_n"]

    assert m_foreign > m_damage, (
        f"이물질({m_foreign:.2f}N)이 배럴손상({m_damage:.2f}N)보다 컸다 — "
        "max_force 로는 둘을 가를 수 없다"
    )


def test_bump_prominence_separates_barrel_damage():
    """융기 폭은 배럴손상만 크게 나와야 한다."""
    from m0609_syringe_inspection import metrics

    bumps = {}
    for key in EXPECTED:
        samples, _ = _load(key)
        bumps[key] = metrics.extract_metrics(samples)["bump_prominence_n"]

    damage = bumps["code4_discard_damage"]
    others = {k: v for k, v in bumps.items() if k != "code4_discard_damage"}

    assert damage >= DEFAULT_LIMITS["bump_prominence_max"], f"융기가 기준 미달: {bumps}"
    assert all(v < DEFAULT_LIMITS["bump_prominence_max"] for v in others.values()), (
        f"배럴손상 아닌 것이 융기 기준을 넘었다: {others}"
    )
    assert damage > max(others.values()) * 2, f"분리 여유가 부족하다: {bumps}"


def test_barrel_damage_force_returns_to_baseline():
    """융기의 정의 — 올라갔다가 **원래대로 돌아온다.**

    끝까지 올라간 채 멈추는 것(이물질)과 구분되는 지점이다.
    """
    import statistics

    from m0609_syringe_inspection import metrics

    samples, _ = _load("code4_discard_damage")
    contact = metrics.find_contact_disp(samples)
    region = [(s[contract.S_DISP] - contact, s[contract.S_FORCE])
              for s in samples if s[contract.S_DISP] - contact >= 4.0]
    baseline = statistics.median(f for _, f in region)

    # 바닥 충돌 램프를 걷어낸다 — 그게 곡선의 전역 최대라 안 걷어내면
    # 그걸 융기로 착각한다 (bump_prominence 가 같은 이유로 같은 일을 한다).
    end = len(region)
    while end > 20 and region[end - 1][1] > baseline + metrics.TAIL_RAMP_MARGIN_N:
        end -= 1
    region = region[:end]

    peak_d, peak_f = max(region, key=lambda x: x[1])
    after = [f for d, f in region if d > peak_d]

    assert peak_f > baseline + 5.0, f"융기가 있어야 한다 (peak {peak_f:.2f} vs 기준선 {baseline:.2f})"
    assert after, "융기 뒤에 데이터가 남아 있어야 한다"
    assert min(after) < baseline + 2.0, (
        f"융기 뒤에 기준선으로 돌아와야 한다 (복귀 최저 {min(after):.2f} vs 기준선 {baseline:.2f})"
    )
    # 이물질은 올라간 채 멈춘다 — 같은 검사를 통과하면 안 된다
    foreign, _ = _load("code3_discard_foreign")
    assert metrics.extract_metrics(foreign)["bump_prominence_n"] < 3.0


def test_overload_net_never_fired_on_the_measured_curves():
    """force_damage_limit 은 이상값 그물이다 — 실측 5개 중 어느 것도 닿지 않는다.

    닿기 시작하면 제품이 아니라 제어·티칭을 의심해야 한다는 뜻이므로,
    조용히 낮아지지 않게 잠가둔다.
    """
    from m0609_syringe_inspection import metrics

    for key in EXPECTED:
        samples, _ = _load(key)
        max_force = metrics.extract_metrics(samples)["max_force_n"]
        assert max_force < DEFAULT_LIMITS["force_damage_limit"], (
            f"{key}: max_force {max_force:.2f}N 가 이상값 그물"
            f"({DEFAULT_LIMITS['force_damage_limit']:.1f}N)에 닿았다"
        )


# ── 정지마찰 상한을 제동 임계(30N)에 맞춘 근거 ────────────────────────
#
# 조립 불량은 "30N 으로 눌러도 플런저가 안 밀리는" 개체다. 하강 감시 루프가
# 30N 에서 제동하니, 그 개체의 break_loose 는 **30N + 오버슈트**로만 찍힌다.
# 아래 두 테스트가 그 사실과, 상한을 잘못 올렸을 때 어디로 새는지를 못 박는다.

def test_조립불량_피크는_제동_임계_위에서_찍힌다():
    """실측 30.176N = 제동 30.0N + 오버슈트 0.176N.

    상한 30.0 은 이 오버슈트에만 기대고 있다. 실기에서 이 여유가 줄면
    상한을 29.0 처럼 내릴 것 — 코팅 불량(11.28N)까지는 한참 남아 있다.
    """
    from m0609_syringe_inspection import metrics

    samples, _ = _load("code2_recycle_peak")
    break_loose = metrics.extract_metrics(samples)["break_loose_n"]

    assert break_loose >= 30.0, "제동이 걸렸다면 피크는 제동 임계 이상이어야 한다"
    assert break_loose > DEFAULT_LIMITS["break_loose_max"], (
        f"조립 불량 피크 {break_loose:.3f}N 가 상한 "
        f"{DEFAULT_LIMITS['break_loose_max']}N 을 못 넘는다 — Code 2 가 안 나온다"
    )


def test_상한을_제동_임계_위로_올리면_조립불량이_폐기로_샌다():
    """회귀 방지 — 상한을 올리는 변경이 들어오면 무슨 일이 나는지 데이터로 남긴다.

    Code 2 가 안 나오면 그냥 OK 가 되는 게 아니다. 다음 규칙인 stop_z
    (-6.43mm > -96.0mm)에 걸려 **Code 3(폐기 박스)** 으로 간다. 재활용될
    실린지가 조용히 버려지고, 강제 조립도 돌지 않는다.
    """
    samples, meta = _load("code2_recycle_peak")
    loose = dict(DEFAULT_LIMITS)
    loose["break_loose_max"] = 35.0

    code, _verdict, _met, msg = evaluate_inspection(samples, float(meta["stop_z_mm"]), loose)

    assert code == contract.CODE_DISCARD_FOREIGN, (
        f"상한을 35N 으로 올리면 폐기로 새야 한다 (실제 Code {code}: {msg})"
    )
