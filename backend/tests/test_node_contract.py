#!/usr/bin/env python3
"""검사 노드 두 벌의 어휘를 웹이 다 알아듣는지.

    cd backend && python3 -m pytest tests/test_node_contract.py -q

여기서 제일 중요한 건 is_busy() 다. main.py 의 수동 조작 거부·브링업 정지
잠금(SAF-08)·텔레옵 자동 정지가 전부 이 함수 하나를 본다. 여기가 False 로
새면 검사가 도는 중에 브링업을 끊을 수 있게 된다.
"""

import pytest

from app import node_contract as nc

#: 신 m0609_syringe_inspection 이 실제로 내보내는 상태
#: (inspection_node.py 의 _report_state 호출 지점)
NEW_RUNNING = ("running", "inspecting", "discharging",
               "disposing_ng", "replenishing", "replenishing_ok")

#: 구 syringe_inspection 의 BUSY_STATES
OLD_RUNNING = ("picking", "inserting", "searching",
               "pressing", "judging", "sorting")


@pytest.mark.parametrize("state", OLD_RUNNING + NEW_RUNNING)
def test_두_노드의_동작_상태는_전부_busy(state):
    assert nc.is_busy(state), f"{state} 를 idle 로 봤다 — 안전 잠금이 풀린다"


@pytest.mark.parametrize("state", ["idle", "error", "standby", "completed"])
def test_서_있는_상태는_busy_가_아니다(state):
    assert not nc.is_busy(state)


def test_모르는_상태는_busy_로_본다():
    """틀릴 거면 안전한 쪽으로. 새 상태가 생겨도 잠금이 먼저 걸린다."""
    assert nc.is_busy("무언가_새로운_상태")
    assert nc.is_busy("phase_7")


def test_상태를_아직_못_받았으면_busy_가_아니다():
    """노드가 없을 때 수동 조작까지 막으면 조그도 못 한다."""
    assert not nc.is_busy(None)
    assert not nc.is_busy("")


def test_구_신_어휘의_교집합이_없다는_전제():
    """이 테스트가 이 모듈의 존재 이유다.

    둘이 겹치기 시작하면 굳이 합집합을 들고 다닐 필요가 없어진다.
    반대로 지금은 한쪽 목록만 보면 다른 쪽이 통째로 새는 상태다.
    """
    assert not (set(OLD_RUNNING) & set(NEW_RUNNING))


def test_합집합에_양쪽이_다_들어있다():
    every = set(nc.all_states())
    assert set(OLD_RUNNING) <= every
    assert set(NEW_RUNNING) <= every
    assert set(nc.busy_states()) == set(OLD_RUNNING) | set(NEW_RUNNING)


# ── 판정 ───────────────────────────────────────────────────────────────

def test_구_판정은_그대로():
    for v in ("ok", "margin", "ng"):
        assert nc.severity(v) == v


def test_신_5대코드_등급():
    assert nc.severity(code=0) == "ok"
    assert nc.severity(code=1) == "margin"     # recycle
    assert nc.severity(code=2) == "margin"
    assert nc.severity(code=3) == "ng"         # discard
    assert nc.severity(code=4) == "ng"


def test_모르는_판정은_ng():
    assert nc.severity("처음보는판정") == "ng"
    assert nc.severity(code=99) == "ng"
    assert nc.severity(code="숫자아님") == "ng"
    assert nc.severity() == "ng"


def test_5대_코드가_후속처리_3분류로_간다():
    assert nc.bucket(0) == "ok"
    assert nc.bucket(1) == "recycle"
    assert nc.bucket(2) == "recycle"
    assert nc.bucket(3) == "discard"
    assert nc.bucket(4) == "discard"
    assert nc.bucket(99) == "discard"


def test_등급표에_두_어휘가_다_있다():
    table = nc.verdict_severity()
    for v in ("ok", "margin", "ng"):
        assert table[v] == v
    if nc.load_error is None:      # 신 패키지를 읽었으면 5대 코드도 있어야 한다
        assert table["recycle_coating"] == "margin"
        assert table["discard_damage"] == "ng"
    assert set(table.values()) <= set(nc.SEVERITIES)


# ── 결과 정규화 ────────────────────────────────────────────────────────

def test_구_결과는_건드리지_않는다():
    old = {"index": 3, "verdict": "ng", "break_loose_n": 9.1,
           "glide_mean_n": 3.0, "ripple_pp_n": 0.4, "reasons": ["피크 초과"]}
    out = nc.normalize_result(old)
    assert out["index"] == 3
    assert out["verdict"] == "ng"
    assert out["reasons"] == ["피크 초과"]
    assert out["severity"] == "ng"
    assert old.get("severity") is None       # 원본을 제자리에서 고치지 않는다


def test_신_결과를_store_가_아는_형태로():
    new = {"slot_idx": 5, "code": 1, "verdict": "recycle_coating",
           "stop_z": 12.5, "break_loose_n": 4.2, "glide_mean_n": 6.8,
           "ripple_pp_n": 3.1, "destination": "recycle_box",
           "message": "실리콘 코팅 부족"}
    out = nc.normalize_result(new)
    assert out["index"] == 5                 # store.save 가 이 이름으로 읽는다
    assert out["severity"] == "margin"
    assert out["reasons"] == ["실리콘 코팅 부족"]
    assert out["verdict"] == "recycle_coating"   # 판정 이름은 뭉개지 않는다
    assert out["destination"] == "recycle_box"   # 저쪽 필드는 그대로 남는다


def test_정지Z를_접촉Z로_쓰지_않는다():
    """stop_z(최종 정지)와 contact_z_mm(변위 원점)은 다른 값이다.

    섞으면 저장된 곡선의 변위 원점이 틀어지고, 나중에 CSV 를 봐도
    어느 높이에서 잰 것인지 알 수 없게 된다.
    """
    out = nc.normalize_result({"slot_idx": 0, "code": 0, "stop_z": 12.5})
    assert out.get("contact_z_mm") is None
    assert out["stop_z"] == 12.5


def test_빈_결과에도_안_죽는다():
    assert nc.normalize_result(None)["severity"] == "ng"
    assert nc.normalize_result({})["reasons"] == []


# ── /api/config — 화면이 상수를 받는 유일한 통로 ──────────────────────
#
# 여기가 500 이면 화면은 조용히 기본값으로 돕니다. 상태 어휘도 판정 등급표도
# 못 받아서, 옛날 어휘로 판정하고 색을 칠합니다. 실제로 판정 통일 작업 중에
# contract.VERDICTS 를 지우고도 이 라우트를 안 고쳐서 500 이 났는데, 이 파일에
# 그때 이 테스트가 없어서 87개가 다 통과했습니다.

def test_config_라우트가_실제로_돈다():
    import asyncio
    import app.main as main
    cfg = asyncio.run(main.config())
    assert cfg["states"] and cfg["busy_states"]
    assert cfg["verdicts"] and cfg["verdict_severity"]
    assert cfg["curve_start_states"] and cfg["descent_start_states"]
    assert cfg["severities"] == list(nc.SEVERITIES)


def test_config_가_JSON_으로_나간다():
    """JSONResponse 로 직렬화되지 않는 값이 섞이면 여기서 잡힌다."""
    import asyncio
    import json
    import app.main as main
    json.dumps(asyncio.run(main.config()), ensure_ascii=False)


def test_판정_라벨과_등급표가_어긋나지_않는다():
    """화면은 verdicts 로 목록을 알고 verdict_severity 로 색을 칠한다.
    한쪽에만 있는 라벨이 생기면 그 판정이 회색으로 나온다."""
    table = nc.verdict_severity()
    missing = [v for v in nc.verdicts() if v not in table]
    assert not missing, f"등급표에 없는 판정: {missing}"


def test_5대_코드가_전부_verdicts_에_있다():
    if nc.load_error is not None:
        return
    for name in ("ok", "recycle_coating", "recycle_peak",
                 "discard_foreign", "discard_damage"):
        assert name in nc.verdicts()


def test_판정이_ROS_없이도_읽힌다():
    """**ROS 를 소싱하지 않은 환경에서도 판정이 돌아야 한다.**

    backend/README 가 "ROS 2 를 소싱하지 않아도 뜬다 — 웹 담당자는 ROS 환경
    없이 프론트엔드를 만들 수 있다" 를 보장한다. 합성 모드(USE_ROS=0)와
    CI 가 정확히 그 환경이다.

    판정 로직이 judgment_node.py 에 있던 동안에는 이게 깨져 있었다. 그
    파일이 맨 위에서 rclpy 를 import 해서, 없으면 통째로 실패하고
    spec_limits()·evaluate() 가 전부 None 이 됐다. 화면은 밴드를 못 그리고
    합성 모드는 "판정 모듈을 읽지 못했습니다" 로 섰다.

    지금은 judgment.py 로 떼어놨다. 다시 붙이면 여기서 걸린다.
    """
    import pathlib as _p
    src = (_p.Path(__file__).resolve().parents[2]
           / "ws_cobot1" / "src" / "m0609_syringe_inspection"
           / "m0609_syringe_inspection" / "judgment.py").read_text(encoding="utf-8")
    assert "import rclpy" not in src, (
        "judgment.py 는 rclpy 없이 import 되어야 한다 — "
        "노드 코드는 judgment_node.py 에 둔다")
    assert "def evaluate_inspection" in src
    assert "DEFAULT_LIMITS" in src


def test_기본_한계값이_화면_밴드로_그대로_간다():
    """판정에 쓰는 값과 화면 밴드가 다르면 "밴드 안인데 NG" 가 나온다."""
    lim = nc.spec_limits()
    if lim is None:
        return                      # 판정 패키지를 못 읽은 환경
    assert lim["source"] == "spec"
    assert lim["glide_mean_n"]["lo"] < lim["glide_mean_n"]["hi"]
    assert lim["break_loose_n"]["lo"] < lim["break_loose_n"]["hi"]
    assert lim["force_damage_limit"] > lim["break_loose_n"]["hi"]


def test_합성_5코드가_각자_다른_판정을_낸다():
    """리허설에서 양품·재활용·폐기가 다 나와야 색과 문구를 확인할 수 있다."""
    if nc.load_error is not None:
        return
    got = {}
    for code in range(5):
        made = nc.synth_curve(code)
        assert made, f"code {code} 합성 실패"
        out = nc.evaluate(*made)
        assert out is not None
        got[code] = out["verdict"]
    assert len(set(got.values())) == 5, f"판정이 겹친다: {got}"
    assert nc.severity(got[0]) == "ok"
