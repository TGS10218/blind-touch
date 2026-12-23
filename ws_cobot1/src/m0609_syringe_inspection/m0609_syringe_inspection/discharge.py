#!/usr/bin/env python3
"""2단계 불량품 피킹 및 대상 박스(재활용/폐기) 배출 모션 모듈.

`InspectionNode`에서 분리된 배출 전용 궤적 계획 및 실행 로직을 담고 있습니다.
"""

import time
from typing import List, Optional, Tuple

from m0609_syringe_inspection import contract, poses

#: 순응 제어 강성 [N/m, N/m, N/m, Nm/rad, Nm/rad, Nm/rad]
STIFFNESS = [500.0, 500.0, 1000.0, 200.0, 200.0, 200.0]

#: 완전 삽입 시 파지 기준 깊이 [mm].
TARGET_GRIP_DZ = -133.2



class TransferNotReached(RuntimeError):
    """moveb 이 조용히 실패해 목표에 도달하지 못했을 때."""


def get_active_obstacles(node) -> List[Tuple[float, float]]:
    """현재 작업 공간에서 실제로 실린지가 꽂혀 있는 슬롯 좌표들을 장애물로 수집."""
    obstacles: List[Tuple[float, float]] = []

    # 1. 양품 트레이 (현재 남아있는 양품 슬롯: good_tray_ptr 부터 끝까지)
    g_cfg = node.poses_cfg.get("good_tray", {})
    g_orig = g_cfg.get("origin_pose", poses.DEFAULT_GOOD_ORIGIN)
    g_cols = g_cfg.get("cols", poses.DEFAULT_GOOD_COLS)
    g_dx = g_cfg.get("dx", poses.DEFAULT_GOOD_DX)
    g_dy = g_cfg.get("dy", poses.DEFAULT_GOOD_DY)
    start_ptr = getattr(node.manager, "good_tray_ptr", 0)
    for s_idx in range(start_ptr, node.good_tray_size):
        p = poses.calc_slot_pose(g_orig, s_idx, cols=g_cols, dx=g_dx, dy=g_dy)
        obstacles.append((p[0], p[1]))

    # 2. 검사 트레이 (현재 배출되어 비어있는 슬롯 제외)
    i_cfg = node.poses_cfg.get("inspect_tray", {})
    i_orig = i_cfg.get("origin_pose", poses.DEFAULT_INSPECT_ORIGIN)
    i_cols = i_cfg.get("cols", poses.DEFAULT_INSPECT_COLS)
    i_dx = i_cfg.get("dx", poses.DEFAULT_INSPECT_DX)
    i_dy = i_cfg.get("dy", poses.DEFAULT_INSPECT_DY)
    empty_slots = set(node.manager.get_empty_slots()) if hasattr(node.manager, "get_empty_slots") else set()
    for s_idx in range(node.inspect_tray_size):
        if s_idx in empty_slots:
            continue
        p = poses.calc_slot_pose(i_orig, s_idx, cols=i_cols, dx=i_dx, dy=i_dy)
        obstacles.append((p[0], p[1]))

    return obstacles


def plan_transfer(node, start_pose, goal_pose, obstacles, label: str, **kw):
    """전 마진으로 먼저 계획하고, 길이 없으면 축소 마진으로 다시 계산한다.

    검사 두 열 간격(70.5mm)은 전 마진(반폭 46)으로는 통로가 안 나온다.
    3행 이상 트레이의 가운데 행 + 바깥 열 슬롯은 y 로도(이웃 35mm)
    x 바깥으로도(도달 한계) 못 나가서 경로가 아예 없다. 그런 슬롯만
    축소 마진으로 열 사이 중앙을 지난다.

    축소 마진 경로는 여유가 크게 줄어드므로 반드시 경고를 남긴다.
    """
    try:
        return poses.plan_astar_los_path(
            start_pose, goal_pose, obstacles=obstacles,
            bounds=node.path_bounds, **kw
        )
    except poses.NoPathFound:
        pass

    path = poses.plan_astar_los_path(
        start_pose, goal_pose, obstacles=obstacles,
        half=node.path_fallback_half, bounds=node.path_bounds, **kw
    )
    node.get_logger().warn(
        f"⚠ [{label}] 전 마진(반폭 {poses.CARRY_KEEP_OUT_HALF:.1f}mm) 경로가 없어 "
        f"축소 마진(반폭 {node.path_fallback_half:.1f}mm)으로 재계획했습니다. "
        "장애물과의 간격이 좁으므로 실기 궤적을 확인하세요."
    )
    return path


def run_posj_path(node, joints: List[List[float]], label: str,
                  max_deg: float = 120.0, vel: float = 60.0, acc: float = 100.0):
    """관절 경로를 순서대로 movej 로 이동한다.

    현재 자세에서 첫 번째 관절까지, 그리고 각 점 사이의 최대 회전각을 검사해
    이상하게 꼬인 경로가 실행되는 것을 막는다.
    """
    if not joints:
        return
    res = node.dsr.get_current_posj() if node.dsr else None
    cur_posj = res if (res and res != -1) else None
    prev = cur_posj if cur_posj else None

    for i, j in enumerate(joints):
        if prev:
            diff = max(abs(a - b) for a, b in zip(prev, j))
            if diff > max_deg:
                msg = f"[{label}] {i+1}번째 관절각 변화({diff:.1f}°)가 상한({max_deg}°)을 초과했습니다"
                node.get_logger().error(f"🚨 {msg} — 모션을 중단합니다.")
                raise RuntimeError(msg)
        pj = node.posj(*j) if node.posj else j
        node.dsr.movej(pj, vel=vel, acc=acc)
        node._wait_motion_idle(timeout_sec=15.0)
        prev = j


def box_posj(node, box_cfg: dict, key: str, with_standby: bool) -> List[List[float]]:
    """박스 설정에서 관절 경로를 읽어온다.

    poses.yaml 에 키가 없으면 (이전 설정) 빈 리스트를 돌려주고,
    호출부는 기존 Cartesian 이동으로 물러선다.
    with_standby=True 면 경로 끝에 standby_posj 를 붙여 안전 대기 자세로 복귀시킨다.
    """
    raw = box_cfg.get(key)
    if not raw:
        return []
    path = [list(j) for j in raw]
    if with_standby and hasattr(node, "standby_posj") and node.standby_posj:
        path.append(list(node.standby_posj))
    return path


def execute_discharge(node, slot_idx: int, destination: str) -> bool:
    """2단계: 불량품 피킹 및 대상 박스 배출 모션.

    Returns:
        실린지를 실제로 물어 박스까지 보냈으면 True. 헛물림이면 False —
        그때 실린지는 슬롯에 그대로 남아 있으므로, 부르는 쪽이 슬롯을
        비었다고 표시하면 안 된다 (3단계가 그 위에 양품을 또 꽂는다).
    """
    if node.dry_run:
        dwell = node.dwell_time_sec if node.position_test_mode else 0.5
        node.get_logger().info(f"[Dry-Run] 슬롯 {slot_idx} 불량품 피킹 -> {destination} 배출 모의 진행 (체류: {dwell}s)")
        time.sleep(dwell)
        return True

    cfg = node.poses_cfg.get("inspect_tray", {})
    inspect_approach = poses.calc_slot_pose(
        cfg.get("origin_pose", poses.DEFAULT_INSPECT_ORIGIN),
        slot_idx=slot_idx,
        cols=cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
        dx=cfg.get("dx", poses.DEFAULT_INSPECT_DX),
        dy=cfg.get("dy", poses.DEFAULT_INSPECT_DY),
    )
    # 실측 stop_z(정지 Z 변위) 조회 및 파지 높이 동적 계산
    res = node.manager.inspect_results.get(slot_idx, {})
    assembly_stop_z = res.get("assembly_stop_z")
    if assembly_stop_z is not None:
        measured_stop_z = float(assembly_stop_z)
        first = res.get("stop_z")
        depth_src = ("강제 조립 후 (1단계 "
                     + (f"{float(first):.2f}mm)" if first is not None else "미측정)"))
    else:
        measured_stop_z = res.get("stop_z")
        depth_src = "1단계 실측"

    if measured_stop_z is None:
        measured_stop_z = poses.GRIP_DEPTH_OFFSET
        depth_src = "1단계 미측정 -> 티칭 기본값"
        node.get_logger().warn(
            f"  [1단계 실측 없음] 슬롯 {slot_idx+1} stop_z 미측정 -> 파지 깊이를 "
            f"티칭 기본값 {poses.GRIP_DEPTH_OFFSET:.1f}mm 기준으로 얕게 잡습니다."
        )
    grip_dz = measured_stop_z - 20.0
    inspect_grip = poses.offset_pose(inspect_approach, dz=grip_dz)
    node.get_logger().info(
        f"  [{depth_src} 연동] 불량 슬롯 {slot_idx+1} 정지 dz={measured_stop_z:.2f}mm -> "
        f"파지 깊이 dz={grip_dz:.2f}mm 목표: {inspect_grip[:3]} @ {node.grip_descend_speed:.0f}mm/s"
    )

    if destination == contract.DEST_RECYCLE_BOX:
        box_cfg = node.poses_cfg.get("recycle_box", {})
        box_via = box_cfg.get("via_pose", poses.DEFAULT_RECYCLE_VIA)
        box_drop = box_cfg.get("drop_pose", poses.DEFAULT_RECYCLE_BOX)
    else:
        box_cfg = node.poses_cfg.get("discard_box", {})
        box_via = box_cfg.get("via_pose", poses.DEFAULT_DISCARD_VIA)
        box_drop = box_cfg.get("drop_pose", poses.DEFAULT_DISCARD_BOX)

    # via 이후 배출·복귀는 관절 좌표로 간다 (poses.yaml SSOT)
    drop_posj = box_posj(node, box_cfg, "drop_posj", with_standby=False)
    return_posj = box_posj(node, box_cfg, "return_posj", with_standby=True)

    p_app = node.posx(*inspect_approach) if node.posx else inspect_approach
    p_grip = node.posx(*inspect_grip) if node.posx else inspect_grip
    p_via = node.posx(*box_via) if node.posx else box_via
    p_drop = node.posx(*box_drop) if node.posx else box_drop

    # A* & 가시선(Line-of-Sight) 스무딩 최단 회피 경로 생성
    obstacles = get_active_obstacles(node)
    i_rows = cfg.get("rows", poses.DEFAULT_INSPECT_ROWS)
    i_cols = cfg.get("cols", poses.DEFAULT_INSPECT_COLS)
    try:
        discharge_waypoints = plan_transfer(
            node,
            inspect_approach, box_via, obstacles,
            f"배출 슬롯 {slot_idx+1} -> {destination}",
            start_escape=poses.escape_direction(slot_idx, i_rows, i_cols),
        )
    except poses.NoPathFound as exc:
        node.get_logger().error(f"배출 경로 산출 실패 — 슬롯 {slot_idx+1} -> {destination}: {exc}")
        node._report_state(
            contract.STATE_ERROR, phase=2, slot_idx=slot_idx,
            message=f"배출 회피 경로 없음: {exc}",
        )
        raise
    node.get_logger().info(
        f"  [A* & LOS 최단 배출 경로] 슬롯 {slot_idx+1} -> {destination} 총 {len(discharge_waypoints)}개 웨이포인트 산출 완료."
    )

    if node.position_test_mode:
        # [위치 검증 모드]: 파지 하강 없이 상공/근접 궤적 및 박스 위치만 안전 검증
        node.get_logger().info(f"📍 [2단계 배출 검증] 슬롯 {slot_idx+1} 상공 이동...")
        node.dsr.movel(p_app, vel=node.approach_speed, acc=150.0)
        node._wait_motion_idle(timeout_sec=20.0)
        if abs(node.test_mode_z_offset) > 0.1:
            p_test_g = node.posx(*poses.offset_pose(inspect_approach, dz=node.test_mode_z_offset)) if node.posx else poses.offset_pose(inspect_approach, dz=node.test_mode_z_offset)
            node.dsr.movel(p_test_g, vel=20.0, acc=40.0)
            node._wait_motion_idle(timeout_sec=20.0)

        node.dsr.set_digital_output(1, 0)  # Gripper OPEN
        node.dsr.set_digital_output(2, 1)
        time.sleep(node.dwell_time_sec)

        node.dsr.set_digital_output(1, 1)  # Gripper CLOSE
        node.dsr.set_digital_output(2, 0)
        time.sleep(0.5)

        if abs(node.test_mode_z_offset) > 0.1:
            node.dsr.movel(p_app, vel=20.0, acc=40.0)

        move_wps = discharge_waypoints[1:] if len(discharge_waypoints) > 1 else discharge_waypoints
        radii = poses.calc_blend_radii(discharge_waypoints)
        node.get_logger().info(f"  -> [moveb 회피 세그먼트 이동 시작 ({len(discharge_waypoints)}점, 블렌드 반경 {radii})]")
        seg_list = []
        for i, wp in enumerate(move_wps):
            p = node.posx(*wp) if node.posx else wp
            rad = radii[i] if i < len(radii) else 0.0
            if node.posb:
                seg_list.append(node.posb(node.DR_LINE, p, radius=rad))
            else:
                seg_list.append(p)

        blend_ok = all(v > 0.0 for v in radii[:-1]) if len(radii) > 1 else True
        if len(seg_list) >= 2 and blend_ok and hasattr(node.dsr, "moveb") and node.posb:
            node.dsr.moveb(seg_list, vel=node.transfer_speed, acc=90.0)
        else:
            for wp in move_wps:
                p_wp = node.posx(*wp) if node.posx else wp
                node.dsr.movel(p_wp, vel=node.transfer_speed, acc=90.0)

        node._wait_motion_idle(timeout_sec=15.0)

        if move_wps and not node._wait_reach_target(move_wps[-1], tol_xy=8.0, tol_z=8.0, timeout_sec=0.5):
            msg = "이송 경로 미도달 — moveb 가 거부됐을 수 있습니다(블렌드 반경/특이점)"
            node.get_logger().error(f"🚨 {msg}. 직선 이동이 장애물을 관통하므로 공정을 멈춥니다.")
            node._report_state(
                contract.STATE_ERROR, phase=2, slot_idx=slot_idx, message=msg,
            )
            raise TransferNotReached(msg)

        if drop_posj:
            run_posj_path(node, drop_posj, f"{destination} 배출 위치")
        else:
            node.get_logger().warn(f"{destination} 의 drop_posj 가 없어 drop_pose 로 갑니다.")
            node.dsr.movel(p_drop, vel=node.transfer_speed, acc=90.0)
            node._wait_motion_idle(timeout_sec=15.0)
        time.sleep(node.dwell_time_sec)
        try:
            cur_posx, _ = node.dsr.get_current_posx(ref=node.dsr.DR_BASE)
            if cur_posx and len(cur_posx) >= 3:
                node.get_logger().info(
                    f"📍 [{destination} 배출 위치 검증] 목표(drop_pose): {box_drop[:3]} | 실측: {cur_posx[:3]}"
                )
        except Exception as exc:
            node.get_logger().warn(f"박스 위치 조회 실패: {exc}")

        node.dsr.set_digital_output(1, 0)  # Gripper OPEN
        node.dsr.set_digital_output(2, 1)
        time.sleep(0.5)

        if return_posj:
            run_posj_path(node, return_posj, f"{destination} 복귀")
        else:
            node.dsr.movel(p_via, vel=node.transfer_speed, acc=90.0)
            node._wait_motion_idle(timeout_sec=15.0)
        time.sleep(0.5)
        return True

    # [실제 공정 모드]: 실제 하강 파지 및 배출
    node.dsr.movel(p_app, vel=node.approach_speed, acc=150.0)
    node._wait_motion_idle(timeout_sec=15.0)
    node.dsr.set_digital_output(1, 0)  # Gripper OPEN (DO1=0, DO2=1)
    node.dsr.set_digital_output(2, 1)
    time.sleep(1.0)

    # 2. 순응 제어 ON 상태로 하강 파지
    node.dsr.task_compliance_ctrl()
    node.dsr.set_stiffnessx(STIFFNESS, time=0.0)
    gripped = True
    try:
        node.dsr.movel(p_grip, vel=node.grip_descend_speed, acc=40.0)
        node._wait_motion_idle(timeout_sec=20.0)
        node.dsr.set_digital_output(1, 1)  # Gripper CLOSE (DO1=1, DO2=0)
        node.dsr.set_digital_output(2, 0)
        time.sleep(0.8)

        shallow_mm = max(0.0, abs(TARGET_GRIP_DZ) - abs(grip_dz))
        verify_touch_mm = node.grip_verify_touch_mm + shallow_mm
        if shallow_mm > 0.5:
            node.get_logger().info(
                f"  🔎 [파지 확인 깊이 보정] 파지 dz={grip_dz:.2f}mm 가 티칭 깊이 "
                f"{TARGET_GRIP_DZ:.1f}mm 보다 {shallow_mm:.2f}mm 얕습니다 -> "
                f"터치 {node.grip_verify_touch_mm:.1f} -> {verify_touch_mm:.1f}mm "
                "(덜 눌린 실린지를 끝까지 눌러 바닥을 짚게 한다)"
            )
        if node.grip_verify_enable:
            gripped = node._verify_grip_by_touch(verify_touch_mm, node.grip_verify_force_n)
            if not gripped:
                node.get_logger().warn(
                    f"🚨 [불량품 헛물림 감지] 검사 슬롯 {slot_idx+1} 바닥 접촉 외력 없음 (실린지 부재) -> 배출 박스 이송 생략 및 상공 복귀"
                )
                node.dsr.set_digital_output(1, 0)  # Gripper OPEN
                node.dsr.set_digital_output(2, 1)
                time.sleep(0.3)
    finally:
        node.dsr.release_compliance_ctrl()

    # 3. 슬롯 상공으로 100% 수직 직선 상승 (Z축 독립 인출)
    node.get_logger().info(f"  📍 [슬롯 수직 인출] 상공 복귀: {inspect_approach[:3]}")
    node.dsr.movel(p_app, vel=node.lift_speed, acc=150.0)
    node._wait_reach_target(inspect_approach, tol_z=2.5, timeout_sec=5.0)

    if not gripped:
        return False

    # 4. 바둑판 회피 웨이포인트 moveb 연속 세그먼트 추종
    move_wps = discharge_waypoints[1:] if len(discharge_waypoints) > 1 else discharge_waypoints
    radii = poses.calc_blend_radii(discharge_waypoints)
    node.get_logger().info(f"  -> [moveb 회피 세그먼트 이동 시작 ({len(discharge_waypoints)}점, 블렌드 반경 {radii})]")
    seg_list = []
    for i, wp in enumerate(move_wps):
        p = node.posx(*wp) if node.posx else wp
        rad = radii[i] if i < len(radii) else 0.0
        if node.posb:
            seg_list.append(node.posb(node.DR_LINE, p, radius=rad))
        else:
            seg_list.append(p)

    blend_ok = all(v > 0.0 for v in radii[:-1]) if len(radii) > 1 else True
    if len(seg_list) >= 2 and blend_ok and hasattr(node.dsr, "moveb") and node.posb:
        node.dsr.moveb(seg_list, vel=node.transfer_speed, acc=90.0)
    else:
        for wp in move_wps:
            p_wp = node.posx(*wp) if node.posx else wp
            node.dsr.movel(p_wp, vel=node.transfer_speed, acc=90.0)

    node._wait_motion_idle(timeout_sec=15.0)

    if move_wps and not node._wait_reach_target(move_wps[-1], tol_xy=8.0, tol_z=8.0, timeout_sec=0.5):
        msg = "이송 경로 미도달 — moveb 가 거부됐을 수 있습니다(블렌드 반경/특이점)"
        node.get_logger().error(f"🚨 {msg}. 직선 이동이 장애물을 관통하므로 공정을 멈춥니다.")
        node._report_state(
            contract.STATE_ERROR, phase=2, slot_idx=slot_idx, message=msg,
        )
        raise TransferNotReached(msg)

    # 5. 배출 위치로 (관절 좌표)
    if drop_posj:
        run_posj_path(node, drop_posj, f"{destination} 배출 위치")
    else:
        node.get_logger().warn(f"{destination} 의 drop_posj 가 없어 drop_pose 로 갑니다.")
        node.dsr.movel(p_drop, vel=node.transfer_speed, acc=90.0)
        node._wait_motion_idle(timeout_sec=15.0)

    # 6. 배출 (그리퍼 열기)
    node.dsr.set_digital_output(1, 0)  # Gripper OPEN
    node.dsr.set_digital_output(2, 1)
    time.sleep(0.5)

    # 7. 복귀 (관절 좌표, 마지막은 standby)
    if return_posj:
        run_posj_path(node, return_posj, f"{destination} 복귀")
    else:
        node.dsr.movel(p_via, vel=node.transfer_speed, acc=90.0)
        node._wait_motion_idle(timeout_sec=15.0)
    time.sleep(0.5)
    return True
