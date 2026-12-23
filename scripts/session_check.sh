#!/usr/bin/env bash
# 08/21 로봇 세션용. 로봇을 움직이지 않는다.
#
#   ./scripts/session_check.sh check        rt_topic 가용성과 실제 주기
#   ./scripts/session_check.sh resolution   정지 상태 잡음 = 실질 분해능
#   ./scripts/session_check.sh capture      곡선을 CSV 로 저장
set -euo pipefail
_here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ros_source.sh
source "$_here/ros_source.sh"
cd "$_here/.."/ws_cobot1
ros_source_required install/setup.bash "$PWD"
exec ros2 run syringe_inspection session_check --ros-args \
  -p mode:="${1:-check}" -p seconds:="${2:-10.0}"
