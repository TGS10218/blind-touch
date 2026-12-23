#!/usr/bin/env bash
# 마스터 PC(MS-05)의 검사 이력 DB(inspection.sqlite3)를 git `db-backup` 브랜치로 백업한다.
# 바이너리 대신 SQL 텍스트 덤프를 커밋하므로 변경분만 쌓여 레포가 커지지 않는다.
# 설치·운영 방법: docs/db-backup.md
set -euo pipefail

DB_PATH="${DB_PATH:-$HOME/ROKEY_P1_B2/backend/data/inspection.sqlite3}"
REPO_URL="${REPO_URL:-git@github.com:jaebeom/ROKEY_P1_B2.git}"
BACKUP_BRANCH="${BACKUP_BRANCH:-db-backup}"
BACKUP_CLONE="${BACKUP_CLONE:-$HOME/.rokey-db-backup}"
BACKUP_KEY="${BACKUP_KEY:-$HOME/.ssh/rokey_db_backup}"

log() { echo "[backup_db] $(date '+%F %T') $*"; }

command -v sqlite3 >/dev/null 2>&1 || { log "sqlite3 가 없습니다: sudo apt install -y sqlite3"; exit 1; }
[ -f "$DB_PATH" ] || { log "DB 파일이 없습니다: $DB_PATH (환경변수 DB_PATH 확인)"; exit 1; }

# 메인 클론의 읽기 전용 배포 키와 분리된, 백업 전용 쓰기 키를 쓴다
if [ -f "$BACKUP_KEY" ]; then
    export GIT_SSH_COMMAND="ssh -i $BACKUP_KEY -o IdentitiesOnly=yes"
fi

# 1) 백엔드가 도는 중에도 안전한 일관 스냅샷을 뜨고, 텍스트 덤프로 변환
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
sqlite3 "$DB_PATH" ".backup '$TMP_DIR/snapshot.sqlite3'"
sqlite3 "$TMP_DIR/snapshot.sqlite3" .dump > "$TMP_DIR/inspection.sql"

# 2) 작업 트리를 건드리지 않도록 백업 전용 클론에서 작업
if [ ! -d "$BACKUP_CLONE/.git" ]; then
    if git ls-remote --exit-code --heads "$REPO_URL" "$BACKUP_BRANCH" >/dev/null 2>&1; then
        git clone --branch "$BACKUP_BRANCH" --single-branch "$REPO_URL" "$BACKUP_CLONE"
    else
        git clone --depth 1 "$REPO_URL" "$BACKUP_CLONE"
        git -C "$BACKUP_CLONE" checkout --orphan "$BACKUP_BRANCH"
        git -C "$BACKUP_CLONE" rm -r -f -q . 2>/dev/null || true
        printf '%s\n' "# db-backup" "" \
            "마스터 PC 검사 이력 DB의 자동 백업 브랜치입니다. \`scripts/backup_db.sh\` 가 매일 갱신합니다." \
            "main 에 머지하지 마세요. 복원: \`sqlite3 inspection.sqlite3 < inspection.sql\`" \
            > "$BACKUP_CLONE/README.md"
        git -C "$BACKUP_CLONE" add README.md
    fi
fi

cd "$BACKUP_CLONE"
git config user.name  >/dev/null 2>&1 || git config user.name  "MS-05 db backup"
git config user.email >/dev/null 2>&1 || git config user.email "backup@ms-05.local"
git pull --ff-only origin "$BACKUP_BRANCH" 2>/dev/null || true

if [ -f inspection.sql ] && cmp -s "$TMP_DIR/inspection.sql" inspection.sql; then
    log "DB 변경 없음 — 커밋 생략"
    exit 0
fi

cp "$TMP_DIR/inspection.sql" inspection.sql
{
    echo "host:   $(hostname)"
    echo "date:   $(date '+%F %T %Z')"
    echo "source: $DB_PATH"
    echo "runs:   $(sqlite3 "$TMP_DIR/snapshot.sqlite3" 'SELECT COUNT(*) FROM runs;' 2>/dev/null || echo '?')"
} > backup_info.txt
git add inspection.sql backup_info.txt
git commit -m "db backup: $(date '+%F %H:%M')"

delay=2
for attempt in 1 2 3 4 5; do
    if git push -u origin "$BACKUP_BRANCH"; then
        log "백업 완료 (${BACKUP_BRANCH} 브랜치)"
        exit 0
    fi
    if [ "$attempt" -lt 5 ]; then
        log "push 실패 — ${delay}초 후 재시도 (${attempt}/4)"
        sleep "$delay"
        delay=$((delay * 2))
    fi
done
log "push 실패가 계속됩니다 — 네트워크와 배포 키 쓰기 권한을 확인하세요 (docs/db-backup.md)"
exit 1
