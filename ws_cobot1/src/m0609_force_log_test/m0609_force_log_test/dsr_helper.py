#!/usr/bin/env python3
"""두산 M0609 로봇 제어 및 DSR_ROBOT2 초기화 헬퍼 모듈."""

import time
import rclpy
from rclpy.node import Node

ROBOT_ID = "dsr01"
ROBOT_MODEL = "m0609"


class DsrImportError(RuntimeError):
    """DSR_ROBOT2 / DR_common2 임포트 실패 시 발생하는 예외."""


def init_dsr_env(node: Node, robot_id: str = ROBOT_ID, robot_model: str = ROBOT_MODEL):
    """DR_init 모듈에 노드와 로봇 ID/모델을 등록한다."""
    try:
        import DR_init
        DR_init.__dsr__node = node
        DR_init.__dsr__id = robot_id
        DR_init.__dsr__model = robot_model
    except ImportError as exc:
        raise DsrImportError(f"DR_init 모듈을 찾을 수 없습니다: {exc}") from exc


def create_robot_node(node_name: str, robot_id: str = ROBOT_ID, robot_model: str = ROBOT_MODEL) -> Node:
    """ROS 2 노드를 생성하고 DSR_ROBOT2 연동을 위해 DR_init에 등록한다."""
    node = rclpy.create_node(node_name, namespace=robot_id)
    init_dsr_env(node, robot_id=robot_id, robot_model=robot_model)
    return node


def wait_for_controller(node: Node, robot_id: str = ROBOT_ID, timeout: float = 30.0) -> bool:
    """브링업의 dsr_controller2 가 올라올 때까지 기다린다.

    **서비스 이름이 아니라 노드가 살아 있는지를 본다.** 서비스 이름은 노드가
    죽은 뒤에도 한동안 그래프에 남는다(유령 항목). 이름만 보고 판단하면
    브링업이 꺼져 있는데도 통과해버리고, 그 다음 단계에서 원인을 알기 어려운
    형태로 실패한다 — 실제로 그렇게 헤맸다.
    (m0609_picknplace/dsr_task.py 의 wait_for_controller 와 같은 판정이다.)
    """
    prefix = f"/{robot_id}/dsr_controller2/"
    log = node.get_logger()
    log.info(f"dsr_controller2 대기 중 (최대 {timeout:.0f}초)...")

    def nodes():
        return [name for name, _ns in node.get_node_names_and_namespaces()]

    deadline = time.monotonic() + timeout
    while rclpy.ok() and time.monotonic() < deadline:
        if any("dsr_controller2" in n for n in nodes()):
            found = [n for n, _ in node.get_service_names_and_types()
                     if n.startswith(prefix)]
            log.info(f"dsr_controller2 확인 - 서비스 {len(found)}개")
            return True
        rclpy.spin_once(node, timeout_sec=0.2)

    if any("controller_manager" in n for n in nodes()):
        # 브링업 프로세스는 살아 있는데 컨트롤러만 없는 상태.
        # 하드웨어(DRCF) 연결에 실패하면 정확히 이 모양이 된다.
        log.error("controller_manager 는 떠 있는데 dsr_controller2 가 없습니다. "
                  "브링업이 하드웨어 초기화에 실패한 상태입니다.")
        log.error("브링업 로그에서 'Connected to DRCF' 를 찾아보세요. 없으면 "
                  "로봇/에뮬레이터에 연결되지 않은 것입니다.")
        log.error("고친 뒤에는 **브링업을 다시 띄워야 합니다** — "
                  "controller_manager 는 스스로 회복하지 않습니다.")
    else:
        log.error(f"dsr_controller2 노드가 {timeout:.0f}초 안에 올라오지 않았습니다. "
                  "m0609_rg2_bringup 이 실행 중인지, ROS_DOMAIN_ID 가 같은지 "
                  "확인하세요.")
    return False


def get_dsr():
    """DSR_ROBOT2 모듈, DR_common2 및 좌표계 상수를 안전하게 임포트하여 반환한다."""
    try:
        import DSR_ROBOT2 as dsr
        from DSR_ROBOT2 import DR_TOOL, DR_BASE, DR_WORLD
        from DR_common2 import posx, posj
        return dsr, DR_TOOL, DR_BASE, DR_WORLD, posx, posj
    except ImportError as exc:
        raise DsrImportError(f"DSR_ROBOT2/DR_common2 임포트 실패: {exc}") from exc

