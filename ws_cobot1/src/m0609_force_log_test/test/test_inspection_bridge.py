#!/usr/bin/env python3
"""inspection_bridge — 판정에 넣는 입력이 검사 노드와 같은지 지키는 테스트.

**여기서 잡는 것은 "판정 함수가 맞나" 가 아니라 "판정에 넣는 값이 맞나" 다.**
판정 함수는 m0609_syringe_inspection 것을 그대로 부르므로 이미 그쪽 테스트가
지킨다. 갈리는 곳은 항상 입력이었다 — stop_z 의 좌표계, disp 의 원점, tare 기준.
"""

import os
import sys

import pytest

from m0609_force_log_test import inspection_bridge as bridge
from m0609_syringe_inspection import contract, curves, metrics
from m0609_syringe_inspection.judgment import DEFAULT_LIMITS, evaluate_inspection


# ── 곡선 픽스처 ─────────────────────────────────────────────────────
# 곡선 모델을 여기 또 적지 않는다. 손으로 적으면 판정 기준이 바뀔 때 이 테스트만
# 옛 모양으로 남아서, 실제로는 오분류되는데 테스트는 초록이 된다 (그렇게 됐었다).
def make_curve(code=None, n=None):
    """정상 실린지 곡선 — 검사 패키지의 공용 생성기를 그대로 쓴다."""
    samples, _stop_z = curves.generate_synthetic_curve(
        contract.CODE_OK if code is None else code)
    return samples[:n] if n else samples


def curve_stop_z(code=contract.CODE_OK):
    return curves.generate_synthetic_curve(code)[1]


# ── 1. stop_z 좌표계 ────────────────────────────────────────────────
def test_relative_stop_z_matches_node_formula():
    """inspection_node 의 `stop_z = stop_z_abs - approach_pose[2]` 와 같아야 한다."""
    assert bridge.relative_stop_z(202.5, 315.5) == pytest.approx(-113.0)
    assert bridge.relative_stop_z(315.5, 315.5) == pytest.approx(0.0)


def test_absolute_stop_z_would_always_fail_the_z_gate():
    """회귀 방지 — 절대 Z 를 그대로 넣으면 **항상** Code 3 이 된다.

    ae2746a 가 정확히 이 상태였다. 이 테스트는 "그 버그가 실제로 그런 증상을
    낸다" 를 못 박아, 나중에 누가 다시 절대값을 넣으면 의미를 알 수 있게 한다.
    """
    samples = make_curve()
    # 정상 곡선의 실측 정지 변위(-110.7mm)를 절대 Z 로 되돌린 값
    start_z_abs = 315.5
    stop_z_abs = start_z_abs + curve_stop_z()

    bad_code, _, _, bad_msg = evaluate_inspection(
        samples=samples, stop_z=stop_z_abs, limits=DEFAULT_LIMITS
    )
    assert bad_code == contract.CODE_DISCARD_FOREIGN
    assert "조기 정지" in bad_msg

    good_code, _, _, _ = evaluate_inspection(
        samples=samples,
        stop_z=bridge.relative_stop_z(stop_z_abs, start_z_abs),
        limits=DEFAULT_LIMITS,
    )
    assert good_code == contract.CODE_OK


def test_judge_uses_relative_stop_z_end_to_end():
    start_z, stop_z = 315.5, 315.5 + curve_stop_z()
    result = bridge.judge(make_curve(), bridge.relative_stop_z(stop_z, start_z))
    assert result is not None
    assert result[0] == contract.CODE_OK


# ── 2. 관리한계 SSOT ────────────────────────────────────────────────
def test_limits_come_from_inspection_params_yaml():
    """관리한계 사본을 만들지 않는다 — 키 집합이 judgment.DEFAULT_LIMITS 와 같아야."""
    assert bridge.HAVE_JUDGMENT
    assert set(bridge.INSPECTION_LIMITS) == set(DEFAULT_LIMITS)


def test_limits_match_the_yaml_file():
    """inspection_params.yaml 을 튜닝하면 이 도구의 판정도 같이 움직여야 한다."""
    params = bridge.YAML_PARAMS
    assert params, "inspection_params.yaml 을 못 읽었다"
    for key in DEFAULT_LIMITS:
        if key in params:
            assert bridge.INSPECTION_LIMITS[key] == pytest.approx(float(params[key])), key


def test_motion_params_match_the_yaml_file():
    """press_speed / force_limit_z / force_stale_s 가 노드와 같은 값이어야 한다.

    press_speed 가 다르면 disp 축의 눈금이 달라져 metrics 의 지표 창이
    스트로크의 다른 구간을 본다.
    """
    params = bridge.YAML_PARAMS
    assert bridge.PRESS_SPEED == pytest.approx(float(params["press_speed"]))
    assert bridge.FORCE_LIMIT_Z_N == pytest.approx(float(params["force_limit_z"]))
    assert bridge.FORCE_STALE_S == pytest.approx(float(params["force_stale_s"]))


def test_no_duplicate_limits_table_in_source():
    """관리한계 사본이 소스에 다시 생기지 않게 막는다 (CLAUDE.md §2).

    전에는 force_publisher_logger.py 와 force_plotter.py 가 DEFAULT_LIMITS 를
    각자 하드코딩한 fallback 으로 들고 있었다.
    """
    pkg_dir = os.path.dirname(bridge.__file__)
    for name in ("force_publisher_logger.py", "force_plotter.py", "inspection_bridge.py"):
        text = open(os.path.join(pkg_dir, name), encoding="utf-8").read()
        assert "z_bottom_threshold\":" not in text, f"{name} 에 관리한계 사본이 있다"
        assert "'z_bottom_threshold':" not in text, f"{name} 에 관리한계 사본이 있다"


# ── 3. 곡선 CSV — replay_node 와 같은 포맷 ────────────────────────────
def test_curve_csv_roundtrips_through_contract(tmp_path):
    """저장한 곡선을 contract.read_csv 가 그대로 읽어야 replay_node 로 재생된다."""
    samples = make_curve(n=50)
    path = str(tmp_path / "curve_test.csv")
    meta = {"stop_z_mm": -113.0, "press_speed_mms": 20.0, "aborted_stale": 0}

    assert bridge.save_curve_csv(path, samples, meta)
    loaded, loaded_meta = bridge.load_curve_csv(path)

    assert len(loaded) == len(samples)
    assert loaded_meta["stop_z_mm"] == "-113.0"
    for got, want in zip(loaded, samples):
        assert got[contract.S_T] == pytest.approx(want[contract.S_T], abs=1e-4)
        assert got[contract.S_DISP] == pytest.approx(want[contract.S_DISP], abs=1e-4)
        assert got[contract.S_FORCE] == pytest.approx(want[contract.S_FORCE], abs=1e-4)


def test_curve_csv_judges_identically_after_roundtrip(tmp_path):
    """CSV 를 거쳐도 판정이 바뀌면 안 된다 (오프라인 재판정의 전제)."""
    samples = make_curve()
    stop_z = curve_stop_z()
    path = str(tmp_path / "curve_rt.csv")
    bridge.save_curve_csv(path, samples, {"stop_z_mm": stop_z})

    loaded, meta = bridge.load_curve_csv(path)
    assert bridge.judge(loaded, float(meta["stop_z_mm"]))[0] == bridge.judge(samples, stop_z)[0]


def test_curve_path_pairs_with_the_force_csv():
    got = bridge.curve_path_for("/data/tool_force_DR_TOOL_20260826_101112_run03.csv")
    assert got == "/data/curve_DR_TOOL_20260826_101112_run03.csv"
    # tool_force_ 접두어가 아니어도 같은 디렉터리에 짝을 만든다
    assert bridge.curve_path_for("/data/other.csv") == "/data/curve_other.csv"


# ── 4. pack — 컬럼 순서를 contract 에 맡긴다 ──────────────────────────
def test_pack_matches_contract_column_order():
    assert bridge.pack(1.5, 30.0, 4.25) == contract.pack_sample(1.5, 30.0, 4.25)
    s = bridge.pack(1.5, 30.0, 4.25)
    assert s[contract.S_T] == 1.5 and s[contract.S_DISP] == 30.0 and s[contract.S_FORCE] == 4.25


# ── 5. 판정 불가 상황에서 추측하지 않는다 ─────────────────────────────
def test_judge_returns_none_on_empty_samples():
    assert bridge.judge([], -113.0) is None


def test_format_verdict_labels_stop_z_as_relative():
    """출력이 stop_z 를 절대값처럼 보이게 하면 다음 사람이 또 헷갈린다."""
    result = bridge.judge(make_curve(), -113.0)
    text = bridge.format_verdict(result, -113.0)
    assert "상대값" in text
    assert "-113.00 mm" in text


# ── 6. 검사 슬롯 좌표 (poses.yaml SSOT) ───────────────────────────────
def test_slot_zero_is_row1_col1_at_the_tray_origin():
    """0 번 슬롯은 1행 1열이고, 그건 트레이 원점 그대로다."""
    origin = bridge.POSES_YAML["inspect_tray"]["origin_pose"]
    assert bridge.inspect_slot_pose(0) == pytest.approx(origin)
    assert bridge.describe_slot(0) == "1행 1열"


def test_slot_indexing_is_row_major():
    cfg = bridge.POSES_YAML["inspect_tray"]
    dx, dy, cols = cfg["dx"], cfg["dy"], cfg["cols"]
    origin = cfg["origin_pose"]

    assert bridge.describe_slot(cols - 1) == f"1행 {cols}열"
    assert bridge.describe_slot(cols) == "2행 1열"
    # 1행 2열은 X 로 dx 만큼, 2행 1열은 Y 로 dy 만큼
    assert bridge.inspect_slot_pose(1)[0] == pytest.approx(origin[0] + dx)
    assert bridge.inspect_slot_pose(cols)[1] == pytest.approx(origin[1] + dy)


def test_slot_pose_z_matches_the_node_approach_height():
    """하강 시작 높이가 노드와 같아야 metrics 의 지표 창이 같은 구간을 본다."""
    cfg = bridge.POSES_YAML["inspect_tray"]
    assert bridge.inspect_slot_pose(0)[2] == pytest.approx(cfg["origin_pose"][2])


def test_out_of_range_slot_returns_none():
    """범위 밖 슬롯에 로봇을 보내지 않는다 — 추측하지 말고 None."""
    cfg = bridge.POSES_YAML["inspect_tray"]
    last = cfg["rows"] * cfg["cols"] - 1
    assert bridge.inspect_slot_pose(last) is not None
    assert bridge.inspect_slot_pose(last + 1) is None
    assert bridge.inspect_slot_pose(-1) is None


def test_poses_yaml_is_the_inspection_packages_file():
    assert bridge.POSES_YAML, "poses.yaml 을 못 읽었다"
    assert bridge.describe_poses_source().endswith("poses.yaml")
    assert "m0609_syringe_inspection" in bridge.describe_poses_source()


# ── 7. 지표 창 진단 ───────────────────────────────────────────────────
def make_real_axis_curve(contact_mm=90.0, total_mm=113.0, press_speed=20.0):
    """실측 곡선 — disp 가 **TCP 하강 거리**라 접촉 전 자유 하강이 앞에 붙는다.

    힘 크기는 2026-08-26 실기 run02(정상 실린지)에서 가져왔다:
    자유 하강 0.2N -> 접촉 즉시 7.3N 피크 -> 활강 6.2N.
    """
    samples = []
    n = int(total_mm / press_speed / 0.01)
    for i in range(n):
        t = i * 0.01
        disp = t * press_speed
        if disp < contact_mm:
            force = 0.2
        else:
            p = disp - contact_mm
            force = 7.3 if p <= 4.0 else 6.2
        samples.append(contract.pack_sample(t, disp, force))
    return samples


def test_metric_windows_are_read_not_copied():
    """창 값을 사본으로 들고 있으면 metrics 를 고쳐도 진단이 안 따라온다."""
    import inspect as _inspect
    from m0609_syringe_inspection import metrics
    params = _inspect.signature(metrics.extract_metrics).parameters
    w = bridge.metric_windows()
    assert w["break_loose"] == tuple(params["break_loose_disp_range"].default)
    assert w["glide"] == tuple(params["glide_disp_range"].default)


def test_contact_disp_finds_where_force_rises():
    assert bridge.contact_disp_mm(make_real_axis_curve(contact_mm=90.0)) == pytest.approx(90.0)
    # 접촉이 처음부터인 곡선(기준 곡선 모양)은 창 안에서 잡혀야 한다
    assert bridge.contact_disp_mm(make_curve()) < bridge.metric_windows()["glide"][1]


def test_reference_curves_are_not_flagged():
    """sample_data 의 기준 곡선 5개는 접촉이 disp 0 이라 경고가 없어야 한다.

    합성 픽스처가 아니라 레포에 든 실제 기준 곡선으로 임계를 검증한다.
    """
    import glob, os
    files = glob.glob(os.path.join(
        os.path.dirname(os.path.dirname(bridge.__file__)),
        "..", "m0609_syringe_inspection", "m0609_syringe_inspection",
        "sample_data", "*.csv"))
    assert len(files) == 5, f"기준 곡선을 못 찾았다: {files}"
    gap = curves.CONTACT_GAP_MM
    for f in files:
        samples, _ = contract.read_csv(f)
        # 기준 곡선도 실측과 같이 자유 하강 구간을 앞에 갖는다
        assert bridge.contact_disp_mm(samples) == pytest.approx(gap, abs=0.5), f
        # 창(활강 상한 40mm)이 접촉(17mm) 뒤를 덮으므로 경고는 없어야 한다
        assert bridge.diagnose_metric_windows(samples) is None, f


def test_contact_disp_ignores_a_single_noise_spike():
    samples = make_real_axis_curve(contact_mm=90.0)
    samples[10] = contract.pack_sample(samples[10][0], samples[10][1], 12.0)  # 1샘플 스파이크
    assert bridge.contact_disp_mm(samples) == pytest.approx(90.0)


def test_contact_disp_is_none_when_force_never_rises():
    flat = [contract.pack_sample(i * 0.01, i * 0.2, 0.05) for i in range(100)]
    assert bridge.contact_disp_mm(flat) is None


def test_diagnosis_flags_windows_that_sit_before_contact():
    """실측 축에서는 두 창이 모두 접촉 전이라 정상 실린지도 Code 2 가 된다."""
    samples = make_real_axis_curve(contact_mm=90.0)

    # 결함이 실재함을 먼저 못 박는다: 창이 허공이라 지표가 배경값으로 깔린다
    # 창을 절대 변위로 고정하면(=접촉 보정 없이) 지표가 배경값으로 깔린다
    fixed = metrics.extract_metrics(samples, contact_rise_n=1e9)
    assert fixed["break_loose_n"] == pytest.approx(0.2, abs=0.01)
    assert fixed["glide_mean_n"] == pytest.approx(0.2, abs=0.01)

    # 접촉 보정이 들어가면 실제 가압력이 잡힌다
    corrected = metrics.extract_metrics(samples)
    assert corrected["contact_disp_mm"] == pytest.approx(90.0, abs=0.3)
    assert corrected["break_loose_n"] == pytest.approx(7.3, abs=0.01)
    assert corrected["glide_mean_n"] == pytest.approx(6.2, abs=0.1)

    warning = bridge.diagnose_metric_windows(samples)
    assert warning is not None
    assert "접촉 전 허공" in warning
    assert "90.0 mm" in warning


def test_diagnosis_is_silent_when_contact_is_inside_the_windows():
    assert bridge.diagnose_metric_windows(make_curve()) is None


def test_diagnosis_flags_a_curve_that_never_touched_anything():
    flat = [contract.pack_sample(i * 0.01, i * 0.2, 0.05) for i in range(100)]
    assert "닿지 않았거나" in bridge.diagnose_metric_windows(flat)


# ── 8. 접촉 감지 임계 — 실측 배경 노이즈 위로 ─────────────────────────
def test_contact_threshold_is_above_the_measured_free_air_noise():
    """2026-08-26 실기 빈 슬롯 하강의 배경 노이즈가 최대 2.05N 이었다.

    임계가 그 아래면 아무것도 없는데 접촉했다고 보고한다 (실제로 그랬다).
    """
    assert bridge.CONTACT_RISE_N > 2.05


def test_empty_slot_curve_reports_no_contact():
    """빈 슬롯 실측 곡선을 재현 — 접촉이 없다고 나와야 한다."""
    # data/curve_*run01.csv 의 구간별 최대값을 그대로 옮긴 것
    profile = [(0, 0.40), (10, 0.44), (20, 1.71), (30, 2.05), (40, 1.91),
               (50, 1.76), (60, 1.16), (70, 1.10), (80, 1.36), (90, 1.38),
               (100, 1.07), (110, 1.19), (120, 1.19), (130, 0.88), (140, 0.36)]
    samples = []
    for lo, peak in profile:
        for j in range(50):
            samples.append(contract.pack_sample((lo + j * 0.2) / 20.0, lo + j * 0.2, peak))
    assert bridge.contact_disp_mm(samples) is None
    assert "닿지 않았거나" in bridge.diagnose_metric_windows(samples)


def test_real_contact_step_is_still_detected():
    """실측 접촉은 0.24N -> 5.71N 로 튄다. 임계를 올려도 놓치면 안 된다."""
    samples = []
    for i in range(600):
        disp = i * 0.2
        force = 0.24 if disp < 16.0 else 5.71
        samples.append(contract.pack_sample(disp / 20.0, disp, force))
    assert bridge.contact_disp_mm(samples) == pytest.approx(16.0, abs=0.3)


def test_diagnosis_shows_what_the_metrics_would_be_at_contact_origin():
    """창을 어디로 옮길지 정하려면 '옮기면 얼마가 되는지'가 있어야 한다."""
    warning = bridge.diagnose_metric_windows(make_real_axis_curve(contact_mm=90.0))
    assert "지표 비교 (현재 -> 접촉 기준)" in warning
    assert "break-loose" in warning and "glide mean" in warning


# ── 9. 판정을 가르는 지표가 출력에 보여야 한다 ─────────────────────────
#
# 안 보이면 관리한계를 조정할 근거를 못 본다 — 파라미터 조정 도구로서 무의미하다.
# 실제로 bump_prominence 를 넣고도 출력에 빠뜨린 적이 있다.

def test_verdict_shows_every_limit_that_can_decide_the_code():
    """DEFAULT_LIMITS 의 모든 기준이 출력에 나타나야 한다."""
    result = bridge.judge(make_curve(), curve_stop_z())
    text = bridge.format_verdict(result, curve_stop_z())

    for key, value in bridge.INSPECTION_LIMITS.items():
        assert f"{value:.1f}" in text or f"{value:.2f}" in text, (
            f"{key}({value}) 기준이 판정 출력에 안 보인다"
        )


def test_verdict_shows_the_bump_that_decides_barrel_damage():
    from m0609_syringe_inspection import curves as _curves

    samples, stop_z = _curves.generate_synthetic_curve(contract.CODE_DISCARD_DAMAGE)
    result = bridge.judge(samples, stop_z)
    assert result[0] == contract.CODE_DISCARD_DAMAGE

    text = bridge.format_verdict(result, stop_z)
    assert "융기" in text
    assert f"{result[2]['bump_prominence_n']:.2f} N" in text


def test_verdict_shows_the_contact_origin():
    """지표 창의 원점이 어디였는지 안 보이면 지표를 해석할 수 없다."""
    result = bridge.judge(make_curve(), curve_stop_z())
    text = bridge.format_verdict(result, curve_stop_z())
    assert "접촉 변위" in text
    assert f"{result[2]['contact_disp_mm']:.1f} mm" in text


def test_verdict_marks_max_force_as_not_a_product_criterion():
    """max_force 를 제품 기준처럼 보여주면 다음 사람이 또 그걸로 튜닝한다."""
    result = bridge.judge(make_curve(), curve_stop_z())
    text = bridge.format_verdict(result, curve_stop_z())
    assert "이상값 그물" in text and "제품 기준 아님" in text


# ── 10. 도구와 노드가 **같은 지표 창**을 본다 ────────────────────────
#
# 갈리는 곳은 판정 함수가 아니라 늘 입력이었다. 관리한계를 이 도구로 맞추는데
# 창이 다르면, 여기서 맞춘 값이 노드에서 재현되지 않는다.

def test_지표창이_yaml_에서_온다():
    """검사 패키지의 inspection_params.yaml 이 단일 원천이다."""
    from m0609_syringe_inspection.judgment import DEFAULT_WINDOWS

    assert set(bridge.INSPECTION_WINDOWS) == set(DEFAULT_WINDOWS)
    for key, value in bridge.INSPECTION_WINDOWS.items():
        if key in bridge.YAML_PARAMS:
            assert value == bridge.YAML_PARAMS[key], f"{key} 가 yaml 과 다르다"


def test_판정이_그_지표창으로_돈다():
    """`judge()` 가 창을 안 넘기면 도구 화면과 노드 판정이 갈린다."""
    from m0609_syringe_inspection import contract as _contract

    samples = []
    for i in range(400):
        disp = i * 0.2
        force = 0.1 if disp < 10.0 else (5.0 if disp < 30.0 else 15.0)
        samples.append(_contract.pack_sample(i * 0.01, disp, force))

    wide = bridge.judge(samples, -110.0)[2]["glide_mean_n"]
    narrow = bridge.judge(samples, -110.0,
                          windows={"glide_disp_min": 4.0, "glide_disp_max": 15.0})[2]["glide_mean_n"]
    assert wide != narrow, "judge() 가 지표 창을 판정으로 안 넘긴다"


def test_변위_축_설정이_노드와_같은_yaml_에서_온다():
    """노드와 도구는 축을 **같이** 켜고 같이 끈다. 갈리면 곡선이 비교 불가다."""
    assert bridge.DISP_READ_HZ == float(bridge.YAML_PARAMS.get("disp_read_hz", 0.0))


def test_변위_축_계산기를_복제하지_않는다():
    """도구가 자기 식을 따로 갖지 않는다 — 검사 패키지 것을 그대로 쓴다."""
    from m0609_syringe_inspection.descent import DispTracker

    tracker = bridge.make_disp_tracker()
    assert isinstance(tracker, DispTracker)
    # 기본(disp_read_hz = 0)에서는 예전과 정확히 같은 t x press_speed 다
    tracker.start(t0=0.0)
    assert tracker.update(1.0) == pytest.approx(bridge.PRESS_SPEED)
    assert tracker.source == "estimated"
