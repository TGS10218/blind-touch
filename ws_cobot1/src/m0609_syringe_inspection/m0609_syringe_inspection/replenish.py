#!/usr/bin/env python3
"""3단계 양품 버퍼 트레이 자동 보충 모션 모듈.

`InspectionNode`에서 분리된 보충 전용 파지, 터치 검증, 회피 이송 및 삽입 로직을 담고 있습니다.
"""

import time
from typing import Optional

import rclpy

from m0609_syringe_inspection import contract, poses
from .discharge import (
    STIFFNESS,
    TARGET_GRIP_DZ,
    TransferNotReached,
    get_active_obstacles,
    plan_transfer,
)

#: 파지 터치 검증의 하강 속도 [mm/s]. Z 를 못 읽을 때 이동량을 시간으로 되짚는 데 쓴다.
GRIP_VERIFY_SPEED_MMS = 10.0


def touch_travel_mm(node, start_z: Optional[float], elapsed_s: float) -> float:
    """터치 검증에서 지금까지 내려온 거리 [mm]. 실측 Z 우선, 못 읽으면 시간 x 속도."""
    if start_z is not None:
        try:
            cur_z = node._read_tcp_z()
            if cur_z is not None:
                return abs(start_z - cur_z)
        except Exception:
            pass
    return elapsed_s * GRIP_VERIFY_SPEED_MMS


def verify_grip_by_touch(node, touch_dist_mm: float = 15.0, contact_force_n: float = 10.0) -> bool:
    """그리퍼가 닫힌 상태에서 Z축으로 눌러보아, 바닥 반력으로 파지 여부를 본다.

    실린지를 물고 있으면 하단 받침에 눌려 곧 반력이 뜬다. 헛물림이면
    끝까지 안 뜬다. 트레이가 실린지 하단만 잡아서 살짝 떠 있을 수 있으므로
    그만큼 여유를 두고 내려간다 (grip_verify_touch_mm).

    반력이 뜬 이동량을 로그에 남긴다.
    """
    if not node.force_logger or not node.dsr:
        return True

    if not node.force_logger.wait_for_force(timeout_sec=1.5):
        node.get_logger().warn("외력 실측 미수신으로 파지 터치 검증을 건너뜁니다.")
        return True

    init_f = node.force_logger.get_latest_force()
    fz0 = float(init_f[2])

    try:
        start_z = node._read_tcp_z()
    except Exception:
        start_z = None

    down = node.posx(0.0, 0.0, -touch_dist_mm, 0.0, 0.0, 0.0) if node.posx else [0.0, 0.0, -touch_dist_mm, 0.0, 0.0, 0.0]
    node.get_logger().info(
        f"  🔎 [파지 접촉 검증] -{touch_dist_mm:.1f}mm 터치 하강 (판정 기준: |ΔFz| >= {contact_force_n:.1f}N)..."
    )

    node.dsr.task_compliance_ctrl()
    node.dsr.set_stiffnessx(STIFFNESS, time=0.0)
    contact_detected = False
    try:
        node.dsr.amovel(
            down, vel=GRIP_VERIFY_SPEED_MMS, acc=30.0, radius=0.0,
            ref=node.dsr.DR_BASE, mod=node.dsr.DR_MV_MOD_REL,
        )

        t0 = time.time()
        limit = touch_dist_mm / GRIP_VERIFY_SPEED_MMS + 2.0
        time.sleep(0.05)
        travel_mm = 0.0
        while rclpy.ok() and not node._abort_flag.is_set():
            elapsed = time.time() - t0
            cur_f = node.force_logger.get_latest_force()
            dfz = abs(float(cur_f[2]) - fz0)

            # 접촉력 감지 시 즉시 정지
            if elapsed > 0.15 and dfz >= contact_force_n:
                node.force_logger.call_move_stop(stop_mode=1)
                contact_detected = True
                travel_mm = touch_travel_mm(node, start_z, elapsed)
                node.get_logger().info(
                    f"  ✅ [파지 확인 완료] 바닥 접촉력 감지 (|ΔFz|={dfz:.2f}N >= {contact_force_n:.1f}N) "
                    f"@ 하강 {travel_mm:.2f}mm / 한도 {touch_dist_mm:.1f}mm -> 실린지 파지 확인!"
                )
                break

            if elapsed > 0.15:
                try:
                    if node.dsr.check_motion() == node.dsr.DR_STATE_IDLE:
                        break
                except Exception:
                    pass

            if elapsed > limit:
                break

            time.sleep(0.01)

        if not contact_detected:
            travel_mm = touch_travel_mm(node, start_z, time.time() - t0)
            node.get_logger().warn(
                f"  ⚠ [파지 확인 실패] {travel_mm:.2f}mm 를 내려가는 동안 "
                f"|ΔFz| 가 {contact_force_n:.1f}N 에 닿지 않았습니다 "
                f"(한도 {touch_dist_mm:.1f}mm) -> 헛물림으로 봅니다."
            )

        node._wait_motion_idle(timeout_sec=3.0)
    finally:
        node.dsr.release_compliance_ctrl()

    return contact_detected


def grip_good_syringe(node, good_slot_idx: int) -> bool:
    """양품 슬롯으로 접근하여 외력을 감시하며 하강 파지. 걸림(>=25N) 감지 시 상공 복귀 후 False 반환."""
    g_cfg = node.poses_cfg.get("good_tray", {})
    g_orig = g_cfg.get("origin_pose", poses.DEFAULT_GOOD_ORIGIN)
    g_cols = g_cfg.get("cols", poses.DEFAULT_GOOD_COLS)
    g_dx = g_cfg.get("dx", poses.DEFAULT_GOOD_DX)
    g_dy = g_cfg.get("dy", poses.DEFAULT_GOOD_DY)

    good_approach = poses.calc_slot_pose(g_orig, slot_idx=good_slot_idx, cols=g_cols, dx=g_dx, dy=g_dy)
    good_grip = poses.offset_pose(good_approach, dz=TARGET_GRIP_DZ)

    p_good_app = node.posx(*good_approach) if node.posx else good_approach
    p_good_grip = node.posx(*good_grip) if node.posx else good_grip

    # 1-1. 양품 슬롯 상공 접근 & 그리퍼 열기
    node.dsr.movel(p_good_app, vel=node.approach_speed, acc=150.0)
    node._wait_motion_idle(timeout_sec=15.0)
    node.dsr.set_digital_output(1, 0)  # Gripper OPEN (DO1=0, DO2=1)
    node.dsr.set_digital_output(2, 1)
    time.sleep(0.8)

    # 1-2. 순응 제어 ON 상태로 외력 감시 하강 파지
    node.get_logger().info(
        f"  📍 [양품 파지 하강 (외력 감시)] 슬롯 {good_slot_idx+1} 목표: {good_grip[:3]} "
        f"(dz={TARGET_GRIP_DZ:.1f}mm) @ {node.grip_descend_speed:.0f}mm/s · 걸림 기준 |ΔFz| >= {node.grip_stuck_force_n:.1f}N"
    )
    if node.force_logger and not node.force_logger.wait_for_force(timeout_sec=2.0):
        node.get_logger().warn("외력 실측이 들어오지 않아 걸림 감지 없이 파지 하강합니다.")
    init_f = node.force_logger.get_latest_force() if node.force_logger else (0.0, 0.0, 0.0)
    fz0 = float(init_f[2])

    dist = abs(TARGET_GRIP_DZ)
    down = node.posx(0.0, 0.0, -dist, 0.0, 0.0, 0.0) if node.posx else [0.0, 0.0, -dist, 0.0, 0.0, 0.0]

    node.dsr.task_compliance_ctrl()
    node.dsr.set_stiffnessx(STIFFNESS, time=0.0)
    stuck = False
    try:
        node.dsr.amovel(
            down, vel=node.grip_descend_speed, acc=40.0, radius=0.0,
            ref=node.dsr.DR_BASE, mod=node.dsr.DR_MV_MOD_REL,
        )

        t0 = time.time()
        limit = dist / max(1.0, node.grip_descend_speed) + 5.0
        time.sleep(0.05)
        while rclpy.ok() and not node._abort_flag.is_set():
            elapsed = time.time() - t0
            cur_f = node.force_logger.get_latest_force() if node.force_logger else (0.0, 0.0, 0.0)
            dfz = abs(float(cur_f[2]) - fz0)

            # 초기 관성력 필터링 (0.3s) 후 걸림 감지
            if elapsed > 0.3 and dfz >= node.grip_stuck_force_n:
                if node.force_logger:
                    node.force_logger.call_move_stop(stop_mode=1)
                stuck = True
                node.get_logger().warn(
                    f"🚨 [양품 파지 걸림 감지] 슬롯 {good_slot_idx+1} |ΔFz|={dfz:.2f}N >= {node.grip_stuck_force_n:.1f}N -> 파지 중단 및 상공 복귀"
                )
                break

            if elapsed > 0.3:
                try:
                    if node.dsr.check_motion() == node.dsr.DR_STATE_IDLE:
                        break
                except Exception:
                    time.sleep(0.05)

            if elapsed > limit:
                node.get_logger().warn(f"  [양품 파지 하강 타임아웃] {limit:.1f}초 초과")
                if node.force_logger:
                    node.force_logger.call_move_stop(stop_mode=1)
                stuck = True
                break

            time.sleep(0.01)

        node._wait_motion_idle(timeout_sec=5.0)

        if not stuck:
            # 정상 하강 완료 -> 그리퍼 CLOSE
            node.dsr.set_digital_output(1, 1)  # Gripper CLOSE (DO1=1, DO2=0)
            node.dsr.set_digital_output(2, 0)
            time.sleep(0.8)

            # 파지 확인 (Grip Contact Touch)
            if node.grip_verify_enable:
                gripped = verify_grip_by_touch(node, node.grip_verify_touch_mm, node.grip_verify_force_n)
                if not gripped:
                    node.get_logger().warn(
                        f"🚨 [헛물림 감지] 양품 슬롯 {good_slot_idx+1} 바닥 접촉 외력 없음 (실린지 부재) -> 그리퍼 열고 상공 복귀"
                    )
                    node.dsr.set_digital_output(1, 0)  # Gripper OPEN
                    node.dsr.set_digital_output(2, 1)
                    time.sleep(0.3)
                    stuck = True
    finally:
        node.dsr.release_compliance_ctrl()

    # 1-3. 양품 슬롯 상공 복귀 (p_good_app)
    node.get_logger().info(f"  📍 [양품 슬롯 수직 인출/복귀] 상공 복귀: {good_approach[:3]}")
    node.dsr.movel(p_good_app, vel=node.lift_speed, acc=150.0)
    node._wait_reach_target(good_approach, tol_z=2.5, timeout_sec=5.0)

    return not stuck


def transfer_and_insert_replenish(node, good_slot_idx: int, target_inspect_slot: int):
    """양품 파지 완료 후 검사 트레이 슬롯으로 회피 이송 및 순응 삽입."""
    g_cfg = node.poses_cfg.get("good_tray", {})
    good_approach = poses.calc_slot_pose(
        g_cfg.get("origin_pose", poses.DEFAULT_GOOD_ORIGIN),
        slot_idx=good_slot_idx,
        cols=g_cfg.get("cols", poses.DEFAULT_GOOD_COLS),
        dx=g_cfg.get("dx", poses.DEFAULT_GOOD_DX),
        dy=g_cfg.get("dy", poses.DEFAULT_GOOD_DY),
    )

    i_cfg = node.poses_cfg.get("inspect_tray", {})
    inspect_approach = poses.calc_slot_pose(
        i_cfg.get("origin_pose", poses.DEFAULT_INSPECT_ORIGIN),
        slot_idx=target_inspect_slot,
        cols=i_cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
        dx=i_cfg.get("dx", poses.DEFAULT_INSPECT_DX),
        dy=i_cfg.get("dy", poses.DEFAULT_INSPECT_DY),
    )
    inspect_insert = poses.offset_pose(inspect_approach, dz=TARGET_GRIP_DZ)

    p_insp_app = node.posx(*inspect_approach) if node.posx else inspect_approach
    p_insp_ins = node.posx(*inspect_insert) if node.posx else inspect_insert

    # A* & 가시선(Line-of-Sight) 스무딩 최단 회피 경로 생성 (양품 -> 검사 슬롯)
    obstacles = get_active_obstacles(node)
    try:
        replenish_waypoints = plan_transfer(
            node,
            good_approach, inspect_approach, obstacles,
            f"보충 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1}",
            start_escape=poses.escape_direction(
                good_slot_idx,
                g_cfg.get("rows", poses.DEFAULT_GOOD_ROWS),
                g_cfg.get("cols", poses.DEFAULT_GOOD_COLS),
            ),
            goal_escape=poses.escape_direction(
                target_inspect_slot,
                i_cfg.get("rows", poses.DEFAULT_INSPECT_ROWS),
                i_cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
            ),
        )
    except poses.NoPathFound as exc:
        node.get_logger().error(
            f"보충 경로 산출 실패 — 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1}: {exc}"
        )
        node._report_state(
            contract.STATE_ERROR, phase=3, slot_idx=target_inspect_slot,
            message=f"보충 회피 경로 없음: {exc}",
        )
        raise
    node.get_logger().info(
        f"  [A* & LOS 최단 보충 경로] 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1} 총 {len(replenish_waypoints)}개 웨이포인트 산출 완료."
    )

    # 바둑판 안전 복도 이송 및 검사 트레이 순응 삽입
    r_move_wps = replenish_waypoints[1:] if len(replenish_waypoints) > 1 else replenish_waypoints
    r_radii = poses.calc_blend_radii(replenish_waypoints)
    node.get_logger().info(f"  -> [moveb 안전 복도 세그먼트 이동 시작 ({len(replenish_waypoints)}점, 블렌드 반경 {r_radii})]")
    r_seg_list = []
    for i, wp in enumerate(r_move_wps):
        p = node.posx(*wp) if node.posx else wp
        rad = r_radii[i] if i < len(r_radii) else 0.0
        if node.posb:
            r_seg_list.append(node.posb(node.DR_LINE, p, radius=rad))
        else:
            r_seg_list.append(p)

    blend_ok = all(v > 0.0 for v in r_radii[:-1]) if len(r_radii) > 1 else True
    if len(r_seg_list) >= 2 and blend_ok and hasattr(node.dsr, "moveb") and node.posb:
        node.dsr.moveb(r_seg_list, vel=node.transfer_speed, acc=90.0)
    else:
        for wp in r_move_wps:
            p_wp = node.posx(*wp) if node.posx else wp
            node.dsr.movel(p_wp, vel=node.transfer_speed, acc=90.0)

    node._wait_motion_idle(timeout_sec=15.0)

    if r_move_wps and not node._wait_reach_target(r_move_wps[-1], tol_xy=8.0, tol_z=8.0, timeout_sec=0.5):
        msg = "이송 경로 미도달 — moveb 가 거부됐을 수 있습니다(블렌드 반경/특이점)"
        node.get_logger().error(f"🚨 {msg}. 직선 이동이 장애물을 관통하므로 공정을 멈춥니다.")
        node._report_state(
            contract.STATE_ERROR, phase=3, slot_idx=target_inspect_slot, message=msg,
        )
        raise TransferNotReached(msg)

    # 순응 제어 ON 상태로 삽입
    node.get_logger().info(f"  📍 [검사 슬롯 삽입 하강 (순응 ON)] 목표: {inspect_insert[:3]} (dz={TARGET_GRIP_DZ:.1f}mm)")
    node.dsr.task_compliance_ctrl()
    node.dsr.set_stiffnessx([500.0, 500.0, 500.0, 20.0, 20.0, 20.0])  # 삽입 순응 유연 강성
    try:
        if node.insert_search_enable:
            entry_pose = poses.offset_pose(inspect_insert, dz=node.insert_search_entry_mm)
            p_entry = node.posx(*entry_pose) if node.posx else entry_pose
            node.dsr.movel(p_entry, vel=15.0, acc=20.0)
            node._wait_motion_idle(timeout_sec=15.0)
            node._insert_into_slot(inspect_insert)
        else:
            node.dsr.movel(p_insp_ins, vel=15.0, acc=20.0)
            node._wait_motion_idle(timeout_sec=15.0)

        node.dsr.set_digital_output(1, 0)  # Gripper OPEN (DO1=0, DO2=1)
        node.dsr.set_digital_output(2, 1)
        time.sleep(0.5)
    finally:
        node.dsr.release_compliance_ctrl()

    # 상공 복귀
    node.dsr.movel(p_insp_app, vel=node.lift_speed, acc=150.0)
    node._wait_reach_target(inspect_approach, tol_z=2.5, timeout_sec=5.0)


def execute_replenish(node, good_slot_idx: int, target_inspect_slot: int):
    """3단계 보충의 모의·위치 검증 전용 경로."""
    if node.dry_run:
        dwell = node.dwell_time_sec if node.position_test_mode else 0.5
        node.get_logger().info(f"[Dry-Run] 양품슬롯 {good_slot_idx} -> 검사슬롯 {target_inspect_slot} 보충 모의 진행 (체류: {dwell}s)")
        time.sleep(dwell)
        return

    g_cfg = node.poses_cfg.get("good_tray", {})
    good_approach = poses.calc_slot_pose(
        g_cfg.get("origin_pose", poses.DEFAULT_GOOD_ORIGIN),
        slot_idx=good_slot_idx,
        cols=g_cfg.get("cols", poses.DEFAULT_GOOD_COLS),
        dx=g_cfg.get("dx", poses.DEFAULT_GOOD_DX),
        dy=g_cfg.get("dy", poses.DEFAULT_GOOD_DY),
    )
    i_cfg = node.poses_cfg.get("inspect_tray", {})
    inspect_approach = poses.calc_slot_pose(
        i_cfg.get("origin_pose", poses.DEFAULT_INSPECT_ORIGIN),
        slot_idx=target_inspect_slot,
        cols=i_cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
        dx=i_cfg.get("dx", poses.DEFAULT_INSPECT_DX),
        dy=i_cfg.get("dy", poses.DEFAULT_INSPECT_DY),
    )
    p_good_app = node.posx(*good_approach) if node.posx else good_approach
    p_insp_app = node.posx(*inspect_approach) if node.posx else inspect_approach

    obstacles = get_active_obstacles(node)
    try:
        replenish_waypoints = plan_transfer(
            node,
            good_approach, inspect_approach, obstacles,
            f"보충 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1}",
            start_escape=poses.escape_direction(
                good_slot_idx,
                g_cfg.get("rows", poses.DEFAULT_GOOD_ROWS),
                g_cfg.get("cols", poses.DEFAULT_GOOD_COLS),
            ),
            goal_escape=poses.escape_direction(
                target_inspect_slot,
                i_cfg.get("rows", poses.DEFAULT_INSPECT_ROWS),
                i_cfg.get("cols", poses.DEFAULT_INSPECT_COLS),
            ),
        )
    except poses.NoPathFound as exc:
        node.get_logger().error(
            f"보충 경로 산출 실패 — 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1}: {exc}"
        )
        node._report_state(
            contract.STATE_ERROR, phase=3, slot_idx=target_inspect_slot,
            message=f"보충 회피 경로 없음: {exc}",
        )
        raise
    node.get_logger().info(
        f"  [A* & LOS 최단 보충 경로] 양품 {good_slot_idx+1} -> 검사 {target_inspect_slot+1} 총 {len(replenish_waypoints)}개 웨이포인트 산출 완료."
    )

    if node.position_test_mode:
        node.get_logger().info(f"📍 [3단계 보충 검증] 양품 슬롯 {good_slot_idx+1} 상공 이동...")
        node.dsr.movel(p_good_app, vel=node.approach_speed, acc=150.0)
        if abs(node.test_mode_z_offset) > 0.1:
            p_test_good = node.posx(*poses.offset_pose(good_approach, dz=node.test_mode_z_offset)) if node.posx else poses.offset_pose(good_approach, dz=node.test_mode_z_offset)
            node.dsr.movel(p_test_good, vel=20.0, acc=40.0)

        time.sleep(node.dwell_time_sec)
        try:
            cur_posx, _ = node.dsr.get_current_posx(ref=node.dsr.DR_BASE)
            if cur_posx and len(cur_posx) >= 3:
                node.get_logger().info(
                    f"📍 [양품 슬롯 {good_slot_idx+1} 위치 검증 (Z오프셋: {node.test_mode_z_offset:+.1f}mm)] 목표: {good_approach[:3]} | 실측: {cur_posx[:3]}"
                )
        except Exception as exc:
            node.get_logger().warn(f"양품 슬롯 위치 조회 실패: {exc}")

        node.dsr.set_digital_output(1, 1)  # Gripper CLOSE (모의)
        node.dsr.set_digital_output(2, 0)
        time.sleep(0.5)

        if abs(node.test_mode_z_offset) > 0.1:
            node.dsr.movel(p_good_app, vel=20.0, acc=40.0)

        r_move_wps = replenish_waypoints[1:] if len(replenish_waypoints) > 1 else replenish_waypoints
        r_radii = poses.calc_blend_radii(replenish_waypoints)
        node.get_logger().info(f"  -> [moveb 안전 복도 세그먼트 이동 시작 ({len(replenish_waypoints)}점, 블렌드 반경 {r_radii})]")
        r_seg_list = []
        for i, wp in enumerate(r_move_wps):
            p = node.posx(*wp) if node.posx else wp
            rad = r_radii[i] if i < len(r_radii) else 0.0
            if node.posb:
                r_seg_list.append(node.posb(node.DR_LINE, p, radius=rad))
            else:
                r_seg_list.append(p)

        blend_ok = all(v > 0.0 for v in r_radii[:-1]) if len(r_radii) > 1 else True
        if len(r_seg_list) >= 2 and blend_ok and hasattr(node.dsr, "moveb") and node.posb:
            node.dsr.moveb(r_seg_list, vel=node.transfer_speed, acc=90.0)
        else:
            for wp in r_move_wps:
                p_wp = node.posx(*wp) if node.posx else wp
                node.dsr.movel(p_wp, vel=node.transfer_speed, acc=90.0)

        node._wait_motion_idle(timeout_sec=15.0)

        if r_move_wps and not node._wait_reach_target(r_move_wps[-1], tol_xy=8.0, tol_z=8.0, timeout_sec=0.5):
            msg = "이송 경로 미도달 — moveb 가 거부됐을 수 있습니다(블렌드 반경/특이점)"
            node.get_logger().error(f"🚨 {msg}. 직선 이동이 장애물을 관통하므로 공정을 멈춥니다.")
            node._report_state(
                contract.STATE_ERROR, phase=3, slot_idx=target_inspect_slot, message=msg,
            )
            raise TransferNotReached(msg)

        if abs(node.test_mode_z_offset) > 0.1:
            p_test_ins = node.posx(*poses.offset_pose(inspect_approach, dz=node.test_mode_z_offset)) if node.posx else poses.offset_pose(inspect_approach, dz=node.test_mode_z_offset)
            node.dsr.movel(p_test_ins, vel=20.0, acc=40.0)

        time.sleep(node.dwell_time_sec)
        try:
            cur_posx, _ = node.dsr.get_current_posx(ref=node.dsr.DR_BASE)
            if cur_posx and len(cur_posx) >= 3:
                node.get_logger().info(
                    f"📍 [검사 슬롯 {target_inspect_slot+1} 보충 위치 검증 (Z오프셋: {node.test_mode_z_offset:+.1f}mm)] 목표: {inspect_approach[:3]} | 실측: {cur_posx[:3]}"
                )
        except Exception as exc:
            node.get_logger().warn(f"검사 슬롯 위치 조회 실패: {exc}")

        node.dsr.set_digital_output(1, 0)  # Gripper OPEN (모의)
        node.dsr.set_digital_output(2, 1)
        time.sleep(0.5)

        if abs(node.test_mode_z_offset) > 0.1:
            node.dsr.movel(p_insp_app, vel=20.0, acc=40.0)
        return

    node.get_logger().error(
        "보충 모의 함수가 실제 공정 모드로 불렸습니다 — 호출부를 확인하세요."
    )
