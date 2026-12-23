import pytest
from m0609_syringe_inspection.poses import calc_slot_pose, offset_pose


def test_calc_slot_pose():
    origin = [400.0, 100.0, 150.0, 0.0, 180.0, 0.0]
    # Slot 0 (Row 0, Col 0)
    p0 = calc_slot_pose(origin, slot_idx=0, cols=4, dx=25.0, dy=25.0)
    assert p0 == [400.0, 100.0, 150.0, 0.0, 180.0, 0.0]

    # Slot 1 (Row 0, Col 1)
    p1 = calc_slot_pose(origin, slot_idx=1, cols=4, dx=25.0, dy=25.0)
    assert p1 == [425.0, 100.0, 150.0, 0.0, 180.0, 0.0]

    # Slot 4 (Row 1, Col 0)
    p4 = calc_slot_pose(origin, slot_idx=4, cols=4, dx=25.0, dy=25.0)
    assert p4 == [400.0, 125.0, 150.0, 0.0, 180.0, 0.0]

    # Slot 15 (Row 3, Col 3)
    p15 = calc_slot_pose(origin, slot_idx=15, cols=4, dx=25.0, dy=25.0)
    assert p15 == [475.0, 175.0, 150.0, 0.0, 180.0, 0.0]


def test_offset_pose():
    base = [400.0, 100.0, 150.0, 0.0, 180.0, 0.0]
    offset = offset_pose(base, dz=-35.0)
    assert offset == [400.0, 100.0, 115.0, 0.0, 180.0, 0.0]
