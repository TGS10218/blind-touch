import pytest
from m0609_syringe_inspection import contract


def test_code_categorization():
    assert contract.is_ok(contract.CODE_OK)
    assert not contract.is_ng(contract.CODE_OK)

    assert contract.is_recycle(contract.CODE_RECYCLE_COATING)
    assert contract.is_recycle(contract.CODE_RECYCLE_PEAK)
    assert not contract.is_recycle(contract.CODE_DISCARD_FOREIGN)

    assert contract.is_discard(contract.CODE_DISCARD_FOREIGN)
    assert contract.is_discard(contract.CODE_DISCARD_DAMAGE)
    assert not contract.is_discard(contract.CODE_RECYCLE_PEAK)

    assert contract.is_ng(contract.CODE_DISCARD_FOREIGN)
    assert contract.is_ng(contract.CODE_RECYCLE_COATING)


def test_sample_packing():
    packed = contract.pack_sample(1.234, 5.678, 9.101)
    assert len(packed) == 3
    unpacked = contract.unpack_sample(packed)
    assert unpacked["t_s"] == pytest.approx(1.234)
    assert unpacked["disp_mm"] == pytest.approx(5.678)
    assert unpacked["force_n"] == pytest.approx(9.101)


def test_result_packing():
    res_str = contract.pack_result(
        slot_idx=0,
        code=contract.CODE_OK,
        verdict="ok",
        stop_z=-127.5,
        break_loose_n=4.2,
        glide_mean_n=2.1,
        ripple_pp_n=0.3,
        destination="inspect_tray",
    )
    res_dict = contract.unpack_result(res_str)
    assert res_dict["slot_idx"] == 0
    assert res_dict["code"] == contract.CODE_OK
    assert res_dict["stop_z"] == -127.5
    assert res_dict["destination"] == "inspect_tray"
