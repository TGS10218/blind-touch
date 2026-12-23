# backend

검사 셀 웹 백엔드입니다. **FastAPI + WebSocket** 으로 정했습니다.

```bash
./scripts/run_web.sh          # 프로젝트 루트에서. 기동할 때 주소가 찍힌다
USE_ROS=0 ./scripts/run_web.sh   # 항상 합성 곡선 (프론트 작업용)
```

**주소는 `localhost` 가 아닙니다.** `run_web.sh` 는 tailnet 주소에
바인드한다 — 마스터 PC 는 로봇망(192.168.1.x)·사내망에도 물려 있고 조회
API 와 WebSocket 은 무인증이라, 0.0.0.0 이면 그쪽에도 열린다. 기동할 때
찍히는 주소를 쓰거나 `HOST=127.0.0.1 ./scripts/run_web.sh` 로 좁힌다.

**ROS 2 를 소싱하지 않아도 뜹니다.** `rclpy` 가 없으면 합성 곡선으로 돌아가므로,
웹 담당자는 ROS 환경 없이 프론트엔드를 만들 수 있습니다.

| 파일 | 역할 |
| --- | --- |
| `app/main.py` | FastAPI — REST + `/ws/stream` + 정적 파일 |
| `app/source.py` | 데이터 소스. 합성 곡선 fallback 포함 |
| `app/ros_bridge.py` | ROS 토픽 → asyncio. **별도 스레드에서 spin** |
| `app/auth.py` | 제어 API 운영자 토큰 검증 |
| `app/motion_log.py` | TCP 위치 스트림 → 움직임 이벤트. 출처(웹/노드/외부) 추정 |
| `app/store.py` | 검사 이력 SQLite 저장 |
| `app/supervisor.py` | 브링업·검사 노드 tmux 슈퍼바이저 (운전 패널) |

**🔒 표시된 것은 운영자 토큰이 필요합니다** (`X-Operator-Token`, 아래 "제어 API 인증").

| 엔드포인트 | 내용 |
| --- | --- |
| `GET /api/status` | 소스 모드, 현재 상태, 최근 판정, 판정 기준(고정 스펙 리밋), 이력 요약 |
| `POST /api/judge` | 곡선 + 최종 Z를 독립 판정. 로봇 구동·DB 저장 없음 |
| 🔒 `POST /api/start` · `/api/stop` | 검사 시작 · 정지 |
| `WS /ws/stream` | `{kind: sample\|state\|result, data: …}` |
| `GET /api/runs?limit=&verdict=` | 이력 목록 (곡선 제외). `limit` 은 1~200 으로 잘리고, 실제로 쓴 값을 응답의 `limit` 으로 돌려준다 |
| `GET /api/runs/{id}` | 한 건 + 곡선 + 판정에 쓴 기준 |
| `GET /api/runs/{id}/csv` | 곡선을 CSV 로. 리플레이 노드가 그대로 읽는 형식 |
| `GET /api/proc` | 브링업·검사 노드 상태 + `robot_link`(로봇이 누구에게 물려 있나) |
| 🔒 `POST /api/proc/{name}/start` | 프로세스 기동. body `{mode, operator, confirm}`. 남이 쓰는 중이면 `{takeover: true}` 가 있어야 한다 |
| 🔒 `POST /api/proc/{name}/stop` | 프로세스 정지. 검사 중 브링업은 `{force: true}` 필요 |
| `GET /api/proc/{name}/log?offset=` | 콘솔 로그 증분 조회 (프론트가 폴링) |
| 🔒 `POST /api/estop` | **긴급 정지** — move_stop(QSTOP) + 검사 노드 정지. 물리 E-Stop 대체 아님 |
| 🔒 `POST /api/robot/home` · `/jog` · `/press` | 홈 이동, 툴 기준 조그(≤20mm), 미세 가압(≤5mm). 검사 중 거부 |
| 🔒 `POST /api/robot/demo` | 데모 모션 1 — 홈→좌우 스윙→홈 (~8초). 긴급 정지로 중단 가능 |
| 🔒 `POST /api/robot/demo_infinity` | 데모 모션 2 — Infinity Sweep, 8자 스윕 경로 (~12초) |
| 🔒 `POST /api/robot/demo_bow` | 데모 모션 3 — Bow + Present, 전진 인사 후 좌우 소개 (~11초) |
| 🔒 `POST /api/robot/demo_showcase` | 데모 모션 4 — Inspection Showcase, 좌·중·우 포인트 소개 (~10초) |
| 🔒 `POST /api/robot/teleop/start` · `/target` · `/stop` | 마우스 텔레옵 — 최신 목표 추적(베이스 XY ±80mm, 소스텝 ≤8mm 동기). 입력 0.6초 끊김·관절 한계 여유각(기본 10°) 침범 시 자동 정지 |
| 🔒 `POST /api/robot/gripper` | 그리퍼 열기/닫기/토글 — DO1/DO2 (DRL grasp/release 와 같은 신호) |
| 🔒 `POST /api/proc/practice{1,2,3}/start` | 실습 프로그램 실행. body `{speed: 1~100}` |
| `GET /api/robot/events?limit=` | 로봇이 실제로 움직인 기록. **웹이 시키지 않은 것도 남는다** — 펜던트·SSH 조작 포함. 시작·끝 TCP 와 **관절값**(`from_joints`·`to_joints`, 못 받았으면 null) 을 같이 준다 — 히스토리의 자세 개략도가 쓴다 |
| `GET /api/robot/telemetry` | 최신 힘·위치·관절각·로봇 상태·관절 한계 경고. posx 는 get_current_posx 폴링이라 rt_topic 없이도 나온다 (티칭 값 복사용) |

## 제어 API 인증 — 운영자 토큰 (기본 꺼짐)

로봇을 움직이는 API 에 인증을 걸 수 있습니다. **기본값은 꺼짐입니다.**

이 셀은 실습실 강연에서만 돌리고 관객·조원이 같은 자리에 있으므로, 사용자
인증까지 요구할 이유가 없다고 팀이 판단했습니다. 발표 도중 암호창이 뜨는
쪽이 더 큰 위험입니다.

켤 상황은 정해져 있습니다 — **tailnet 밖으로 열 때, 강연장 밖에서 접속할 때,
조작자가 화면을 안 보고 있을 때.**

```bash
# 켤 준비 (토큰이 없으면 켜지지 않습니다 — 409)
echo "WEB_OPERATOR_TOKEN=$(openssl rand -hex 16)" >> backend/.env
echo "WEB_OPERATOR_AUTH_ENABLED=1" >> backend/.env   # 기본값으로 켜두려면
# 팀에는 슬랙 DM 으로 값만 공유합니다 (.env 는 커밋하지 않습니다)
```

화면 헤더의 **[설정]** 에서 돌고 있는 백엔드의 강제 여부를 바꿀 수 있습니다.
다만 그 토글은 **메모리에만** 남습니다 — `run_web.sh` 는 `--reload` 라서
코드를 저장하면 백엔드가 재시작되고 `.env` 기본값으로 돌아갑니다. 리허설에
켜뒀다면 `.env` 에도 적어두세요.

브라우저는 화면 왼쪽 위 **운영자 인증** 칩을 눌러 한 번 넣으면 됩니다.
`localStorage` 에 남아서 새로고침해도 다시 묻지 않습니다 — 긴급 정지가
필요한 순간에 암호창이 뜨는 것이 제일 위험합니다.

### 왜 tailnet 만으로는 부족한가

tailnet 이 막아주는 것은 **네트워크 도달**이지 **호출자**가 아닙니다. 무엇이
열려 있는지는 아래 "꺼져 있는 동안 열려 있는 것" 에 적었습니다.

### 켠 뒤에는 fail-closed 입니다

꺼져 있으면 검사 자체를 건너뜁니다. **켜면** 그때부터는 토큰이 없을 때 제어
API 를 전부 **503** 으로 닫습니다. "켜자고 해놓고 토큰이 없어 조용히 무인증"
이 제일 나쁜 상태라서, `/api/operator-auth` 는 토큰이 없으면 켜는 것 자체를
409 로 막습니다.

기동 로그가 현재 상태를 밝힙니다.

```
[main] 경고: WEB_OPERATOR_AUTH_ENABLED=0 — 운영자 토큰 강제가 꺼져 있습니다.
             팀 내부 실습용 모드로 제어 API 를 엽니다
```

### 끄는 스위치도 잠겨 있습니다

`POST /api/operator-auth` 자신이 운영자 토큰을 요구합니다. 안 그러면 인증을
켜 둔 상태에서 아무나 토큰 없이 꺼버리고 제어 API 를 열 수 있습니다 —
잠금 옆에 잠기지 않은 스위치를 두는 꼴입니다.

꺼져 있는 동안에는 `auth.check()` 가 통과하므로 **켜는 방향은 잠기지
않습니다.** 위험한 방향(켜짐→꺼짐)만 막힙니다.

### 잠그지 않은 것

- `GET /api/status` · `/api/config` · `/api/runs*` · `/api/proc` · `/api/proc/logs`
  · `GET /api/robot/telemetry` · `WS /ws/stream` — 보는 것으로는 로봇이
  움직이지 않고, 화면이 붙자마자 보여야 합니다.
- (`POST /api/runs/{id}/baseline` · `/api/limits/rebuild` 는 2026-08-25 판정
  통일로 없어졌습니다. 아래 "판정 기준" 참고.)

### 꺼져 있는 동안 열려 있는 것

기본값이 꺼짐이므로 **평소에는 이게 현재 상태입니다.** 알고 받는 위험입니다.

- 같은 tailnet 에 있는 다른 사람은 그대로 제어 POST 를 날릴 수 있습니다.
- 조원이 아무 웹페이지나 열어두면, 그 페이지의 JS 가 브라우저를 통해
  `http://100.86.182.106:8000/api/proc/bringup/start` 로 POST 할 수 있습니다.
  인증이 켜져 있을 때는 커스텀 헤더 때문에 preflight 에서 막히지만,
  꺼져 있으면 그 방어도 같이 사라집니다.
- 실기 기동을 막던 `confirm` 은 **클라이언트가 보내는 값**이라 이걸 막지
  못합니다. 보내면 그만입니다.

그래서 현장 규칙(슬랙 공지, E-Stop 담당자 배치)이 여전히 실제 방어선입니다
([docs/remote-access.md](../docs/remote-access.md) §6).

### 이 토큰이 못 지켜주는 것

팀이 값 하나를 공유하므로 **누가 눌렀는지는 구분하지 못합니다.** 실기 기동의
`operator` 이름은 여전히 자기 신고입니다. 사람 단위로 구분하려면 Tailscale
신원 헤더(`tailscale serve` 가 넣어주는 `Tailscale-User-Login`)로 가야 하고,
그 경우 `http://100.86.182.106:8000` 직접 접속은 못 쓰게 됩니다.

---

## 검사 이력 (SQLite)

`.env` 의 `DB_PATH` 로 켠다. 비우면 저장하지 않고, 저장에 실패해도 검사는 계속된다.

파일 하나라 설치할 것이 없고 백업이 복사다. 곡선(한 건에 2000점쯤)은 압축해 한 칸에
넣는다 — 곡선 안을 검색할 일이 없고 통째로 다시 그릴 뿐이라, 행으로 풀면 수십만 행이
되고 얻는 게 없다.

**데이터는 백엔드가 도는 PC의 `backend/data/` 에만 존재하고, git에 올라가지
않는다** (`.gitignore`). 마스터 PC 레포는 읽기 전용 배포 키라 push 도 불가능하다.
하루 1회 git 자동 백업은 [`docs/db-backup.md`](../docs/db-backup.md) 참고 (백업
전용 쓰기 키로 `db-backup` 브랜치에 SQL 덤프를 push).
실기 데이터를 받은 날과 발표 전날에는 `inspection.sqlite3` 를 복사해 백업하고,
보존할 곡선은 `GET /api/runs/{id}/csv` 로 받아 레포에 커밋한다 — 리플레이 노드가
그대로 읽는 형식이라 발표 백업이 된다. 자세한 내용은
[`docs/web-hmi.md`](../docs/web-hmi.md) §5.

### 판정 기준 — 고정 스펙 리밋 (2026-08-25 통일)

**판정은 `m0609_syringe_inspection` 하나로 간다.** 웹은
`judgment.evaluate_inspection()` 을 그대로 부른다 — 사본을 만들면 화면과
노드의 OK/NG 가 갈린다. 실제로 갈려 있었다.

기준값은 `judgment_node.DEFAULT_LIMITS` 다.

| 키 | 값 | 걸리면 |
| --- | --- | --- |
| `force_damage_limit` | 32.0 N | code 4 폐기 (과하중) — 최우선 인터록 |
| `z_bottom_threshold` | -125.0 mm | code 3 폐기 (조기 정지·이물질) |
| `break_loose_min/max` | 1.5 ~ 8.5 N | code 2 재활용 (정지마찰 피크) |
| `glide_mean_min/max` | 1.0 ~ 5.0 N | code 1 재활용 (코팅/활강) |
| `ripple_pp_max` | 2.0 N | code 1 재활용 (리플) |

바꾸려면 저 파일이나 `config/inspection_params.yaml` 을 고친다. 웹은 시작할 때
그 값을 읽어 `/api/status` 의 `limits` 로 내려주고, 화면은 그걸로 곡선 위
밴드를 그린다 — **판정에 쓰는 값과 화면 밴드가 항상 같다.**

#### 독립 판정 API

로봇을 움직이지 않고 측정 곡선만 판정하려면 `POST /api/judge`를 사용한다.
입력 샘플 한 점은 `[시간초, 변위mm, 힘N]` 순서이며 5~20,000점을 받는다.

```bash
curl -sS http://127.0.0.1:8000/api/judge \
  -H 'Content-Type: application/json' \
  -d '{
    "samples": [
      [0.00, 0.0, 3.0],
      [0.01, 1.0, 4.0],
      [0.02, 2.0, 4.0],
      [0.03, 4.0, 3.0],
      [0.04, 18.0, 3.0]
    ],
    "stop_z": -130.0
  }'
```

응답의 `bucket`은 후속 처리에 바로 쓰는 3분류다.

- `ok`: 양품 유지 (`code=0`)
- `recycle`: 재활용 박스 (`code=1,2`)
- `discard`: 폐기 박스 (`code=3,4`)

`verdict`는 `recycle_coating`, `discard_damage` 같은 세부 원인을 보존하고,
`metrics`에는 break-loose, glide, ripple, 최대 힘, 최종 변위와 샘플 수가 담긴다.
이 API는 계산 전용이라 운영자 토큰을 요구하지 않고 검사 이력에도 저장하지 않는다.

#### 없어진 것 — 통계적 관리한계

전에는 정상 샘플 30개로 기준선을 잡아 평균 ± kσ 로 한계를 세웠다(제안서 §6/§7).
`POST /api/limits/rebuild`, `POST /api/runs/{id}/baseline`,
`syringe_inspection/metrics.py` 의 `build_limits`/`judge` 가 그것이었고, 전부
쓰이지 않는다. 화면에는 원래 버튼이 없었고 이 문서의 curl 예시만 있었다.

같이 사라진 것이 하나 있다. `MIN_SD_N` — `session_check --ros-args -p
mode:=resolution` 이 잰 **센서 잡음 3σ** 를 한계 폭의 바닥으로 깔아서, "센서가
구분하지 못하는 크기의 차이는 불량으로 판정하지 않는다" 를 수치로 보장하던
장치다. 고정 스펙 리밋에는 대응물이 없다. 잡음이 큰 날에도 같은 1.5 N 으로
자른다는 뜻이므로, 실기 전에 `session_check` 로 잡음을 재서 그 값이
`break_loose_min` 근처가 아닌지는 확인하는 편이 좋다.

`syringe_inspection/` 디렉터리는 지우지 않았다. `session_check` 와
`replay_node` 가 거기 있고 `scripts/session_check.sh`·`scripts/run_replay.sh`
가 그걸 부른다. **판정에는 더 이상 쓰이지 않는다.**

## 운전 패널 — 브링업·검사 노드를 웹에서 켜고 끈다

마스터 PC에서 백엔드를 띄우면, **로봇 조작 화면(`/control`)**의 운전 패널에서
브링업과 검사 노드를 기동·정지하고 콘솔 로그를 실시간으로 볼 수 있습니다.
SSH 없이 브라우저만으로 브링업 → 노드 → (검사 화면에서) 검사 시작까지 갑니다.

> 예전에는 이 패널이 검사 화면(`/`) 아래쪽에 있었습니다. 곡선·판정·운전 패널·
> 로봇 조작 넷을 한 화면에 두니 1000px 높이에서 둘밖에 안 보여서, 조작 쪽을
> `/control` 로 갈랐습니다. 검사를 지켜보는 일과 팔을 움직이는 일은 동시에
> 하지 않습니다.

### 어떻게 도는가 — tmux 세션

프로세스는 백엔드의 자식이 아니라 **tmux 세션**(`insp-bringup`, `insp-node`)으로
띄웁니다. `run_web.sh` 가 `--reload` 라서 코드를 저장할 때마다 백엔드가 재시작되는데,
자식으로 두면 그때마다 브링업이 같이 죽습니다. 로봇이 움직이는 중이면 위험합니다.

tmux 라서 얻는 것:

- **웹이 죽어도 브링업은 산다.** 반대로 웹만 재시작해도 안전하다
- 현장에서 `tmux attach -t insp-bringup` 으로 웹과 똑같은 화면을 본다
- 웹이 안 될 때 손 절차(remote-access.md §4)로 언제든 돌아갈 수 있다 —
  같은 방식이므로

"준비 완료"는 프로세스 생존이 아니라 **로그의 성공 마커**로 판정합니다
(`Connected to DRCF` → `INITIAL AUTHORITY GRANTED` → `Configured and activated
dsr_controller2`, remote-access.md §4-1 의 그 기준). 브링업이 떠 있어도
컨트롤러에 못 붙었으면 "기동 중"에 머뭅니다.

### 초기화 — 모두 내려 처음 상태로 (08/27)

`POST /api/proc/reset` 하나가 웹이 띄운 것을 **켠 역순**으로 내립니다.

```python
_RESET_ORDER = ("practice1", "practice2", "practice3", "node", "bringup")
```

실습·검사 노드가 브링업(로봇 연결) 위에 얹혀 있으므로 위에서부터 걷습니다 —
브링업을 먼저 끊으면 그 위의 노드들이 컨트롤러를 잃은 채 남습니다.

**순서를 서버에 둔 이유**: 프론트에 프로그램 이름을 늘어놓으면 실습이 하나 늘
때 한쪽만 낡습니다. 화면은 이 엔드포인트 하나만 부릅니다.

- **검사가 도는 중이면 409 로 거절합니다.** 로봇이 실린지를 누르는 중에 노드를
  내리면 팔이 그 자세로 멈춘 채 남습니다 — 정지를 먼저 눌러야 노드가 안전한
  자리로 물러납니다
- **이력(DB)은 건드리지 않습니다.** 내리는 것은 실행 중인 프로세스뿐입니다
- 하나가 실패해도 **나머지는 계속 시도**하고, 못 내린 것을 이름으로 알립니다.
  거기서 멈추면 반쯤 내려간 상태로 남습니다

경로가 `/api/proc/{name}/{action}` 과 **세그먼트 수가 달라** 겹치지 않습니다.
`/api/proc` 접두사라 `tests/test_auth.py` 의 인증 커버리지에 자동으로 걸립니다.

### 상태 API 가 판단해 주는 것

화면이 조건을 복사하면 기준이 두 벌이 되어 판단이 바뀌는 날 한쪽만 낡습니다.
그래서 **서버가 판단해서 불리언으로 내려보냅니다.**

| 필드 | 어디에 | 뜻 |
| --- | --- | --- |
| `repo` | `/api/status` | `{branch, expected, ok}` — 이 서버가 도는 브랜치. `ok=false` 면 화면에 빨간 칩. 브랜치를 **모르면**(도커·CI 처럼 `.git` 이 없는 배포) `ok=true` 로 조용합니다 |
| `link_lost` | `/api/proc` | `inspection_busy && robot_link.state == "down"` — 검사가 도는 중인데 로봇이 아무 데도 안 붙어 있다. 모순이므로 화면이 `role="alert"` 로 알립니다 |

`link_lost` 는 `ours`·`external`·`starting` 에서는 뜨지 않습니다. 합성 모드
(`USE_ROS=0`)도 로봇이 없는 것이 정상이라 안 뜹니다 — `inspection_busy` 가
이미 mode 를 보고 있습니다.

### 안전 장치

원격 버튼으로 **실제 로봇이 움직이는** 일이므로 (remote-access.md §6):

- **인증을 켜 뒀다면** 운영자 토큰이 있어야 받습니다 (위 "제어 API 인증").
  토큰 없이 온 기동 요청은 라우트 안으로 들어오지도 못합니다.
  **기본값은 꺼짐**이므로 평소에는 아래 두 가지가 실제 방어선입니다
- **실기(real) 기동은 조작자 이름 + 안전 체크리스트 확인**이 있어야 받습니다.
  누가 언제 켰는지 로그와 상태에 남습니다
- **검사가 진행 중이면 브링업 정지를 거부**합니다 (SAF-08). 명시적 force 로만
  뚫립니다
- virtual 모드는 `host:=127.0.0.1` 고정이라 실물에 닿지 않습니다

**이 잠금이 못 지켜주는 것** — 슈퍼바이저는 자기가 띄운 세션만 압니다. 다른
사람이 자기 SSH 로 띄운 브링업과의 충돌(컨트롤러는 제어 연결을 하나만 받음)은
여전히 슬랙 공지 규칙으로 막아야 하고, E-Stop 은 물리 버튼이라 웹으로 대체되지
않습니다. 현장에 사람이 있을 때만 실기를 돌립니다.

### 설정

`.env` 로 소싱 경로를 바꿉니다 (기본값은 마스터 PC 기준).

```bash
WS_DSR_SETUP=~/ws_cobot_pjt/ws_dsr/install/setup.bash
WS_COBOT1_SETUP=~/ROKEY_P1_B2/ws_cobot1/install/setup.bash
ROBOT_HOST=192.168.1.100
```

`ROS_DOMAIN_ID` 는 백엔드의 값이 세션에 그대로 심어집니다 — 브링업·노드·백엔드
브리지가 같은 도메인이어야 서로 보입니다 (network-setup.md).

## 팀원이 접속하는 법 — 공개 호스팅은 필요 없습니다

Tailscale 이 이미 사설망을 공유하고 있으므로 **포트포워딩·공인 IP·도메인·인증서가
전부 불필요**합니다. 마스터 PC 에서 띄우고 tailnet 주소로 붙으면 됩니다.

```bash
# 마스터 PC (tmux 안에서)
./scripts/run_web.sh
```

| 방법 | 주소 | 비고 |
| --- | --- | --- |
| 그냥 접속 | `http://100.86.182.106:8000` | 제일 간단 |
| `tailscale serve` | `https://doosan-master.taild9c18b.ts.net` | HTTPS + 이름. 권장 |

```bash
# 마스터 PC 에서 한 번 실행하면 계속 유지됩니다
sudo tailscale serve --bg 8000
sudo tailscale serve status      # 확인
sudo tailscale serve --https=443 off   # 해제
```

`serve` 는 **tailnet 안에서만** 보입니다. 밖으로 여는 것은 `tailscale funnel` 인데,
이 프로젝트에서 쓸 이유가 없습니다.

### 바인드 주소

`run_web.sh` 는 **`HOST` 를 안 주면 tailnet 주소로 좁힙니다** (`tailscale ip -4`).
tailscale 이 없는 기기에서는 `127.0.0.1` 입니다.

마스터 PC 는 로봇망(192.168.1.x)과 사내망에도 물려 있습니다. 제어 API 는
`WEB_OPERATOR_TOKEN` 이 잠그지만 **조회·이력·WebSocket 은 무인증**이라,
`0.0.0.0` 에 바인드하면 같은 LAN 의 누구든 `http://192.168.1.x:8000` 으로 검사
이력을 다 읽고 토큰을 찍어볼 수 있습니다. "보안 전제는 Tailscale" 이라는 방침이
그 자리에서 깨지므로, 토큰 한 겹에만 기대지 않고 바인딩도 같이 좁힙니다.

주소를 직접 정하려면:

```bash
HOST=100.86.182.106 ./scripts/run_web.sh   # tailnet IP 명시
HOST=0.0.0.0        ./scripts/run_web.sh   # 전부 열기 — 위 위험을 감수할 때만
```

### 발표 당일 주의

발표용 PC 가 tailnet 에 없으면 마스터 PC 의 화면에 접속할 수 없습니다. 두 가지 중
하나를 미리 정해두세요.

- 발표를 **팀 노트북**으로 하고, 그 노트북이 tailnet 에 붙어 있는지 미리 확인
- 또는 발표 노트북에서 **백엔드를 로컬로** 띄우고 리플레이로 시연
  (`USE_ROS=0 ./scripts/run_web.sh`) — 로봇이 안 되는 경우의 백업과 같은 구성입니다

### 백엔드는 DSR_ROBOT2 파이썬 API 를 부르지 않습니다

`DSR_ROBOT2` 의 호출은 `spin_until_future_complete` 에 타임아웃이 없어서,
컨트롤러가 응답하지 않으면 그 스레드가 영원히 멈춥니다. 검사 시퀀스는
`inspection_node` 가 돌립니다.

수동 조작(긴급 정지·홈·조그)은 예외적으로 백엔드가 컨트롤러의 ROS 서비스를
**직접, 단 항상 타임아웃을 걸고** 부릅니다 (`ros_bridge.call()`). 검사 노드를
거치면 노드가 멈췄을 때 긴급 정지도 같이 멈추기 때문입니다.

## 테스트

```bash
cd backend
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt   # pytest 는 여기 있다
python3 -m pytest                                          # tests/ 전부
```

테스트 의존성은 `requirements-dev.txt` 로 따로 뒀습니다 — 마스터 PC 는
운영용으로만 설치합니다.

`pytest.ini` 가 두 가지를 대신합니다.

- `pythonpath = .` — 어디서 부르든 `app` 을 찾습니다.
- `-p no:launch_ros -p no:launch_testing` — **ROS 를 소싱한 셸에서 필요합니다.**
  소싱하면 `/opt/ros/jazzy` 의 `launch_testing` 이 pytest 플러그인으로 자동
  등록되는데, 그게 `lark` 를 import 하고 venv 에는 `lark` 가 없어서 테스트를
  하나도 모으기 전에 `ModuleNotFoundError` 로 죽습니다.

| 파일 | 무엇을 지키나 |
| --- | --- |
| `tests/test_stream.py` | WebSocket 큐·`/api/config` 상수 전달 |
| `tests/test_supervisor.py` | tmux 세션 상태·로그 |
| `tests/test_contact.py` | 접촉 감지 |
| `tests/test_teleop.py` | 텔레옵 목표 추종·관절 한계 |
| `tests/test_auth.py` | 운영자 토큰 + **제어 라우트에 인증이 빠지지 않았는지** |
| `tests/test_store.py` | 이력 목록 `limit` 상한 |
| `tests/test_judge_api.py` | 독립 판정 API 입력 검증·응답 계약·엔진 장애 처리 |

`test_auth.py` 의 라우트 커버리지 테스트가 중요합니다. 인증 로직이 깨지면
눈에 보이지만, **새 제어 라우트에 `dependencies=OPERATOR` 를 빠뜨리는 것**은
아무 증상 없이 그 엔드포인트만 열어놓습니다.

---

## 가상환경

시스템 파이썬을 더럽히지 않도록 가상환경을 쓰세요. `.venv/`는 `.gitignore`에 있습니다.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 비밀값

API 키, DB 접속 정보 등은 `.env`에 두고 커밋하지 않습니다.
`.env.example`에 키 이름만 적어두면 다른 사람이 뭘 채워야 할지 알 수 있습니다.
