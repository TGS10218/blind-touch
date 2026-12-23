# 마스터 PC 자동 배포 — systemd 타이머

`main` 이 움직이면 마스터 PC 가 **스스로** 서버를 내리고 pull 한 뒤 다시
띄웁니다. 3분마다 확인합니다.

**단, 검사가 도는 중에는 아무것도 하지 않습니다.** 그게 이 문서에서 제일
중요한 문장입니다 (§3).

| 구성 | 무엇 |
| --- | --- |
| [`scripts/master-deploy.sh`](../scripts/master-deploy.sh) | **유일한 구현.** 게이트·배포·롤백 전부 |
| `scripts/systemd/rokey-deploy.{service,timer}` | 3분마다 위 스크립트를 부른다 |
| `scripts/systemd/rokey-web.service` | (선택) 웹 서버를 systemd 가 관리 |
| `.claude/commands/master-deploy.md` | 슬래시 명령 — 같은 스크립트를 부르고 결과를 읽어준다 |

절차를 두 벌로 적지 않습니다. 타이머도 사람도 슬래시 명령도 **같은 스크립트
한 개**를 부릅니다 — 두 벌이 되면 한쪽만 고쳐져서 갈립니다 (CLAUDE.md §2).

---

## 1. 설치 (마스터 PC 에서 한 번)

```bash
mkdir -p ~/.config/systemd/user
cp ~/ROKEY_P1_B2/scripts/systemd/rokey-deploy.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
```

**켜기 전에 손으로 한 번 돌려봅니다.** `--dry-run` 은 게이트만 보고 아무것도
바꾸지 않습니다:

```bash
~/ROKEY_P1_B2/scripts/master-deploy.sh --dry-run
```

여기서 "서버에 못 닿습니다" 가 나오면 타이머를 켜도 **아무 일도 안 일어납니다.**
먼저 §5 를 보세요.

게이트가 통과하면 사람이 보는 앞에서 **진짜 한 판**을 돌립니다:

```bash
~/ROKEY_P1_B2/scripts/master-deploy.sh
```

그게 잘 되면 타이머를 켭니다:

```bash
systemctl --user enable --now rokey-deploy.timer
sudo loginctl enable-linger "$USER"     # 로그아웃해도 타이머가 계속 돌게
```

`enable-linger` 를 빼면 **SSH 를 끊는 순간 타이머가 죽습니다.** 증상이
"어제는 됐는데 오늘은 안 된다" 라서 찾기 어렵습니다.

---

## 2. 돌고 있는지 확인

```bash
systemctl --user list-timers rokey-deploy.timer   # 다음 실행 시각
systemctl --user status rokey-deploy.service      # 마지막 판의 결과
journalctl --user -u rokey-deploy -n 50           # 최근 로그
journalctl --user -u rokey-deploy -f              # 실시간
```

**로그가 없다는 것이 곧 "잘 돌고 있다" 는 뜻이 아닙니다.** 판마다 최소 한
줄은 남습니다 — 할 일이 없으면 `변경 없음 (abc1234)`. 3분 넘게 아무 줄도 안
늘면 타이머가 안 도는 겁니다.

가장 정직한 증거는 git 쪽입니다:

```bash
cd ~/ROKEY_P1_B2
git log -1 --format='%h %s  (%cr)'                     # 지금 물고 있는 커밋
git fetch origin main && git rev-parse HEAD origin/main # 두 줄이 같으면 최신
git reflog --date=iso -10                              # pull 이 실제로 언제 일어났나
```

`reflog` 에 pull 기록이 없으면, 타이머가 살아 있다고 나와도 배포는 안 되고
있는 겁니다.

지금 즉시 한 판 돌리려면:

```bash
systemctl --user start rokey-deploy.service
```

---

## 3. 안전 게이트 — 하나라도 걸리면 그 판은 넘깁니다

순서대로 봅니다. 걸리면 **아무것도 바꾸지 않고** 다음 판(3분 뒤)을 기다립니다.

| # | 게이트 | 걸리면 |
| --- | --- | --- |
| 1 | `main` 이 안 움직였다 | 조용히 종료 (`변경 없음`) |
| 2-1 | 브랜치가 `main` 이 아니다 | 건너뜀. **옮기지 않습니다** — 누군가 의도적으로 그렇게 둔 것 |
| 2-2 | **검사가 돌고 있다** | 건너뜀 |
| 2-3b | 서버가 합성 모드다 | 건너뜀 + ⚠ 로그 |
| 2-3 | 로봇이 `danger` 상태다 (비상정지·서보오프) | 건너뜀 |
| 2-4 | 작업 트리가 더럽다 | 건너뜀 + 파일 목록. **치우지 않습니다** |

### 2-2 가 왜 제일 중요한가

검사 노드와 브링업은 백엔드와 **다른 tmux 세션**에서 돕니다
(`backend/app/supervisor.py`). 백엔드를 내려도 **로봇은 계속 움직입니다.**
화면만 사라지고 아무도 못 보는 상태가 되는데, 그때 실린지를 누르고 있을 수
있습니다.

판정은 스크립트가 하지 않고 **서버에게 묻습니다** (`/api/proc` 의
`inspection_busy`). 규칙(`node_contract.is_busy`)을 스크립트로 복사하면 두
벌이 되어 한쪽만 낡습니다.

**서버에 못 닿으면 건너뜁니다.** 틀릴 거면 안전한 쪽으로 틀립니다 — 검사
중인데 idle 로 보면 로봇이 움직이는 중에 화면이 사라지고, idle 인데 진행
중으로 보면 배포가 3분 미뤄질 뿐입니다.

### 이 스크립트가 못 하는 것 하나

**E-Stop 을 누를 사람이 현장에 있는지는 확인할 수 없습니다.** 실기를 돌리는
것은 여전히 사람의 판단입니다 — 이 배포는 화면을 최신으로 유지할 뿐,
로봇을 움직이지 않습니다.

---

## 4. 배포가 실패하면

테스트나 빌드가 깨지면 **`$OLD` 커밋으로 되돌리고 서버를 다시 띄웁니다.**
로봇 셀에 깨진 코드를 남기지 않습니다. 그러고 나서 종료코드 1 로 끝나므로
`systemctl --user status` 가 `failed` 로 보입니다.

```bash
journalctl --user -u rokey-deploy -n 80    # 어느 단계가 왜 실패했는지
cat /tmp/deploy-test.txt                    # 테스트 실패 상세
cat /tmp/deploy-build.txt                   # colcon build 실패 상세
```

`pull --ff-only` 가 실패하면 되돌리지 않고 사람을 부릅니다 — 마스터 PC 에
있으면 안 되는 로컬 커밋이 있다는 뜻입니다.

---

## 5. 자주 물리는 것

### 5-1. `localhost:8000` 은 안 열립니다

`run_web.sh` 는 **tailnet 주소에 바인드합니다** (`scripts/run_web.sh:53-60`) —
로봇망·실습실 공용 LAN 에 무인증 조회 API 를 노출하지 않으려고요. 그래서
마스터 PC 에서도 `127.0.0.1:8000` 은 안 됩니다.

스크립트는 주소를 **추측하지 않고** uvicorn 프로세스가 실제로 받은 `--host`
를 읽습니다. 사람이 손으로 확인할 때는:

```bash
pgrep -af 'uvicorn app.main:app'          # --host 뒤가 진짜 주소
WEB=http://$(tailscale ip -4 | head -n1):8000
curl -s $WEB/api/status | grep -o '"mode":"[a-z]*"'
```

> 이 함정이 실제로 물렸습니다. 초안이 `127.0.0.1:8000` 을 하드코딩해서
> 게이트가 통째로 헛돌았습니다 — 검사 중인지 못 보고, 배포 뒤 살아났는지도
> 못 보고, **배포가 한 번도 안 되면서 안 된다는 것도 안 보이는** 상태였습니다.

### 5-1b. tailscale 이 내려간 채로 서버가 뜨면 — 팀이 못 붙습니다

같은 자리의 반대 방향 사고입니다. `run_web.sh` 는 tailnet 주소를 못 찾으면
**조용히 `127.0.0.1` 로 떨어집니다** (`scripts/run_web.sh:53-60`). 그러면
서버는 멀쩡히 뜨고 마스터 PC 안에서는 다 되는데 **팀은 아무도 못 붙습니다.**

배포 스크립트가 이걸 확인합니다 (§3-7 ①). 서버가 붙은 주소와
`tailscale ip -4` 를 비교해서 다르면 빨간불을 냅니다 — 안 그러면 스크립트가
자기가 부른 `127.0.0.1` 로 "살아났다" 를 확인하고 **"배포 완료 ✅" 를
찍어놓고 화면이 사라집니다.**

```bash
systemctl status tailscaled --no-pager
tailscale status
tailscale ip -4
pgrep -af 'uvicorn app.main:app'    # --host 뒤가 실제로 붙은 주소
```

tailscale 을 살린 뒤 **서버를 다시 띄워야** 합니다. 이미 뜬 서버는 주소를
바꾸지 않습니다.

### 5-2. `mode=synthetic` 으로 떠 있다

화면은 멀쩡히 뜨고 곡선도 나오는데 **로봇과 무관한 가짜 곡선**입니다.
배포는 건너뛰고 ⚠ 로그만 남습니다.

```bash
journalctl --user -u rokey-deploy | grep '⚠'
curl -s $WEB/api/status | python3 -m json.tool | grep -E 'mode|ros_error'
```

`backend/.env` 의 `USE_ROS` · `WS_DSR_SETUP` 경로와 양쪽 `ROS_DOMAIN_ID` 를
봅니다. `ros_error` 가 비어 있어도 안심하면 안 됩니다 — `USE_ROS=0` 이면
시도 자체를 안 해서 비어 있습니다.

### 5-3. 서버 재기동이 안 된다

스크립트는 서버가 **지금 어떻게 떠 있는지**를 먼저 봅니다
(`systemd` / `tmux:<세션>` / `bare`). tmux 인 경우, `run_web.sh` 가 pane 의
실행 명령이면 `C-c` 로 pane 이 끝나면서 **세션까지 사라집니다** — 그때는
세션을 다시 만듭니다.

이게 불안하면 웹도 systemd 로 넘기세요. 그 편이 확실합니다:

```bash
cp ~/ROKEY_P1_B2/scripts/systemd/rokey-web.service ~/.config/systemd/user/
systemctl --user daemon-reload
tmux kill-session -t web              # 기존 tmux 기동을 먼저 내리고
systemctl --user enable --now rokey-web.service
systemctl --user status rokey-web
journalctl --user -u rokey-web -f     # 콘솔 로그
```

배포 스크립트는 이 유닛이 active 면 자동으로 `systemctl` 로 내리고 띄웁니다.

> 콘솔 로그는 원래도 **모두의 브라우저**로 흐릅니다 — tmux 를 놓아도 로그를
> 잃지 않습니다 ([team-workflow.md](team-workflow.md) §6).

### 5-4. 타이머가 안 돈다

```bash
systemctl --user list-timers                 # 목록에 있나
loginctl show-user "$USER" | grep Linger     # Linger=yes 인가
```

`Linger=no` 면 SSH 를 끊을 때 타이머가 같이 죽습니다.
`sudo loginctl enable-linger "$USER"`.

### 5-5. 끄고 싶다

```bash
systemctl --user disable --now rokey-deploy.timer
```

셀 전원을 내리고 며칠 두는 경우, 꺼두면 로그가 깨끗합니다.

---

## 6. 무엇이 검증됐고 무엇이 안 됐나

로봇 없이 확인한 것 (합성 모드 서버 + 테스트 클론):

- 게이트 1 · 2-1 · 2-2 · 2-3b · 2-4 가 각각 실제로 막는다
- 주소 해석 — tmux 안/밖, `--host`/`--port` 파싱, `tmux new` 껍데기 배제
- 전체 배포 한 판: 정지 → `pull --ff-only`(13커밋) → 재빌드 판단 → 테스트
  211건 → **사라진 tmux 세션 재생성** → 재기동 → `mode` 확인
- 바인드 주소 확인(§5-1b) 세 경우: tailnet 밖에 붙음(빨간불) · 제대로 붙음 ·
  tailscale 이 아예 없는 PC(건너뜀)
- 롤백: 테스트 실패 → `$OLD` 로 복귀 → 서버 재기동 → 종료코드 1
- `pull --ff-only` 실패 시 되돌리지 않고 서버만 살리는 경로

**아직 확인 안 된 것:**

- systemd 유닛 자체 (이 개발 환경에 systemd 가 없어 `daemon-reload` 로
  문법 확인을 못 했습니다). 마스터 PC 에서 §1 대로 한 번 돌려보세요
- `colcon build` 재빌드 경로 (ROS 가 필요합니다)
- `mode=ros` 로 끝까지 가는 성공 경로 (로봇이 필요합니다)
- 로봇 `danger` 게이트 (실제 비상정지 상태가 필요합니다)
