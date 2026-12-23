#!/usr/bin/env bash
# ws_cobot1 이 **실제로 빌드되는지** 본다. 로봇도 브링업도 없이.
#
# 왜 필요한가
#   지금까지 CI 는 `python -m compileall` 로 문법만 봤다. 그래서 이런 것들이
#   실기 앞에서야 잡혔다:
#       - import 오타 (from ... import 없는 이름)
#       - package.xml 에 빠진 의존
#       - setup.py entry_points 오타 → ros2 run 이 노드를 못 찾음
#       - launch 파일이 참조하는 config 파일이 share 에 안 실림
#   실기 순번은 하루에 몇 번 안 오는데, 위는 전부 여기서 잡히는 것들이다.
#
# 여기서 확인 못 하는 것: 모션·외력 수신·컨트롤러 통신. 그건 실기에서 본다.
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
DSR_WS="${DSR_WS:-/opt/dsr_ws}"

# `set -u` 아래에서 그냥 source 하면 "unbound variable" 로 죽는다.
# 감싸는 헬퍼가 레포에 이미 있다 (scripts/ros_source.sh, 코드리뷰 §1.5).
# shellcheck disable=SC1090
source "$REPO/scripts/ros_source.sh"

ros_source "/opt/ros/${ROS_DISTRO:-jazzy}/setup.bash"
ros_source_required "$DSR_WS/install/setup.bash" "$DSR_WS"

cd "$REPO/ws_cobot1"

echo "── colcon build ──────────────────────────────────────────"
# --symlink-install: 마스터 PC 에서 쓰는 것과 같은 옵션. 파이썬 파일을
# 복사하지 않고 링크해서, 고친 것이 바로 반영된다.
colcon build --symlink-install

echo
echo "── 노드가 실제로 import 되는가 ───────────────────────────"
# 빌드가 통과해도 import 는 따로다. rclpy·dsr_msgs2 를 실제로 물고 들어가는
# 경로라, 여기서 죽으면 실기에서 `ros2 run` 이 그대로 죽는다.
ros_source install/setup.bash
for mod in \
    m0609_syringe_inspection.inspection_node \
    m0609_syringe_inspection.judgment_node \
    m0609_syringe_inspection.force_logger \
    m0609_syringe_inspection.process_manager \
    m0609_picknplace.dsr_task
do
  python3 -c "import importlib, sys; importlib.import_module('$mod')" \
    && echo "  ok   $mod" \
    || { echo "  FAIL $mod"; exit 1; }
done

echo
echo "── 실행 파일이 등록되어 있는가 ───────────────────────────"
# entry_points 오타는 빌드도 import 도 통과한다. ros2 run 이 못 찾을 뿐이다.
for exe in inspection_node judgment_node replay_node; do
  if ros2 pkg executables m0609_syringe_inspection | grep -q " $exe\$"; then
    echo "  ok   $exe"
  else
    echo "  FAIL $exe — setup.py entry_points 를 보세요"
    exit 1
  fi
done

echo
echo "── launch 파일이 파싱되는가 ──────────────────────────────"
# config 가 share 에 안 실리면 여기서 걸린다 (get_package_share_directory).
python3 - <<'PY'
import os, sys
from ament_index_python.packages import get_package_share_directory
share = get_package_share_directory("m0609_syringe_inspection")
need = ["config/inspection_params.yaml", "config/poses.yaml",
        "launch/inspection.launch.py"]
bad = [p for p in need if not os.path.exists(os.path.join(share, p))]
if bad:
    print("  FAIL share 에 없음:", bad)
    print("  setup.py 의 data_files 를 보세요")
    sys.exit(1)
for p in need:
    print("  ok  ", p)
PY

echo
echo "✅ 빌드 검증 통과"
