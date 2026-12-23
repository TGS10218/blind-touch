#!/usr/bin/env python3
"""실린지 촉각 검사 및 다원화 분류·보충 시스템 런치 파일."""

import os
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg_dir = get_package_share_directory("m0609_syringe_inspection")
    params_file = os.path.join(pkg_dir, "config", "inspection_params.yaml")

    robot_id_arg = DeclareLaunchArgument(
        "robot_id", default_value="dsr01", description="두산 로봇 네임스페이스"
    )
    dry_run_arg = DeclareLaunchArgument(
        "dry_run", default_value="false", description="하드웨어 미연결 시뮬레이션 모드 여부"
    )
    mock_random_arg = DeclareLaunchArgument(
        "mock_random", default_value="false", description="5대 판정 코드 랜덤 도출 테스트 모드"
    )
    position_test_mode_arg = DeclareLaunchArgument(
        "position_test_mode", default_value="false", description="Z축 하강 차단 및 상공 위치 검증 모드 여부"
    )
    dwell_time_arg = DeclareLaunchArgument(
        "dwell_time_sec", default_value="1.5", description="슬롯별 체류 시간(초)"
    )
    test_mode_z_offset_arg = DeclareLaunchArgument(
        "test_mode_z_offset", default_value="0.0", description="위치 검증 모드 시 슬롯 근접 하강 오프셋(mm, 예: -30.0)"
    )

    inspection_node = Node(
        package="m0609_syringe_inspection",
        executable="inspection_node",
        name="inspection_node",
        namespace=LaunchConfiguration("robot_id"),
        parameters=[
            params_file,
            {
                "robot_id": LaunchConfiguration("robot_id"),
                "dry_run": LaunchConfiguration("dry_run"),
                "mock_random": LaunchConfiguration("mock_random"),
                "position_test_mode": LaunchConfiguration("position_test_mode"),
                "dwell_time_sec": LaunchConfiguration("dwell_time_sec"),
                "test_mode_z_offset": LaunchConfiguration("test_mode_z_offset"),
            },
        ],
        output="screen",
    )

    judgment_node = Node(
        package="m0609_syringe_inspection",
        executable="judgment_node",
        name="judgment_node",
        parameters=[
            params_file,
            {
                "mock_random": LaunchConfiguration("mock_random"),
            },
        ],
        output="screen",
    )

    return LaunchDescription([
        robot_id_arg,
        dry_run_arg,
        mock_random_arg,
        position_test_mode_arg,
        dwell_time_arg,
        test_mode_z_offset_arg,
        inspection_node,
        judgment_node,
    ])
