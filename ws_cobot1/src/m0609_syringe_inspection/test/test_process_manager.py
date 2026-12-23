import pytest
from m0609_syringe_inspection import contract
from m0609_syringe_inspection.process_manager import InspectionProcessManager


def test_process_manager_flow():
    mgr = InspectionProcessManager(inspect_tray_size=16, good_tray_size=32, z_bottom_threshold=-125.0)

    # 슬롯 0: 양품
    mgr.record_result(slot_idx=0, code=contract.CODE_OK, verdict="ok", stop_z=-127.0)
    # 슬롯 1: 재활용 (코팅 불량)
    mgr.record_result(slot_idx=1, code=contract.CODE_RECYCLE_COATING, verdict="recycle_coating", stop_z=-127.2)
    # 슬롯 2: 폐기 (이물질/조기정지)
    mgr.record_result(slot_idx=2, code=contract.CODE_DISCARD_FOREIGN, verdict="discard_foreign", stop_z=-118.0)
    # 슬롯 3: 코드 0으로 들어왔으나 Z_stop이 바닥 미도달인 경우 -> Code 3 강제 분류 인터록
    mgr.record_result(slot_idx=3, code=contract.CODE_OK, verdict="ok", stop_z=-110.0)

    assert mgr.get_ok_slots() == [0]
    assert mgr.get_recycle_slots() == [1]
    assert mgr.get_discard_slots() == [2, 3]
    assert mgr.get_all_ng_slots() == [1, 2, 3]

    # 양품 보충 버퍼 검증
    assert mgr.is_good_tray_available(3)
    assert mgr.pop_next_good_slot() == 0
    assert mgr.pop_next_good_slot() == 1
    assert mgr.pop_next_good_slot() == 2
    assert mgr.good_tray_ptr == 3

    summary = mgr.get_summary()
    assert summary["ok_count"] == 1
    assert summary["recycle_count"] == 1
    assert summary["discard_count"] == 2
    assert summary["ng_count"] == 3
    assert summary["good_tray_used"] == 3
