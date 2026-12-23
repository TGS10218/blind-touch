#!/usr/bin/env python3
"""force_plotter 의 오프라인 판정이 로거의 온라인 판정과 **같아야 한다.**

이게 이 도구의 존재 이유다. 같은 Run 에 대해 화면에 찍힌 판정과 나중에 그래프를
다시 그렸을 때의 판정이 다르면, 어느 쪽을 믿고 파라미터를 조정해야 할지 알 수 없다.

예전에는 plotter 가 원본 외력 CSV 에서 곡선을 되만들었고, disp 원점·tare 기준·
구간 범위가 셋 다 달라서 판정이 갈렸다.
"""

import csv
import os

import matplotlib
matplotlib.use("Agg")   # 헤드리스 — GUI 백엔드를 잡으면 수집 단계에서 죽는다

import pytest

from m0609_force_log_test import force_plotter
from m0609_force_log_test import inspection_bridge as bridge
from m0609_syringe_inspection import contract, curves


PRESS_SPEED = bridge.PRESS_SPEED
START_Z_ABS = 315.5


def make_curve(code=contract.CODE_OK):
    """검사 패키지의 공용 생성기를 그대로 쓴다 — 곡선 모델 사본을 두지 않는다.

    손으로 적으면 판정 기준이 바뀔 때 이 테스트만 옛 모양으로 남아서, 실제로는
    오분류되는데 테스트는 초록이 된다.
    """
    return curves.generate_synthetic_curve(code)[0]


def curve_stop_z(code=contract.CODE_OK):
    return curves.generate_synthetic_curve(code)[1]


def write_force_csv(path, samples, fz0=-3.0, lead_in_s=1.2, stop_z_abs=None):
    """로거가 남기는 원본 외력 CSV 를 흉내낸다.

    **일부러 앞에 lead-in 을 붙인다.** 실제 CSV 의 elapsed_time 은 녹화 시작이
    0 이라 하강 시작보다 1초 넘게 이르다. plotter 가 이 축을 disp 로 다시 쓰면
    지표 창이 통째로 밀린다 — 그 결함이 되살아나면 아래 테스트가 잡는다.
    """
    rows = []
    for i in range(int(lead_in_s * 100)):
        rows.append((i * 0.01, fz0, ""))
    for s in samples:
        t = lead_in_s + s[contract.S_T]
        rows.append((t, fz0 - s[contract.S_FORCE], ""))
    if stop_z_abs is not None:
        rows[-1] = (rows[-1][0], rows[-1][1], f"{stop_z_abs:.3f}")

    with open(path, "w", newline="", encoding="utf-8") as fp:
        w = csv.writer(fp)
        w.writerow(["timestamp", "elapsed_time", "fx", "fy", "fz",
                    "tx", "ty", "tz", "f_mag", "t_mag", "z_posx"])
        for t, fz, zp in rows:
            w.writerow([f"{1000 + t:.4f}", f"{t:.4f}", "0.0", "0.0", f"{fz:.4f}",
                        "0.0", "0.0", "0.0", f"{abs(fz):.4f}", "0.0", zp])


@pytest.fixture
def run_files(tmp_path):
    """한 Run 이 남기는 두 파일 (원본 외력 CSV + 판정용 곡선 CSV)."""
    def build(samples=None, stop_z_abs=None, meta_extra=None, with_curve=True,
              code=contract.CODE_OK):
        samples = samples if samples is not None else make_curve(code)
        if stop_z_abs is None:
            stop_z_abs = START_Z_ABS + curve_stop_z(code)
        force_path = str(tmp_path / "tool_force_DR_TOOL_20260826_120000_run01.csv")
        write_force_csv(force_path, samples, stop_z_abs=stop_z_abs)

        stop_z_rel = bridge.relative_stop_z(stop_z_abs, START_Z_ABS)
        if with_curve:
            meta = {
                "run_index": 1,
                "press_speed_mms": PRESS_SPEED,
                "start_z_abs_mm": START_Z_ABS,
                "stop_z_abs_mm": stop_z_abs,
                "stop_z_mm": round(stop_z_rel, 3),
                "stopped_by_force": 1,
                "aborted_stale": 0,
                "timed_out": 0,
            }
            meta.update(meta_extra or {})
            bridge.save_curve_csv(bridge.curve_path_for(force_path), samples, meta)
        return force_path, samples, stop_z_rel
    return build


def plot_output(capsys, path):
    force_plotter.plot_and_save(path, show_gui=False, save_png=False)
    return capsys.readouterr().out


# ── 1. 온라인/오프라인 판정 일치 ──────────────────────────────────────
def test_plotter_verdict_matches_the_online_verdict(run_files, capsys):
    force_path, samples, stop_z_rel = run_files()
    online = bridge.judge(samples, stop_z_rel)

    out = plot_output(capsys, force_path)

    assert f"Code {online[0]}" in out
    assert online[1] in out
    # 지표까지 같은 값이어야 한다 (곡선을 되만들면 여기가 갈린다)
    assert f"{online[2]['break_loose_n']:.2f} N" in out
    assert f"{online[2]['glide_mean_n']:.2f} N" in out


@pytest.mark.parametrize("code", sorted(contract.CODE_NAMES))
def test_plotter_reproduces_each_verdict(run_files, capsys, code):
    """5대 시나리오 전부 — 오프라인 판정이 온라인 판정과 같아야 한다."""
    force_path, samples, stop_z_rel = run_files(code=code)
    assert bridge.judge(samples, stop_z_rel)[0] == code, "곡선 생성기와 판정이 어긋났다"
    assert f"Code {code}" in plot_output(capsys, force_path)


def test_plotter_flags_early_stop_from_relative_stop_z(run_files, capsys):
    """바닥에 못 닿은 Run 은 Code 3 이어야 한다 (상대 변위 -50mm)."""
    force_path, _samples, _ = run_files(stop_z_abs=START_Z_ABS - 50.0)
    out = plot_output(capsys, force_path)
    assert f"Code {contract.CODE_DISCARD_FOREIGN}" in out
    assert "조기 정지" in out


# ── 2. 추측하지 않는다 ───────────────────────────────────────────────
def test_no_judgment_without_the_curve_file(run_files, capsys):
    """곡선이 없으면 원본 외력 CSV 로 되만들지 말고 건너뛰어야 한다."""
    force_path, _samples, _ = run_files(with_curve=False)
    out = plot_output(capsys, force_path)
    assert "판정용 곡선 파일이 없어" in out
    assert "품질 판정" not in out


def test_no_judgment_for_a_stale_run(run_files, capsys):
    force_path, _samples, _ = run_files(meta_extra={"aborted_stale": 1})
    out = plot_output(capsys, force_path)
    assert "외력 수신이 끊겨" in out
    assert "품질 판정" not in out


def test_no_judgment_for_a_timed_out_run(run_files, capsys):
    force_path, _samples, _ = run_files(meta_extra={"timed_out": 1})
    out = plot_output(capsys, force_path)
    assert "타임아웃" in out
    assert "품질 판정" not in out


def test_no_judgment_when_stop_z_is_missing(run_files, capsys):
    """상대 변위가 없을 때 절대 Z 로 때우면 항상 Code 3 이 된다. 건너뛴다."""
    force_path, _samples, _ = run_files(meta_extra={"stop_z_mm": ""})
    out = plot_output(capsys, force_path)
    assert "stop_z(상대 변위)가 없어" in out
    assert "품질 판정" not in out


# ── 3. 원본 CSV 의 z_posx 는 판정 기준이 아님을 밝힌다 ─────────────────
def test_absolute_z_is_labelled_as_not_the_judgment_basis(run_files, capsys):
    force_path, _samples, _ = run_files()
    out = plot_output(capsys, force_path)
    assert "절대 base Z — 판정 기준이 아닙니다" in out


# ── 4. plotter 소스에 곡선 재구성이 되살아나지 않게 막는다 ──────────────
def test_plotter_does_not_rebuild_the_curve_from_raw_forces():
    src = open(force_plotter.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
    body = src[src.index("def plot_and_save("):]
    assert 'data["fz"][0]' not in body, "tare 를 녹화 첫 행에서 다시 잡고 있다"
    assert "* PRESS_SPEED" not in body, "disp 를 CSV 시간축에서 다시 만들고 있다"
    assert "-127.0" not in body, "stop_z 를 추측하는 폴백이 되살아났다"
