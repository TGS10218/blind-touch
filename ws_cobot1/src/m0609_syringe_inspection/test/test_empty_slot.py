#!/usr/bin/env python3
"""빈 슬롯(Code 5) 판정 — **부재는 불량이 아니다.** ROS 없이 돈다.

    cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q

왜 코드를 하나 늘렸나
    예전에는 빈 슬롯이 **Code 2(조립 불량)** 로 떨어졌다. 아무것도 안 닿으니
    break_loose 가 0 에 가깝고, 그게 하한(3.0N)에 걸렸기 때문이다.
    지표만 보면 그럴듯한데 뒤따르는 동작이 둘 다 위험하다:

      1) 배출 대상이 되어 **허공을 집으러 내려간다.** 파지 깊이는 1단계
         stop_z 에 매여 있는데(`grip_dz = stop_z - 20`), 빈 슬롯은 가압이
         하강 한계(-127.69mm)까지 가므로 -147.69mm — 가압이 가장 깊이 가는
         지점보다 20mm 더 아래다.
      2) 강제 조립 대상(`force_assembly_codes: [2]`)이라 **빈 슬롯 바닥을
         35 -> 45N 으로 누른다.**

    부재를 부재로 판정하면 둘 다 애초에 일어나지 않는다. Code 5 는 배출을
    타지 않고 바로 보충 대상이 된다.
"""

import glob
import os
import pathlib

import pytest
import yaml

from m0609_syringe_inspection import contract
from m0609_syringe_inspection.judgment import evaluate_inspection
from m0609_syringe_inspection.process_manager import (
    SLOT_STATE_EMPTY,
    InspectionProcessManager,
)

_PARAMS = pathlib.Path(__file__).resolve().parents[1] / "config" / "inspection_params.yaml"
MEASURED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "measured")

#: 빈 슬롯 실측값 — 가압이 하강 한계까지 그냥 내려간다.
EMPTY_STOP_Z = -127.69


def empty_slot_curve(noise_n: float = 0.15):
    """아무것도 안 닿은 하강 곡선. 배경 노이즈만 있다.

    2026-08-26 실기에서 빈 슬롯 자유 하강 구간의 노이즈가 최대 2.05N 이었다.
    접촉 판정 임계(3.0N)는 그 위에 있다.
    """
    return [contract.pack_sample(i * 0.01, i * 0.01 * 20.0, noise_n) for i in range(640)]


# ── 1. 판정 ────────────────────────────────────────────────────────

def test_접촉이_없으면_빈_슬롯이다():
    code, name, met, why = evaluate_inspection(empty_slot_curve(), stop_z=EMPTY_STOP_Z)
    assert code == contract.CODE_EMPTY, f"빈 슬롯인데 code={code} ({name})"
    assert met["contact_disp_mm"] < 0.0, "접촉을 못 찾았다는 표시가 지표에 없다"
    assert "빈 슬롯" in why


def test_빈_슬롯이_조립_불량으로_둔갑하지_않는다():
    """되돌아가면 배출이 허공을 집고 강제 조립이 트레이를 누른다."""
    code = evaluate_inspection(empty_slot_curve(), stop_z=EMPTY_STOP_Z)[0]
    assert code != contract.CODE_RECYCLE_PEAK


def test_배경_노이즈가_커도_접촉으로_보지_않는다():
    """실측 빈 슬롯 노이즈 최대 2.05N — 접촉 임계 3.0N 아래다."""
    code = evaluate_inspection(empty_slot_curve(noise_n=2.05), stop_z=EMPTY_STOP_Z)[0]
    assert code == contract.CODE_EMPTY


def test_실측_5종은_전부_접촉이_잡힌다():
    """있는 개체가 빈 슬롯으로 새면 멀쩡한 실린지를 보충으로 덮어쓴다."""
    files = sorted(glob.glob(os.path.join(MEASURED_DIR, "*.csv")))
    assert files, "실측 곡선이 없다"
    for path in files:
        meta, samples = {}, []
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line.startswith("#"):
                key, _, value = line[1:].strip().partition("=")
                meta[key] = value
                continue
            if not line or line[0].isalpha():
                continue
            a = line.split(",")
            samples.append(contract.pack_sample(float(a[0]), float(a[1]), float(a[2])))
        code = evaluate_inspection(samples, stop_z=float(meta["stop_z_mm"]))[0]
        assert code != contract.CODE_EMPTY, f"{os.path.basename(path)} 가 빈 슬롯으로 샜다"


# ── 2. 부재는 불량이 아니다 ────────────────────────────────────────

def test_빈_슬롯은_불량_목록에_안_들어간다():
    """`get_defect_slots` 에 들어가면 2단계가 허공을 집으러 내려간다."""
    assert not contract.is_ng(contract.CODE_EMPTY)
    assert contract.is_empty(contract.CODE_EMPTY)
    assert not contract.is_recycle(contract.CODE_EMPTY)
    assert not contract.is_discard(contract.CODE_EMPTY)
    assert not contract.is_ok(contract.CODE_EMPTY)


def test_빈_슬롯은_박스로_안_간다():
    """목적지에 박스 이름이 들어가면 이력에 '배출됐다' 로 남는다."""
    mgr = InspectionProcessManager(inspect_tray_size=8, good_tray_size=8,
                                   z_bottom_threshold=-96.0)
    res = mgr.record_result(0, contract.CODE_EMPTY, "empty", stop_z=EMPTY_STOP_Z)
    assert res["destination"] == contract.DEST_NONE
    assert mgr.get_destination_for_code(contract.CODE_EMPTY) == contract.DEST_NONE


def test_빈_슬롯은_바로_보충_대상이_된다():
    mgr = InspectionProcessManager(inspect_tray_size=8, good_tray_size=8,
                                   z_bottom_threshold=-96.0)
    mgr.record_result(0, contract.CODE_EMPTY, "empty", stop_z=EMPTY_STOP_Z)
    mgr.record_result(1, contract.CODE_RECYCLE_PEAK, "recycle_peak", stop_z=-6.4)

    assert mgr.get_slot_safety_state(0) == SLOT_STATE_EMPTY
    assert mgr.get_defect_slots() == [1], "빈 슬롯이 배출 목록에 들어갔다"
    assert 0 in mgr.get_empty_slots(), "빈 슬롯이 보충 대상이 아니다"


# ── 3. 강제 조립이 빈 슬롯을 누르지 않는다 ─────────────────────────

def test_강제_조립_대상에_빈_슬롯이_없다():
    """대상에 5 가 들어가면 빈 슬롯 바닥을 45N 으로 누른다."""
    params = yaml.safe_load(_PARAMS.read_text(encoding="utf-8"))
    codes = [int(c) for c in params["/**"]["ros__parameters"]["force_assembly_codes"]]
    assert contract.CODE_EMPTY not in codes


def test_판정_이름과_설명이_있다():
    """웹이 CODE_NAMES 를 그대로 읽어 화면 라벨을 만든다 — 빠지면 KeyError."""
    assert contract.CODE_NAMES[contract.CODE_EMPTY] == "empty"
    assert contract.CODE_DESCRIPTIONS[contract.CODE_EMPTY]


@pytest.mark.parametrize("code", [0, 1, 2, 3, 4, 5])
def test_모든_코드가_이름과_설명을_갖는다(code):
    assert code in contract.CODE_NAMES
    assert code in contract.CODE_DESCRIPTIONS
