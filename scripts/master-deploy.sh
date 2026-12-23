#!/usr/bin/env bash
# 마스터 PC — main 이 움직였으면 서버를 내리고 pull 한 뒤 다시 띄운다.
#
#   ./scripts/master-deploy.sh            한 번 점검 (사람이 직접)
#   ./scripts/master-deploy.sh --dry-run  게이트만 보고 아무것도 바꾸지 않는다
#
# 3분마다 자동으로 돌리는 것은 systemd 타이머가 합니다 — docs/master-deploy.md.
# **이 스크립트가 유일한 구현입니다.** 타이머도 사람도 이걸 부릅니다. 절차를
# 두 벌로 적으면 한쪽만 고쳐져서 갈립니다 (CLAUDE.md §2).
#
# 종료코드
#   0  할 일 없음 · 게이트에 걸려 건너뜀 · 배포 성공
#   1  배포 실패 (롤백함) 또는 pull 이 막힘 — 사람이 봐야 한다
#
# 로그는 전부 stdout 입니다:  journalctl --user -u rokey-deploy -n 50
set -euo pipefail

REPO="${REPO:-$(cd "$(dirname "$0")/.." && pwd)}"
PORT="${PORT:-8000}"
WEB_UNIT="${WEB_UNIT:-rokey-web.service}"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

log()  { echo "[deploy] $(date '+%F %T') $*"; }
skip() { log "건너뜀 — $*"; exit 0; }
die()  { log "🔴 $*"; exit 1; }

cd "$REPO"

# 두 번 겹쳐 돌지 않게. 타이머와 사람이 동시에 부를 수 있다.
exec 9>"${TMPDIR:-/tmp}/rokey-deploy.lock"
flock -n 9 || skip "다른 배포가 진행 중입니다"

# ── 서버 주소를 추측하지 않는다 ──────────────────────────────────────
#
# run_web.sh 는 tailnet 주소에 바인드한다 (scripts/run_web.sh:53-60) — 로봇망·
# 공용 LAN 에 무인증 조회 API 를 노출하지 않으려고. 그래서 마스터 PC 에서도
# 127.0.0.1:8000 은 **열리지 않는다.** 주소를 하드코딩하면 게이트가 통째로
# 헛돈다: 검사 중인지 못 보고, 배포 뒤 살아났는지도 못 본다.
#
# **uvicorn 이 실제로 받은 --host 를 읽는다.** 이게 가장 정확하고, 외부 명령에
# 기대지 않는다. ss 가 없는 환경에서 조용히 "서버 없음"으로 떨어지면 배포가
# 영원히 안 되고 그 사실도 안 보인다 — 고치려던 바로 그 모양이다.
uvicorn_line() {   # $PORT 를 서비스하는 uvicorn 의 "PID 커맨드라인" 한 줄
  # 두 가지로 좁힌다.
  #   포트  — 한 PC 에 uvicorn 이 둘 이상 뜰 수 있다(합성 모드 실험 등).
  #           아무거나 집으면 엉뚱한 서버를 내린다. run_web.sh 는 항상 --port 를 준다
  #   comm  — pgrep -f 는 그 명령을 **띄운 껍데기**(tmux new · bash -c)까지 잡는다.
  #           실제로 확인했다: `tmux new -d -s web '... --port 8001'` 이 그대로 걸려서
  #           tmux 클라이언트 PID 를 uvicorn 으로 착각했다. 진짜 파이썬만 남긴다
  local pid cmd
  while read -r pid cmd; do
    case "$(cat "/proc/$pid/comm" 2>/dev/null)" in
      python*|uvicorn*) printf '%s %s\n' "$pid" "$cmd"; return 0 ;;
    esac
  done < <(pgrep -a -f 'uvicorn app\.main:app' 2>/dev/null \
           | grep -E -- "--port[= ]+${PORT}([[:space:]]|$)")
  return 1
}

web_addr() {
  local cmd host port a
  cmd="$(uvicorn_line || true)"
  if [ -n "$cmd" ]; then
    host="$(printf '%s' "$cmd" | sed -n 's/.*--host[= ]\{1,\}\([^ ]*\).*/\1/p')"
    port="$(printf '%s' "$cmd" | sed -n 's/.*--port[= ]\{1,\}\([^ ]*\).*/\1/p')"
    [ -n "$port" ] || port="$PORT"
    case "$host" in
      ''|'0.0.0.0'|'*'|'::'|'[::]') host="127.0.0.1" ;;   # 전체 바인드 → 로컬로 부른다
    esac
    printf '%s:%s\n' "$host" "$port"; return 0
  fi
  # 프로세스가 안 보이면 리슨 소켓에서 (다른 사용자가 띄웠을 수 있다).
  # ss 의 -H 와 필터 문법은 버전을 타서 안 쓰고, netstat 로도 떨어진다.
  a="$( { ss -ltn 2>/dev/null || netstat -ltn 2>/dev/null; } \
        | awk -v p=":$PORT\$" '$4 ~ p {print $4; exit}')"
  case "$a" in
    '')                         return 1 ;;                # 아무도 안 듣는다
    '0.0.0.0:'*|'*:'*|'[::]:'*) echo "127.0.0.1:$PORT" ;;
    *)                          echo "$a" ;;
  esac
}

api() {  # api <경로>
  local addr; addr="$(web_addr)" || return 1
  curl -fsS --max-time 5 "http://$addr$1"
}

# 중첩 키를 따라간다. 없으면 빈 문자열 — 부르는 쪽이 "없음"을 안전한 쪽으로 해석한다
jget() { python3 -c "import json,sys
d=json.load(sys.stdin)
for k in sys.argv[1:]:
    d = d.get(k) if isinstance(d, dict) else None
print('' if d is None else d)" "$@" 2>/dev/null || true; }

PY_BIN="$REPO/backend/.venv/bin/python"
[ -x "$PY_BIN" ] || PY_BIN="python3"

# ── 1. main 이 움직였는가 ───────────────────────────────────────────
git fetch --quiet origin main
OLD="$(git rev-parse HEAD)"
NEW="$(git rev-parse origin/main)"
if [ "$OLD" = "$NEW" ]; then
  log "변경 없음 ($(git rev-parse --short HEAD))"
  exit 0
fi
log "main 이 움직였습니다: $(git rev-parse --short "$OLD") → $(git rev-parse --short "$NEW")"
git --no-pager log --oneline "$OLD..$NEW" | sed 's/^/[deploy]   /'

# ── 2. 안전 게이트 ──────────────────────────────────────────────────

# 2-1 브랜치가 main 인가. 아니면 누군가 의도적으로 그렇게 둔 것이다 — 옮기지 않는다
BR="$(git branch --show-current)"
[ "$BR" = "main" ] || skip "마스터 PC 가 '$BR' 브랜치에 있습니다. 옮기지 않습니다"

# 2-2 검사가 돌고 있는가 — 제일 중요하다.
#
# 서버에게 직접 묻는다. 판정 규칙(node_contract.is_busy)을 여기 복사하면 두
# 벌이 되어 한쪽만 낡는다 — 이 레포가 실제로 물렸던 자리다.
#
# 서버에 못 닿으면 **건너뛴다.** 틀릴 거면 안전한 쪽으로: 검사 중인데 idle 로
# 보면 로봇이 실린지를 누르는 중에 화면이 사라진다(검사 노드·브링업은 백엔드와
# 다른 tmux 세션이라 백엔드를 내려도 로봇은 계속 움직인다). idle 인데 진행
# 중으로 보면 배포가 3분 미뤄질 뿐이다.
PROC="$(api /api/proc 2>/dev/null || true)"
[ -n "$PROC" ] || skip "서버에 못 닿습니다 (포트 $PORT 를 듣는 프로세스가 없거나 응답 없음)"

BUSY="$(printf '%s' "$PROC" | jget inspection_busy)"
[ "$BUSY" = "False" ] || skip "검사가 진행 중이거나 상태를 못 읽었습니다 (inspection_busy=${BUSY:-없음})"

# 2-3b 합성 모드로 떠 있는가
#
# 마스터 PC 가 합성이면 화면의 곡선이 로봇과 무관하다. 배포를 겹치면 원인이
# 둘로 는다. 다만 셀 전원이 꺼진 밤에는 이게 정상 상태라, 타이머를 영구
# 실패로 두지 않고 **로그로 크게 남기고 건너뛴다** (journalctl 에 3분마다
# 남으므로 조용하지 않다). 이 판단은 .claude/commands/master-deploy.md 초안의
# "한 번 알린다" 를 타이머 환경에 맞게 바꾼 것이다.
MODE="$(printf '%s' "$PROC" | jget source_mode)"
[ "$MODE" = "ros" ] || skip "⚠ 마스터 PC 가 mode=${MODE:-?} 로 떠 있습니다 — 화면의 곡선이 로봇과 무관합니다. 배포보다 이걸 먼저 보세요"

# 2-3 로봇이 위험 상태인가 (비상정지·서보오프). robot_state 는 None 일 수 있다
TELE="$(api /api/robot/telemetry 2>/dev/null || true)"
if [ -n "$TELE" ]; then
  DANGER="$(printf '%s' "$TELE" | jget robot_state danger)"
  [ "$DANGER" != "True" ] || skip "로봇이 위험 상태입니다 (danger=True). 사람이 뭔가 하는 중입니다"
fi

# 2-4 작업 트리가 깨끗한가. 누가 마스터 PC 에서 고치는 중이면 치우지 않는다
DIRTY="$(git status --porcelain)"
if [ -n "$DIRTY" ]; then
  printf '%s\n' "$DIRTY" | sed 's/^/[deploy]   /'
  skip "작업 트리가 깨끗하지 않습니다. 치우지 않습니다"
fi

if [ "$DRY_RUN" = 1 ]; then
  log "--dry-run: 게이트 전부 통과. 여기서 멈춥니다 (배포했다면 $(git rev-parse --short "$OLD") → $(git rev-parse --short "$NEW"))"
  exit 0
fi

# ── 3. 배포 ─────────────────────────────────────────────────────────

# 3-2 서버가 **지금 어떻게 떠 있는지부터** 본다. 가정하지 않는다
tmux_session_of() {  # uvicorn 이 어느 tmux 세션 안에서 도는가
  local uvi p anc=() s pane
  uvi="$(uvicorn_line | awk '{print $1}')"
  [ -n "$uvi" ] || return 1
  p="$uvi"
  while [ -n "$p" ] && [ "$p" != 1 ]; do
    anc+=("$p"); p="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"
  done
  while read -r s pane; do
    for a in "${anc[@]}"; do [ "$a" = "$pane" ] && { echo "$s"; return 0; }; done
  done < <(tmux list-panes -a -F '#{session_name} #{pane_pid}' 2>/dev/null)
  return 1
}

if systemctl --user is-active --quiet "$WEB_UNIT" 2>/dev/null; then
  WEB_HOW="systemd"
elif S="$(tmux_session_of)"; then
  WEB_HOW="tmux:$S"
else
  WEB_HOW="bare"
fi
log "서버 기동 방식: $WEB_HOW"

stop_web() {
  case "$WEB_HOW" in
    systemd) systemctl --user stop "$WEB_UNIT" ;;
    tmux:*)  tmux send-keys -t "${WEB_HOW#tmux:}" C-c ;;
    bare)    kill -TERM "$(uvicorn_line | awk '{print $1}')" 2>/dev/null || true ;;
             # 포트로 좁힌 PID 하나만. pkill -f 는 다른 uvicorn 까지 죽인다.
             # -9 를 먼저 쓰지 않는다 — SQLite 가 쓰는 중이면 이력이 깨진다
  esac
  for _ in $(seq 1 10); do web_addr >/dev/null 2>&1 || return 0; sleep 1; done
  return 1
}
start_web() {
  case "$WEB_HOW" in
    systemd) systemctl --user start "$WEB_UNIT" ;;
    tmux:*)  # **세션이 아직 있는지부터 본다.** run_web.sh 가 pane 의 실행 명령이면
             # C-c 로 pane 이 끝나면서 세션도 통째로 사라진다 — 실제로 재현했다.
             # 그때 send-keys 는 "no server running" 으로 죽고 서버가 안 올라온다.
             _s="${WEB_HOW#tmux:}"
             if tmux has-session -t "$_s" 2>/dev/null; then
               # pane 의 cwd 를 가정하지 않는다 — 레포 루트가 아닐 수 있다
               tmux send-keys -t "$_s" "cd '$REPO' && ./scripts/run_web.sh" Enter
             else
               log "tmux 세션 '$_s' 가 사라졌습니다 — 다시 만듭니다"
               tmux new -d -s "$_s" -c "$REPO" './scripts/run_web.sh'
             fi ;;
    bare)    systemctl --user start "$WEB_UNIT" 2>/dev/null \
               || tmux new -d -s web -c "$REPO" './scripts/run_web.sh' \
               || die "서버를 다시 띄울 방법이 없습니다 (systemd 유닛도 tmux 도 없음)" ;;
  esac
}
wait_up() {  # 최대 30초 — venv 설치가 붙으면 느리다
  for _ in $(seq 1 30); do api /api/status >/dev/null 2>&1 && return 0; sleep 1; done
  return 1
}
rollback() {
  log "롤백합니다 → $(git rev-parse --short "$OLD")"
  git reset --hard "$OLD" >/dev/null
  if [ -n "${REBUILT:-}" ]; then
    (cd ws_cobot1 && colcon build --symlink-install \
       --packages-select m0609_syringe_inspection >/dev/null 2>&1) || log "롤백 중 재빌드도 실패"
  fi
  start_web
  if wait_up; then log "롤백 후 서버 정상"
  else log "🔴 롤백했는데 서버가 안 올라옵니다 — 사람이 직접 봐야 합니다"; fi
}

stop_web || log "서버가 안 내려갔습니다 — 그래도 진행합니다"

# 3-3 당겨온다. --ff-only: 마스터 PC 에서 머지 커밋이 생기면 안 된다
if ! git pull --ff-only --quiet origin main; then
  log "pull --ff-only 실패 — 2-4 게이트가 놓친 로컬 커밋이 있습니다. 되돌리지 않습니다"
  start_web; wait_up || true
  die "pull 실패. git log origin/main..HEAD 를 확인하고 사람이 판단하세요"
fi
log "pull 완료 → $(git rev-parse --short HEAD)"

# 3-4 노드 쪽이 바뀌었으면 다시 빌드 (--symlink-install 이라 기존 파일 수정은 그냥 먹지만,
#     새 파일·entry_points 가 늘면 필요하다. diff 에 걸리면 그냥 도는 편이 싸다)
if [ -n "$(git diff --name-only "$OLD" HEAD -- ws_cobot1/)" ]; then
  log "ws_cobot1 변경 → colcon build"
  REBUILT=1
  if ! (cd ws_cobot1 && colcon build --symlink-install \
          --packages-select m0609_syringe_inspection > /tmp/deploy-build.txt 2>&1); then
    tail -20 /tmp/deploy-build.txt | sed 's/^/[deploy]   /'
    rollback; die "colcon build 실패 (/tmp/deploy-build.txt)"
  fi
else
  log "ws_cobot1 변경 없음 → 재빌드 생략"
fi

# 3-5 테스트. **종료코드로 판단한다** — `pytest | tail` 은 종료코드를 가린다
# -q 를 **주지 않는다.** backend/pytest.ini 의 addopts 에 이미 -q 가 있어서
# 여기서 또 주면 -qq 가 되고, 그러면 "211 passed" 요약 줄이 통째로 사라진다 —
# 로그만 보고는 테스트가 몇 개 돌았는지 알 수 없게 된다 (실제로 그랬다)
if ! (cd backend && "$PY_BIN" -m pytest > /tmp/deploy-test.txt 2>&1); then
  tail -20 /tmp/deploy-test.txt | sed 's/^/[deploy]   /'
  rollback; die "테스트 실패 (/tmp/deploy-test.txt)"
fi
log "테스트 통과 — $(grep -oE '[0-9]+ passed[^=]*' /tmp/deploy-test.txt | tail -1)"

# 3-6 · 3-7 다시 띄우고, **진짜** 살아났는지 셋을 본다
start_web
wait_up || { rollback; die "서버가 30초 안에 안 올라왔습니다"; }

# ① 팀이 닿을 수 있는 주소에 붙었는가
#
# run_web.sh 는 tailnet 주소에 바인드하는데, **tailscaled 가 내려가 있으면
# 조용히 127.0.0.1 로 떨어집니다** (scripts/run_web.sh:53-60 의 fallback).
# 그러면 서버는 멀쩡히 뜨고 이 스크립트의 확인도 전부 통과합니다 — 여기서
# 부르는 주소가 바로 그 127.0.0.1 이니까요. 그런데 팀은 아무도 못 붙습니다.
# "배포 완료 ✅" 를 찍어놓고 화면이 사라지는, 이 레포가 계속 싸워온 모양입니다.
TS_IP="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
BOUND="$(web_addr || true)"
if [ -n "$TS_IP" ] && [ "${BOUND%%:*}" != "$TS_IP" ]; then
  log "🔴 서버가 $BOUND 에 붙었는데 tailnet 주소는 $TS_IP 입니다."
  log "   **팀은 이 서버에 못 붙습니다.** 로컬에서만 열립니다."
  log "   기동 시점에 tailscaled 가 내려가 있었을 수 있습니다:"
  log "     systemctl status tailscaled --no-pager"
  log "   tailscale 을 살린 뒤 서버를 다시 띄우세요."
  exit 1        # 서버는 살려둔다 — 로컬에서는 되고, 되돌려도 같은 증상이다
fi
[ -n "$TS_IP" ] || log "  (tailscale 없음 — 바인드 주소 확인 건너뜀: $BOUND)"

MODE2="$(api /api/status 2>/dev/null | jget mode)"
if [ "$MODE2" != "ros" ]; then
  ERR="$(api /api/status 2>/dev/null | jget ros_error)"
  log "🔴 mode=${MODE2:-?} (ros 가 아닙니다). ros_error: ${ERR:-없음}"
  log "   화면은 멀쩡히 뜨고 곡선도 나오는데 로봇과 무관한 가짜 곡선입니다."
  log "   backend/.env 의 USE_ROS · WS_DSR_SETUP 경로와 ROS_DOMAIN_ID 를 확인하세요."
  log "   ros_error 가 없어도 안심하면 안 됩니다 — USE_ROS=0 이면 시도 자체를 안 해서 비어 있습니다."
  exit 1        # 서버는 살려둔다. 되돌려도 같은 증상이다
fi

log "✅ 배포 완료 — $(git rev-parse --short "$OLD") → $(git rev-parse --short HEAD)${REBUILT:+ · 재빌드함} · mode=ros · ${BOUND:-?}"
