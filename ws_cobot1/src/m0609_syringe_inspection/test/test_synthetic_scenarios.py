import pytest
from m0609_syringe_inspection import contract
from m0609_syringe_inspection.curves import generate_synthetic_curve
# judgment_node 가 아니라 judgment 에서 가져온다 — 전자는 rclpy 를 import 해서
# ROS 를 소싱하지 않은 환경(CI)에서는 이 테스트를 아예 수집하지 못한다.
from m0609_syringe_inspection.judgment import evaluate_inspection


@pytest.mark.parametrize("target_code", [
    contract.CODE_OK,
    contract.CODE_RECYCLE_COATING,
    contract.CODE_RECYCLE_PEAK,
    contract.CODE_DISCARD_FOREIGN,
    contract.CODE_DISCARD_DAMAGE,
])
def test_synthetic_curve_judgment(target_code):
    """5대 시나리오별 가상 곡선이 각각의 판정 코드로 정확히 판정되는지 검증."""
    samples, stop_z = generate_synthetic_curve(target_code)
    code, verdict, metrics_data, msg = evaluate_inspection(samples, stop_z)

    assert code == target_code, f"기대 코드 {target_code} != 판정 코드 {code} (메시지: {msg})"
    assert verdict == contract.CODE_NAMES[target_code]
