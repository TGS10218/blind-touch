#!/usr/bin/env bash
# 저장된 곡선을 실제 검사인 것처럼 흘려보낸다. 로봇 없이 개발·시연할 때 쓴다.
#
#   ./scripts/run_replay.sh                     합성 곡선 (정상3 + 불량3 순환)
#   ./scripts/run_replay.sh /tmp/capture.csv    실측 곡선
set -euo pipefail
_here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ros_source.sh
source "$_here/ros_source.sh"
cd "$_here/.."/ws_cobot1
ros_source_required install/setup.bash "$PWD"
exec ros2 run m0609_syringe_inspection replay_node --ros-args \
  -p csv:="${1:-}" -p loop:=true
