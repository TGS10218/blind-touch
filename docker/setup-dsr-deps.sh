#!/usr/bin/env bash
# ws_cobot1 을 빌드하는 데 **필요한 두산 패키지만** 받아서 빌드한다.
#
# 왜 두 개만 받나
#   doosan-robot2 전체는 컨트롤러·gazebo·moveit 설정까지 들어 있어서 빌드가
#   길다. 우리 패키지가 실제로 의존하는 것은 package.xml 기준 두 개뿐이다:
#       dsr_msgs2    서비스·메시지 정의 (MoveJoint, GetToolForce …)
#       dsr_common2  DR_init · DSR_ROBOT2 파이썬 모듈
#   실기 브링업은 여전히 전체 빌드가 필요하다 — 이건 **빌드 검증용**이다.
#
# Dockerfile 과 CI 가 같은 스크립트를 부른다. 두 벌로 적으면 한쪽만 고쳐져서
# "CI 는 되는데 내 컨테이너는 안 된다" 가 된다.
set -euo pipefail

# ROS 의 setup.bash 는 미정의 변수를 참조해서 `set -u` 아래에서 즉사한다.
# 레포에 그걸 감싸는 헬퍼가 이미 있다 (scripts/ros_source.sh) — 새로 짜지 않고
# 그걸 쓴다. 컨테이너 **빌드 중**에는 레포가 없으므로 Dockerfile 이 같은
# 파일을 /opt/ros_source.sh 로 복사해 둔다.
#
# **경로는 여기서, cd 하기 전에 잡는다.** BASH_SOURCE 는 부른 그대로라
# (CI 는 `bash docker/setup-dsr-deps.sh`) 상대 경로다. 아래에서 워크스페이스로
# 옮긴 뒤에 풀면 엉뚱한 곳을 가리키고, 그러면 fallback 까지 빗나가 스크립트가
# 조용히 exit 1 한다 — 실제로 CI 가 그렇게 죽었다.
_here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$_here/../scripts/ros_source.sh" ]; then
  _helper="$_here/../scripts/ros_source.sh"
elif [ -f /opt/ros_source.sh ]; then
  _helper=/opt/ros_source.sh
else
  echo "ros_source.sh 를 못 찾았습니다 ($_here/../scripts/ · /opt/)" >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$_helper"

DSR_WS="${DSR_WS:-/opt/dsr_ws}"
DSR_BRANCH="${DSR_BRANCH:-jazzy}"     # Humble 브랜치를 받으면 빌드가 깨진다
DSR_REPO="${DSR_REPO:-https://github.com/DoosanRobotics/doosan-robot2.git}"

# 우리가 실제로 쓰는 것만. 늘려야 하면 package.xml 을 먼저 보고 늘린다.
PKGS="${DSR_PKGS:-dsr_msgs2 dsr_common2}"

if [ -f "$DSR_WS/install/setup.bash" ]; then
  echo "[dsr] 이미 빌드되어 있습니다: $DSR_WS (다시 받지 않습니다)"
  exit 0
fi

echo "[dsr] $DSR_REPO ($DSR_BRANCH) 에서 $PKGS 만 받습니다"
mkdir -p "$DSR_WS/src"
cd "$DSR_WS/src"

# --filter=blob:none: 히스토리 없이 필요한 파일만. 레포가 크다.
git clone --depth 1 --branch "$DSR_BRANCH" --filter=blob:none \
    "$DSR_REPO" doosan-robot2

ros_source "/opt/ros/${ROS_DISTRO:-jazzy}/setup.bash"

cd "$DSR_WS"
# --packages-up-to: 두 패키지와 그 의존만. 나머지는 손대지 않는다.
# shellcheck disable=SC2086
colcon build --symlink-install --packages-up-to $PKGS \
    --cmake-args -DCMAKE_BUILD_TYPE=Release

echo "[dsr] 완료 — source $DSR_WS/install/setup.bash"
