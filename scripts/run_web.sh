#!/usr/bin/env bash
# 검사 셀 웹 백엔드를 띄운다.
#
#   ./scripts/run_web.sh              ROS 있으면 연동, 없으면 합성 곡선
#   USE_ROS=0 ./scripts/run_web.sh    항상 합성 곡선 (프론트 작업용)
#
# ROS 2 를 소싱하지 않아도 뜬다. 브라우저에서 http://localhost:8000
set -euo pipefail
_here="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=scripts/ros_source.sh
source "$_here/ros_source.sh"
cd "$_here/.."

# backend/.env 는 서버가 뜬 뒤에야 읽힌다. WS_DSR_SETUP 을 거기에만 적어둔
# 사람은 소싱이 통째로 빗나가 "조용히 합성 모드"로 떨어진다 — 소싱보다 먼저 읽는다.
if [ -f backend/.env ]; then
  set -a
  # shellcheck disable=SC1091
  source backend/.env
  set +a
fi

# ROS 환경이 있으면 자동 소싱한다 — 백엔드가 rclpy 와 dsr_msgs2(수동 조작)를
# 잡으려면 둘 다 필요하다. 사람이 소싱을 잊으면 조용히 합성 모드로 떨어지는
# 사고가 실제로 있었다. 파일이 없으면(노트북) 조용히 건너뛰고 합성 모드로 뜬다.
ros_source /opt/ros/jazzy/setup.bash \
           "${WS_DSR_SETUP:-$HOME/ws_cobot_pjt/ws_dsr/install/setup.bash}"

# 폴더 존재가 아니라 uvicorn 이 실제로 설치됐는지로 판단한다.
# venv 생성이 중간에 실패하면(python3-venv 미설치 등) 반쪽짜리 폴더가 남아서,
# 폴더만 보면 다음 실행부터 "No module named uvicorn" 으로 계속 죽는다.
if [ ! -x backend/.venv/bin/uvicorn ]; then
  echo "가상환경을 만듭니다..."
  rm -rf backend/.venv
  python3 -m venv backend/.venv || {
    echo "venv 생성 실패 — sudo apt install python3-venv 후 다시 실행하세요" >&2
    rm -rf backend/.venv
    exit 1
  }
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi

# ── 바인드 주소 ────────────────────────────────────────────────────
# 제어 API 는 WEB_OPERATOR_TOKEN 이 잠그지만(app/auth.py), **조회·이력·
# WebSocket 은 무인증이다.** 0.0.0.0 이면 마스터 PC 가 물린 로봇망
# (192.168.1.x)과 실습실 공용 LAN 의 누구나 http://192.168.1.x:8000 으로
# 검사 이력을 다 읽고 토큰을 찍어볼 수 있다 — "보안 전제는 Tailscale" 이라는
# 운영 방침이 바인딩 수준에서 깨져 있던 것이다. 방어는 한 겹만 두지 않는다.
#
# 그래서 기본값을 tailnet 주소로 좁힌다 — 팀이 노트북에서 붙는 경로는 그대로
# 살아 있고, 공용 LAN 에서만 사라진다. tailscale 이 없으면 로컬로 묶는다.
# 굳이 전부 열어야 하면 HOST=0.0.0.0 을 명시해라 (그 순간 위 위험을 받는다).
if [ -z "${HOST:-}" ]; then
  HOST="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
  if [ -n "$HOST" ]; then
    echo "tailnet 주소에 바인드합니다 — http://$HOST:${PORT:-8000}"
  else
    HOST=127.0.0.1
    echo "tailscale 이 없어 로컬에만 바인드합니다 — http://127.0.0.1:${PORT:-8000}"
    echo "다른 기기에서 붙어야 하면 HOST=<tailnet IP> 또는 HOST=0.0.0.0 (무인증 노출 주의)" >&2
  fi
fi

cd backend
# --reload-dir 를 안 주면 backend/ 전체(.venv 포함)를 감시해서,
# 서버가 떠 있는 채로 pip install 을 하면 재시작이 연쇄로 걸린다.
exec .venv/bin/python -m uvicorn app.main:app \
  --host "$HOST" --port "${PORT:-8000}" --reload --reload-dir app
