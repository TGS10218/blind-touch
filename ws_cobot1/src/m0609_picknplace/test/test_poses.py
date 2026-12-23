"""티칭 좌표 자체 검사. 로봇 없이 돌아간다.

    pytest ws_cobot1/src/m0609_picknplace/test/test_poses.py
"""

import math

from m0609_picknplace import poses


def test_오프셋을_기준자세에_더하면_절대좌표가_된다():
    """실습2·3의 상대 지정이 실습1의 절대 지정과 같은 곳을 가리키는지."""
    for idx in range(poses.GEAR_COUNT):
        assert poses.resolve(poses.PICK_ANCHOR, poses.PICK_OFFSETS[idx]) == tuple(
            poses.PICK_POSES[idx]
        ), f"pick{idx + 1}"
        assert poses.resolve(poses.PLACE_ANCHOR, poses.PLACE_OFFSETS[idx]) == tuple(
            poses.PLACE_POSES[idx]
        ), f"place{idx + 1}"


def test_기준자세는_중심_기어다():
    """4번이 나머지 셋과 모두 맞물리는 중심인지. detacting() 이 4번에만 붙는 근거."""
    for table in (poses.PICK_POSES, poses.PLACE_POSES):
        center = table[poses.LAST_GEAR - 1]
        outer = table[: poses.LAST_GEAR - 1]

        radii = [math.dist(center[:2], p[:2]) for p in outer]
        assert all(55.0 < r < 65.0 for r in radii), radii  # 중심-바깥: 맞물림

        gaps = [
            math.dist(a[:2], b[:2])
            for i, a in enumerate(outer)
            for b in outer[i + 1:]
        ]
        assert all(g > 90.0 for g in gaps), gaps  # 바깥끼리: 안 맞물림


def test_중심_기어가_마지막_순서다():
    assert poses.LAST_GEAR == poses.GEAR_COUNT
    assert poses.PICK_ANCHOR is poses.PICK_POSES[poses.LAST_GEAR - 1]
    assert poses.PLACE_ANCHOR is poses.PLACE_POSES[poses.LAST_GEAR - 1]
    assert poses.PICK_OFFSETS[poses.LAST_GEAR - 1] is None
    assert poses.PLACE_OFFSETS[poses.LAST_GEAR - 1] is None


def test_모든_테이블_길이가_같다():
    for table in (poses.PICK_POSES, poses.PLACE_POSES,
                  poses.PICK_OFFSETS, poses.PLACE_OFFSETS):
        assert len(table) == poses.GEAR_COUNT
    for pose in poses.PICK_POSES + poses.PLACE_POSES:
        assert len(pose) == 6
