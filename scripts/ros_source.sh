#!/usr/bin/env bash
# 공용 ROS 소싱 헬퍼. 실행하는 스크립트가 아니라 `source` 해서 쓴다.
#
# colcon 이 만드는 setup.bash 는 COLCON_TRACE 같은 미정의 변수를 참조한다.
# `set -u` 아래에서 그냥 source 하면 "unbound variable" 로 즉사한다 —
# run_web.sh 는 이걸 겪고 set +u 로 감쌌는데 나중에 만든 run_replay.sh 와
# session_check.sh 에는 그게 빠져서, 로봇 세션 현장에서 진단 도구가 첫
# 실행부터 실패했다. 소싱은 전부 여기를 거치게 해서 재발을 막는다.

# ros_source <setup.bash> [...]
#   있는 것만 소싱한다. 없으면 조용히 건너뛴다 (노트북에서 합성 모드로 뜨는 경로).
ros_source() {
  local f had_u=0
  case "$-" in *u*) had_u=1 ;; esac
  set +u
  for f in "$@"; do
    f="${f/#\~/$HOME}"
    # shellcheck disable=SC1090
    [ -f "$f" ] && source "$f"
  done
  [ "$had_u" = 1 ] && set -u
  return 0
}

# ros_source_required <setup.bash> [빌드할 디렉터리]
#   없으면 무엇을 하면 되는지 알려주고 종료한다.
ros_source_required() {
  local f="$1" where="${2:-$PWD}"
  if [ ! -f "${f/#\~/$HOME}" ]; then
    echo "$f 가 없습니다 — 워크스페이스를 먼저 빌드하세요:" >&2
    echo "    cd $where && colcon build --symlink-install" >&2
    exit 1
  fi
  ros_source "$f"
}
