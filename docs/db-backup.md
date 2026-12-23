# DB 자동 백업 — 하루 1회 git으로

마스터 PC(MS-05)에만 존재하는 검사 이력 DB(`backend/data/inspection.sqlite3`)를
매일 한 번 git에 자동 백업하는 방법입니다. 스크립트는 `scripts/backup_db.sh`.

## 무엇이 백업되나

`sqlite3 .dump` 로 **DB 전체**를 뜨므로 표가 늘어도 자동으로 따라옵니다.

| 표 | 내용 |
| --- | --- |
| `runs` | 검사 이력 — 판정, 3지표, 곡선(압축), 접촉 Z |
| `motions` | 로봇이 실제로 움직인 기록. **웹이 시키지 않은 것도** — 티칭 펜던트나 SSH 로 움직인 것까지 (`backend/app/motion_log.py`) |

## 어떻게 동작하나

```
inspection.sqlite3 ──(.backup 스냅샷)──> SQL 텍스트 덤프 ──> db-backup 브랜치에 커밋·push
```

- **바이너리를 커밋하지 않습니다.** `sqlite3 .dump` 로 만든 텍스트 SQL을 커밋하므로
  git이 변경분만 저장해 레포가 커지지 않습니다. main에 바이너리 DB를 올리지 않는
  기존 방침([web-hmi.md](web-hmi.md) §5)은 그대로 유지됩니다.
- **main과 분리된 `db-backup` 고아 브랜치**에만 쌓입니다. main에 머지하지 마세요.
- `.backup` 명령으로 스냅샷을 뜨므로 **백엔드가 검사 저장 중이어도 안전**합니다.
- DB에 변화가 없는 날은 커밋하지 않습니다.
- 마스터 PC의 메인 클론(`~/ROKEY_P1_B2`)은 읽기 전용 배포 키라 push가 안 되므로,
  백업 스크립트는 **자기 전용 쓰기 키**(`~/.ssh/rokey_db_backup`)와
  **전용 클론**(`~/.rokey-db-backup`)을 씁니다. 기존 클론과 키는 건드리지 않습니다.

## 최초 설정 (마스터 PC에서, 1회)

### 1. sqlite3 설치 확인

```bash
sqlite3 --version || sudo apt install -y sqlite3
```

### 2. 백업 전용 쓰기 키 만들기

기존 읽기 전용 배포 키는 그대로 두고, 백업만 쓸 키를 새로 만듭니다.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/rokey_db_backup -N "" -C "ms-05-db-backup"
cat ~/.ssh/rokey_db_backup.pub
```

출력된 공개키를 GitHub에 등록합니다:
레포 **Settings → Deploy keys → Add deploy key** → 제목 `ms-05-db-backup`,
키 내용 붙여넣기, **"Allow write access" 반드시 체크** → Add key.

### 3. 손으로 한 번 실행해 확인

```bash
~/ROKEY_P1_B2/scripts/backup_db.sh
```

`백업 완료 (db-backup 브랜치)` 가 나오고, GitHub에서 `db-backup` 브랜치에
`inspection.sql` 이 보이면 성공입니다.

> DB나 레포 경로가 기본값과 다르면 환경변수로 지정합니다:
> `DB_PATH=... REPO_URL=... ~/ROKEY_P1_B2/scripts/backup_db.sh`

### 4. 매일 자동 실행 등록 (systemd 타이머)

```bash
mkdir -p ~/.config/systemd/user
cp ~/ROKEY_P1_B2/scripts/systemd/rokey-db-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rokey-db-backup.timer
sudo loginctl enable-linger "$USER"   # 로그인 세션 없이도 타이머가 돌게
```

기본은 **매일 18:00** 실행이고, 그 시각에 PC가 꺼져 있었으면 다음 부팅 때
따라잡습니다(`Persistent=true`). 시각을 바꾸려면
`~/.config/systemd/user/rokey-db-backup.timer` 의 `OnCalendar` 를 고치고
`systemctl --user daemon-reload` 하세요.

## 확인·운영

```bash
systemctl --user list-timers                          # 다음 실행 시각 확인
systemctl --user start rokey-db-backup.service        # 지금 즉시 백업 (수동 실행)
journalctl --user -u rokey-db-backup.service -e       # 실행 로그 보기
```

**실기 데이터를 받은 직후에는 수동 실행 한 번 해두는 것을 추천합니다** — 하루 1회
자동 백업만으로는 그날 저녁까지의 공백이 있습니다. 발표 전 체크리스트의
`inspection.sqlite3` 복사와 별개로, `db-backup` 브랜치의 최신 커밋 시각도
함께 확인하세요.

### cron을 쓰고 싶다면 (대안)

```bash
crontab -e
# 매일 18:00
0 18 * * * $HOME/ROKEY_P1_B2/scripts/backup_db.sh >> $HOME/log/db_backup.log 2>&1
```

단, cron은 그 시각에 PC가 꺼져 있으면 그날 백업을 건너뜁니다. systemd 타이머를 권장합니다.

## 복원하기

```bash
git clone --branch db-backup --single-branch \
    https://github.com/jaebeom/ROKEY_P1_B2 rokey-db-restore
cd rokey-db-restore
sqlite3 inspection.sqlite3 < inspection.sql
# 만든 inspection.sqlite3 를 backend/data/ 에 놓으면 끝
```

## 문제 해결

| 증상 | 원인·조치 |
| --- | --- |
| `Permission denied (publickey)` 또는 push 403 | 배포 키가 등록 안 됐거나 write 권한 미체크 — 위 2번 다시 확인 |
| `sqlite3 가 없습니다` | `sudo apt install -y sqlite3` |
| `DB 파일이 없습니다` | 백엔드를 아직 한 번도 안 띄웠거나 경로가 다름 — `DB_PATH` 지정 |
| 타이머가 안 돎 | `systemctl --user list-timers` 로 등록 확인, `loginctl enable-linger` 했는지 확인 |
| push 반복 실패 | 인터넷 연결 확인 (`ping github.com`) — 스크립트가 4회 재시도 후 포기함 |
