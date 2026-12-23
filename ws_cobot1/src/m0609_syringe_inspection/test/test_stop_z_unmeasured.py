"""정지 Z 를 못 쟀을 때(stop_z=None) 걸린 개체가 양품으로 새지 않는지.

예전에는 `inspection_node` 가 `stop_z = -127.0` 으로 초기화해두고
`get_current_posx` 예외를 warn 으로 삼켰다. 그 값이 `z_bottom_threshold`(-105.0)
를 통과해서, **posx 조회가 한 번 실패하면 11mm 에서 걸려 멈춘 개체도 code 0
(양품 트레이)** 으로 나갔다. 측정 실패와 정상 도달이 같은 값이었던 것이다.

지금은 못 잰 것을 None 으로 두고, 판정·인터록·결과 직렬화가 각각 그것을
"정상 아님" 으로 처리한다. 이 테스트가 그 셋을 같이 잠근다.

rclpy 를 import 하지 않는다 — ROS 를 소싱하지 않은 CI 에서도 돌아야 한다.
"""

import json

import pytest

from m0609_syringe_inspection import contract
from m0609_syringe_inspection.curves import generate_synthetic_curve
from m0609_syringe_inspection.judgment import evaluate_inspection
from m0609_syringe_inspection.process_manager import InspectionProcessManager


def _ok_curve():
    """정상 곡선 — 힘만 보면 흠잡을 데가 없는 개체."""
    samples, _ = generate_synthetic_curve(contract.CODE_OK)
    return samples


def test_판정은_측정실패를_정상도달로_보지_않는다():
    samples = _ok_curve()

    good = evaluate_inspection(samples, stop_z=-112.0)[0]
    assert good == contract.CODE_OK, "정상 곡선 + 정상 stop_z 는 양품이어야 한다"

    code, verdict, _met, msg = evaluate_inspection(samples, stop_z=None)
    assert code != contract.CODE_OK, (
        f"stop_z 를 못 쟀는데 양품으로 나왔다 (code={code}, msg={msg})"
    )
    assert code == contract.CODE_DISCARD_FOREIGN
    assert verdict == contract.CODE_NAMES[contract.CODE_DISCARD_FOREIGN]


def test_인터록도_측정실패를_통과시키지_않는다():
    mgr = InspectionProcessManager(z_bottom_threshold=-105.0)

    res = mgr.record_result(
        slot_idx=0, code=contract.CODE_OK, verdict="ok", stop_z=None
    )

    assert res["code"] == contract.CODE_DISCARD_FOREIGN
    assert res["destination"] == "discard_box", "측정 실패분이 양품 트레이로 가면 안 된다"
    assert res["stop_z"] is None, "못 잰 값을 숫자로 때우지 않는다"
    assert 0 not in mgr.get_ok_slots()
    assert 0 in mgr.get_discard_slots()


def test_측정실패_슬롯은_장애물로_둔다():
    """높이를 모르면 안전한 쪽으로 — 다음 동작이 그 슬롯을 비었다고 보면 안 된다."""
    mgr = InspectionProcessManager(z_bottom_threshold=-105.0)
    mgr.record_result(slot_idx=3, code=contract.CODE_OK, verdict="ok", stop_z=None)
    assert 3 not in mgr.get_ok_slots()


def test_결과_직렬화가_null_로_나간다():
    """화면(app.js) 은 r.stop_z != null 로 걸러 읽는다 — 숫자로 때우면 거짓말이 된다."""
    raw = contract.pack_result(
        slot_idx=0,
        code=contract.CODE_DISCARD_FOREIGN,
        verdict="discard_foreign",
        stop_z=None,
    )
    payload = json.loads(raw)
    assert payload["stop_z"] is None

    raw_ok = contract.pack_result(
        slot_idx=0, code=contract.CODE_OK, verdict="ok", stop_z=-112.345
    )
    assert json.loads(raw_ok)["stop_z"] == -112.345


@pytest.mark.parametrize("code", [
    contract.CODE_OK,
    contract.CODE_RECYCLE_COATING,
    contract.CODE_RECYCLE_PEAK,
])
def test_어떤_곡선이든_측정실패면_양품이_아니다(code):
    samples, _ = generate_synthetic_curve(code)
    assert evaluate_inspection(samples, stop_z=None)[0] != contract.CODE_OK
