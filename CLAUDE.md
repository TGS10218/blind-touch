# CLAUDE.md — 이 레포에서 작업하는 에이전트가 먼저 읽는 것

**BLIND TOUCH** — 카메라를 쓰지 않고, 협동로봇이 하나씩 눌러보고, 밀리는 힘의
모양만으로 불량을 가려내는 검사 셀입니다. 두산로키 부트캠프 B-2 조.

사람이 읽는 긴 설명은 [`docs/team-workflow.md`](docs/team-workflow.md) 에
있습니다. 이 파일은 **매 세션 자동으로 읽히는 짧은 규칙**입니다.

---

## 0. 🔒 제출 브랜치 격리 — 평소에는 무조건 무시합니다

`submission/rokey-evaluation` 은 **ROKEY 제출용으로 고정한 격리 브랜치**입니다.
일반 개발·리뷰·배포·문서 정리에서는 이 브랜치를 없는 것으로 취급합니다.

- 체크아웃·전환하거나 작업 기준 브랜치로 쓰지 않습니다
- `main` 또는 다른 브랜치와 merge·rebase·cherry-pick·동기화하지 않습니다
- 이 브랜치를 대상으로 또는 출발점으로 PR을 만들지 않습니다
- 오래됨, 충돌, CI 실패가 보여도 고치거나 정리하거나 삭제하지 않습니다
- 일반 작업은 항상 최신 `main`에서 시작합니다

**유일한 예외:** 사용자가 정확히 `submission/rokey-evaluation` 을 지정하면서
제출본 수정을 명시적으로 요청한 경우에만 해당 요청 범위에서 작업합니다.
그 외에는 `main` 변경을 제출 브랜치에 반영하지도, 제출 브랜치 변경을
`main`으로 가져오지도 않습니다.

---

## 1. 레인 — 남의 파일을 건드리지 않습니다

| 담당 | 디렉터리 |
| --- | --- |
| 노드 (한현준님) | `ws_cobot1/src/m0609_syringe_inspection/` — 팔 동작, 좌표, 시나리오, 판정 |
| 웹 | `backend/`, `frontend/` |

**접점은 `backend/app/node_contract.py` 하나뿐입니다.** 웹은 이 파일로만 검사
노드 패키지를 읽습니다. 다른 웹 파일에서 ROS 패키지를 직접 import 하지
마세요 — 부르는 곳이 흩어지면 화면과 노드의 판정이 갈립니다.

노드 담당이면 `node_contract.py` 를, 웹 담당이면 `ws_cobot1/` 를 건드리지
않습니다. 꼭 필요하면 [`docs/to-한현준.md`](docs/to-한현준.md) 에 적어
알립니다.

---

## 2. 하면 안 되는 것

**패키지·모듈을 통째로 복사하지 않습니다.**
실제로 판정 로직이 두 벌이 되어 **같은 개체에 화면과 노드가 다른 OK/NG 를
낼 수 있는 상태**가 된 적이 있습니다. 실험이 필요하면 사본이 아니라
**브랜치**(`experiment/<설명>`)나 파라미터(`config/inspection_params.yaml`)로
가릅니다.

**`judgment.py` 에 `rclpy` 를 import 하지 않습니다.**
ROS 없이 import 되어야 합니다. 웹의 합성 모드(`USE_ROS=0`)와 CI 가 정확히 그
환경이고, 붙이면 판정이 통째로 죽습니다. 노드 코드는 `judgment_node.py` 에
둡니다. 회귀 테스트가 막고 있습니다.

**CORS 미들웨어를 추가하지 않습니다.**
제어 API 가 커스텀 헤더(`X-Operator-Token`)를 요구해서 브라우저 preflight 가
막아주는 구조입니다. `allow_origins=["*"]` 를 켜는 순간 "악성 페이지에서
POST" 가 다시 열립니다.

**마스터 PC 에서 feature 브랜치를 체크아웃하지 않습니다.**
`backend/` 가 그 브랜치가 갈라진 시점으로 통째로 돌아갑니다. 웹은 멀쩡히
뜨는데 **판정 기준만 조용히 예전 것**이 됩니다. 마스터 PC 는 `main` 만.

> **마스터 PC 에서 브랜치를 팠으면 push 뒤 `git switch main` 으로 돌아옵니다.**
> `main` 직접 push 금지를 지키려면 브랜치를 파야 하는데, 돌아오라는 말이 없어서
> 2026-08-27 에 마스터 PC 가 `docs/result-report-p1b2` 를 반나절 물고 있었습니다.
> 사람이 아니라 **거기서 돌던 에이전트 세션**이 판 것이었습니다. 배포 타이머는
> 제대로 멈춰 섰지만(`scripts/master-deploy.sh:114`) 저널에만 남았고 아무도
> 보지 않았습니다. 지금은 화면 헤더가 빨간 칩으로 말합니다
> (`backend/app/repo_state.py`). 그래도 **돌아오는 것은 판 사람 몫입니다.**
> 커밋할 것이 여러 번 생기면 브랜치 대신 워크트리를 쓰세요
> ([`docs/worktree-setup.md`](docs/worktree-setup.md)).

**`git add -A` 를 쓰지 않습니다.** 파일을 지정해서 스테이징합니다.
남이 편집 중인 파일까지 쓸어담습니다 (실제로 사고가 났습니다).

---

## 3. 커밋·푸시 전에 확인할 것

```bash
git branch --show-current       # 내가 있는 브랜치가 맞나
git fetch origin && git status  # main 이 움직였나

python -m ruff check .           # 린트 — 버그만 봅니다 (스타일 아님)

cd backend && python -m pytest -q > /tmp/t.txt 2>&1; echo $?
# 0 이 아니면 푸시 금지. `pytest | tail` 은 종료코드를 가립니다
```

한 PC 에서 세션을 여러 개 돌리면 **워크트리**를 씁니다. 폴더 하나를 둘이
쓰면 한쪽의 `git switch` 가 다른 쪽 발밑을 바꿉니다 — 하루에 네 번 났습니다.
절차는 [`docs/worktree-setup.md`](docs/worktree-setup.md) 에 있습니다.

`main` 직접 push 는 팀 합의상 금지입니다([`CONTRIBUTING.md`](CONTRIBUTING.md)).
지시가 있을 때만 예외로 합니다.

---

## 4. 테스트

```bash
cd backend && python -m pytest                       # 웹 (pytest.ini 가 경로·플러그인 처리)
cd ws_cobot1/src/m0609_syringe_inspection && python -m pytest test -q   # 판정 로직
cd ws_cobot1/src/m0609_force_log_test && python -m pytest   # 파라미터 조정 도구 (pytest.ini 가 처리)
```

ROS 를 소싱한 셸에서는 `/opt/ros` 의 `launch_testing` 플러그인이 `lark` 를 못
찾아 **수집 전에** 죽습니다. `backend/pytest.ini` 가 이미 꺼두었습니다.

새 제어 라우트를 추가하면 `tests/test_auth.py` 의 커버리지 테스트가
`dependencies=OPERATOR` 누락을 잡습니다. 그게 빠지면 **아무 증상 없이 그
엔드포인트만 열립니다.**

`m0609_force_log_test` 는 검사 노드와 **같은 판정 함수에 같은 입력**을 넣는지를
봅니다. 갈리는 곳은 판정 함수가 아니라 늘 입력이었습니다 — `stop_z` 의 좌표계
(절대 base Z 가 아니라 하강 시작점 대비 상대 변위), `disp` 의 원점(녹화 시작이
아니라 `amovel` 직후), tare 기준. 이게 어긋나면 **에러 없이 판정만 달라집니다.**
`dsr_msgs2` 가 없어도 돌도록 `test/conftest.py` 가 서비스 타입만 세워둡니다.

---

## 5. 로봇

- 실기는 **한 번에 한 명**. 컨트롤러가 제어 연결을 하나만 받습니다.
  슬랙(`#9기_실습1_b그룹_2조`)에 시작·종료를 알립니다
- 로봇은 **웹 운전 패널에서** 켭니다. SSH 로 `ros2 launch` 하면 그 셸의
  `ROS_DOMAIN_ID` 로 떠서, 백엔드와 다르면 **에러 없이 곡선만 안 옵니다**
- 현장에 E-Stop 을 누를 사람이 있을 때만 실기를 돌립니다

---

## 6. 문서 관례

- 사람 호칭은 **이름 + 님** (한현준님, 이원호님, 박성은님, 임재범님).
  문서는 제3자가 읽으므로 "내 브라우저" 같은 1인칭을 쓰지 않습니다
- **텍스트를 먼저 읽습니다.** `.md`, `.txt`, 코드, 설정 파일처럼 바로 읽히는
  텍스트가 있으면 그것부터 봅니다. PDF, 이미지, 영상은 **토큰을 빠르게 많이
  씁니다.** 같은 내용이 텍스트로도 있으면 PDF/이미지는 후순위입니다
- **PDF·이미지·영상은 필요할 때만 읽습니다.** 텍스트만으로 충분히 판단되면
  열지 않습니다. 예: 문서 원문이 PDF에만 있거나, 화면 배치·도면·사진·그래프처럼
  **시각 정보 자체가 핵심인 경우**에만 봅니다
- 남에게 알릴 것은 [`docs/to-<이름>.md`](docs/) 에 씁니다. **결론만 적지 않고
  어느 파일 몇 번째 줄이 어떤 근거로 그런지, 어떻게 직접 확인하는지**까지
  씁니다. 적는 사람도 틀릴 수 있습니다
- 새 문서를 만들면 [`docs/README.md`](docs/README.md) 목록에 한 줄 넣습니다

---

## 7. 더 볼 것

| 문서 | 내용 |
| --- | --- |
| [`docs/worktree-setup.md`](docs/worktree-setup.md) | 한 레포를 여러 세션이 쓸 때 — 워크트리 |
| [`docker/README.md`](docker/README.md) | 로봇 없이 `colcon build` 확인 — 컨테이너, CI |
| [`docs/team-workflow.md`](docs/team-workflow.md) | 동시 작업 — 마스터 PC 배포, 브링업, 실기 순서표, 원격 관찰 |
| [`backend/README.md`](backend/README.md) | 웹 백엔드 — API, 인증, 판정 기준, 운전 패널 |
| [`docs/codex-proposals.md`](docs/codex-proposals.md) | 교차 검토 기록 — 제안, 반영 결과, 반론 |
| [`docs/remote-access.md`](docs/remote-access.md) | Tailscale·SSH·tmux, 안전 수칙 |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | 브랜치·커밋·PR 규칙 |
