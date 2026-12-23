# DevOps — 자동으로 도는 것, 빨간불이 떴을 때

**기준: `main` `e31eec9` · 2026-08-27**

이 문서는 **"내 코드가 남의 발밑을 무너뜨리지 않는지, 로봇 없이 어떻게
확인하나"** 하나를 다룹니다.

- 브랜치·커밋·PR 규칙 → [`CONTRIBUTING.md`](../CONTRIBUTING.md)
- 로봇·마스터 PC 를 동시에 쓸 때 → [`docs/team-workflow.md`](team-workflow.md)
- 한 레포를 여러 세션이 쓸 때 → [`docs/worktree-setup.md`](worktree-setup.md)
- 컨테이너 자체의 사용법 → [`docker/README.md`](../docker/README.md)

---

## 1. 왜 이걸 만들었나 — 병목은 코드가 아니라 순번이었습니다

실기 검증은 **마스터 PC 제어권이 한 번에 한 명**입니다. 컨트롤러가 제어
연결을 하나만 받기 때문입니다. 그래서 순번을 기다려야 하는데, 그 귀한
순번을 써서 발견하던 것 중 상당수가 **로봇이 전혀 필요 없는 것들**이었습니다.

| 실기 앞에서 발견하던 것 | 로봇이 필요한가 |
| --- | --- |
| `from ... import` 없는 이름 (오타) | ❌ |
| `package.xml` 에 빠진 의존 | ❌ |
| `setup.py` `entry_points` 오타 → `ros2 run` 이 노드를 못 찾음 | ❌ |
| `config` 가 share 에 안 실려서 launch 가 죽음 | ❌ |
| 판정 기준이 화면과 노드에서 갈림 | ❌ |
| 모션이 실제로 그 자세로 가는가 | ✅ |
| 외력이 실제로 수신되는가 | ✅ |
| 컨트롤러 통신·브링업 | ✅ |

위 표의 ❌ 다섯 줄을 **PR 단계로 옮긴 것**이 지금의 CI 입니다. ✅ 세 줄은
여전히 실기에서만 확인됩니다 — 그건 CI 가 대신할 수 없습니다.

---

## 2. 한 장 요약 — 무엇이 언제 도는가

`.github/workflows/ci.yml` 에 잡이 둘 있습니다. **PR 을 올리거나 푸시할
때마다**, 그리고 `main` 에 머지될 때마다 돕니다.

| 잡 | 무엇을 보나 | 시간 | 로봇/ROS |
| --- | --- | --- | --- |
| `tests` | **린트(버그만)** + 웹 백엔드 248건 + 노드·판정 99건(1 skipped) + 노드 문법 | ~1분 30초 | 둘 다 불필요 |
| `ros-build` | **실제 `colcon build`** + import + 실행파일 + launch | ~50초 (캐시 후) | ROS 필요 (컨테이너가 제공) |

같은 브랜치에 연달아 푸시하면 **앞 실행이 자동 취소됩니다**
(`concurrency`). 어차피 볼 것은 마지막 커밋의 결과입니다.
`main` 은 취소하지 않습니다 — 머지된 커밋마다 결과가 남아야 "언제부터
깨졌나" 를 되짚을 수 있습니다.

---

## 3. `tests` 잡 — ROS 없이 도는 것 전부

```
린트 (버그만)      python -m ruff check .
웹 백엔드          cd backend && python -m pytest              248건
검사 노드·판정      .../m0609_syringe_inspection && pytest test   99건 + 1 skipped  (실측 곡선 5종 포함)
ROS 노드 문법       python -m compileall -q ws_cobot1/src
```

**린트는 스타일을 안 봅니다.** 미정의 이름(`F821`)·안 쓰는 import·placeholder
없는 f-string 같은 **실수만** 봅니다 (범위는 [`ruff.toml`](../ruff.toml)).
스타일까지 켜면 기존 코드 전체가 빨간불이 나서 진짜 문제가 그 소음에 묻힙니다.

테스트보다 **먼저** 돌립니다 — 오타 하나면 45초짜리 pytest 를 기다릴 것 없이
2초 만에 빨간불이 뜹니다.

`ws_cobot1/` 은 제외돼 있습니다. 노드 레인이라(CLAUDE.md §1) 지금 걸리는
17건을 여기서 치울 수 없습니다. 노드 담당이 켤 때는 `ruff.toml` 의 exclude
에서 한 줄 지우고 **같은 커밋에서 위반을 같이 치우면** 됩니다 — 남겨두면
다음 사람이 "원래 빨간색" 으로 배웁니다.

**판정 로직이 여기서 도는 이유**가 중요합니다. `judgment.py` 는
`rclpy` 를 import 하지 않습니다. 그래서 ROS 없이 그냥 돕니다 — 그리고
**웹이 부르는 것과 정확히 같은 코드**입니다. 화면과 노드가 다른 OK/NG 를
내는 상황을 이 한 줄이 막습니다.

> `judgment.py` 에 `rclpy` 를 붙이면 이 잡이 통째로 죽습니다. ROS 코드는
> `judgment_node.py` 에 둡니다. 회귀 테스트가 막고 있습니다.

**새 제어 라우트를 추가하면** `tests/test_auth.py` 의 커버리지 테스트가
`dependencies=OPERATOR` 누락을 잡습니다. 그게 빠지면 **아무 증상 없이 그
엔드포인트만 열립니다** — 화면으로는 절대 안 보입니다.

---

## 4. `ros-build` 잡 — 진짜로 빌드합니다

공식 `ros:jazzy-ros-base` 컨테이너 안에서 돕니다. 두산 의존 중
**우리가 실제로 쓰는 두 개**(`dsr_msgs2` `dsr_common2`)만 받아서 빌드하고,
그 위에 `ws_cobot1` 을 올립니다.

최신 통과 근거(`e31eec9` 직전 PR [#35](https://github.com/jaebeom/ROKEY_P1_B2/pull/35), [run #33039246548](https://github.com/jaebeom/ROKEY_P1_B2/actions/runs/33039246548)):

```
── colcon build ──────────────────────────────────────────
Summary: 4 packages finished [4.43s]

── 노드가 실제로 import 되는가 ───────────────────────────
  ok   m0609_syringe_inspection.inspection_node
  ok   m0609_syringe_inspection.judgment_node
  ok   m0609_syringe_inspection.force_logger
  ok   m0609_syringe_inspection.process_manager
  ok   m0609_picknplace.dsr_task

── 실행 파일이 등록되어 있는가 ───────────────────────────
  ok   inspection_node
  ok   judgment_node
  ok   replay_node

── launch 파일이 파싱되는가 ──────────────────────────────
  ok   config/inspection_params.yaml
  ok   config/poses.yaml
  ok   launch/inspection.launch.py

✅ 빌드 검증 통과
```

네 단계가 **각각 다른 것을 잡습니다.** 하나로 합칠 수 없습니다:

| 단계 | 이게 없으면 |
| --- | --- |
| `colcon build` | 빌드 자체가 깨진 것을 실기에서 발견 |
| import | 빌드는 통과하는데 `ros2 run` 이 즉사 (import 오타·빠진 의존) |
| `ros2 pkg executables` | 빌드도 import 도 통과. `ros2 run` 이 **노드를 못 찾을** 뿐 (`entry_points` 오타) |
| share 확인 | launch 가 `get_package_share_directory` 에서 죽음 (`data_files` 누락) |

### 왜 두 패키지만 받나

`package.xml` 기준으로 우리가 실제로 의존하는 것이 그 둘입니다.

```bash
grep -h "<depend>" ws_cobot1/src/*/package.xml | sort -u
```

전체를 받으면 컨트롤러·gazebo·moveit 까지 딸려와 빌드가 몇 배가 되는데,
**빌드 검증에는 필요 없습니다.** 늘려야 하면 `docker/setup-dsr-deps.sh` 의
`DSR_PKGS` 를 고치되, **늘리기 전에 `package.xml` 을 먼저 보세요** —
거기 없는 것을 여기 넣으면 빌드는 되는데 실기에서 rosdep 이 못 잡습니다.

### 시간과 캐시

`dsr_msgs2` 는 메시지 생성이라 콜드 빌드가 **9분 26초** 걸립니다. 그래서
`/opt/dsr_ws` 를 통째로 캐시합니다 (키: `docker/setup-dsr-deps.sh` 해시).
캐시가 먹으면 **잡 전체가 49초**입니다. 그중 `ws_cobot1` 빌드+검사는 7초.

계속 몇 분씩 걸리면 캐시 키가 매번 바뀌는 것이니 그때 손봅니다.

---

## 5. 여기서 **못** 잡는 것 — 이 경계를 흐리면 안 됩니다

- **모션** — 로봇이 실제로 그 자세로 가는가
- **외력 수신** — `get_tool_force` 가 실제 값을 주는가
- **컨트롤러 통신·브링업** — 서비스가 실제로 뜨는가
- **실기 브링업 전체** — 컨트롤러·gazebo·moveit 은 빌드에서 뺐습니다

**CI 가 초록이어도 실기에서 깨질 수 있습니다.** 반대로 CI 가 빨간색이면
실기에서도 확실히 깨집니다. 그게 이 잡의 전부이고, 그것으로 충분합니다 —
순번을 안 써도 되니까요.

실기는 여전히 마스터 PC 의 `ws_dsr` 를 그대로 씁니다.

---

## 6. 빨간불이 떴을 때 — 순서대로

### ① 로그부터 봅니다. 추측하지 않습니다

GitHub PR 화면에서 빨간 X → `Details`. 또는:

```bash
# 실패한 단계의 이름과 그 아래 첫 에러 줄을 찾습니다
```

**첫 에러 줄이 원인입니다.** 그 아래로 쏟아지는 것은 대개 그 결과입니다.

### ② 내 자리에서 재현합니다

CI 만 보고 고치면 두 번 세 번 푸시하게 됩니다. **한 번의 검증된 푸시가
세 번의 짐작보다 낫습니다.**

```bash
cd backend && python -m pytest -q > /tmp/t.txt 2>&1; echo $?
# 0 이 아니면 푸시 금지. `pytest | tail` 은 종료코드를 가립니다
```

`ros-build` 가 빨간색이면 컨테이너에서 (아래 §7).

### ③ 못 고치겠으면 그 자리에 적습니다

혼자 30분 이상 붙들지 마세요. PR 코멘트나
[`docs/to-<이름>.md`](README.md#to-이름md-는-무엇인가) 에 **어느 단계가
어떤 메시지로 죽는지** 적으면 됩니다. 결론만 적지 않습니다.

### ④ "플레이크" 는 원인이 아닙니다

재실행으로 넘기기 전에, 정말 우리 코드와 무관한지 확인합니다. 그 판단이
안 서면 진짜 실패로 취급하는 편이 항상 낫습니다.

**테스트를 지우거나 skip 해서 초록을 만들지 않습니다.** 그건 실기에서
같은 문제를 다시 만나되, 이번에는 아무 경고도 없이 만나는 길입니다.

---

## 7. 올리기 전에 내 자리에서 — 컨테이너

### 어디서 돌리나 — **개인 PC 입니다. 마스터 PC 가 아닙니다**

| | 마스터 PC | 개인 노트북 |
| --- | --- | --- |
| ROS | `ws_dsr` 로 이미 전부 있음 | 없음 → 컨테이너가 대신 |
| 브랜치 | **`main` 만** | 작업 브랜치 자유 |
| 이 컨테이너 | 필요 없음 | 여기서 씁니다 |

마스터 PC 에서 feature 브랜치를 체크아웃하면 `backend/` 가 그 브랜치가
갈라진 시점으로 통째로 돌아갑니다 — **웹은 멀쩡히 뜨는데 판정 기준만
조용히 예전 것**이 됩니다. 그래서 마스터 PC 는 `main` 만 둡니다.

### 명령

**레포 루트에서** 돌립니다 (`docker/` 안이 아닙니다):

```bash
docker build -f docker/Dockerfile -t rokey-ros .   # 처음 한 번
docker run --rm -it -v "$PWD":/work rokey-ros
# 컨테이너 안에서
bash docker/build-check.sh
```

마지막 `.` 이 빌드 컨텍스트입니다. `cd docker` 후에 빌드하면 이미지가
`scripts/ros_source.sh` 를 못 가져와서 실패합니다 — `COPY` 는 컨텍스트
바깥을 못 봅니다.

`-v "$PWD":/work` 로 레포를 그대로 물리므로 **호스트에서 고치면 컨테이너
안에 바로 반영됩니다.** 컨테이너 안에서 편집할 필요 없습니다.

### 도커를 안 깔아도 됩니다

PR 을 올리면 CI 가 **같은 스크립트**를 돌립니다. 컨테이너는 "PR 올리기
전에 미리 보고 싶을 때" 용입니다.

판정 로직만 보려면 컨테이너도 ROS 도 필요 없습니다:

```bash
cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q
```

### CI 와 컨테이너가 같은 스크립트를 부릅니다

```
docker/setup-dsr-deps.sh   ← Dockerfile 과 ci.yml 이 둘 다 부름
docker/build-check.sh      ← 컨테이너 안에서, 그리고 ci.yml 이 부름
```

두 벌로 적으면 한쪽만 고쳐져서 **"CI 는 되는데 내 컨테이너는 안 된다"** 가
됩니다. 검사를 고칠 일이 생기면 스크립트를 고치세요. `ci.yml` 에 명령을
직접 적지 않습니다.

---

## 8. 검사를 하나 더 붙이려면

| 붙일 것 | 어디 |
| --- | --- |
| ROS 없이 도는 파이썬 검사 | `ci.yml` 의 `tests` 잡에 한 단계 |
| 빌드/패키징에 관한 것 | `docker/build-check.sh` (CI 와 컨테이너가 같이 씁니다) |
| 새 두산 패키지 의존 | `docker/setup-dsr-deps.sh` 의 `DSR_PKGS` — **`package.xml` 부터 보고** |

**새 검사는 실패하는 것을 먼저 확인하고 붙입니다.** 통과만 시켜본 검사는
"정말 잡히는지" 를 아무도 모릅니다. 실제로 이번에 붙인 `ros-build` 도,
일부러 예전 코드로 되돌려 같은 자리에서 죽는 것을 확인하고 나서야
"고쳐졌다" 고 말할 수 있었습니다 (§10).

---

## 9. 협업 흐름 — 자동화가 대신 못 해주는 것

CI 는 **코드가 깨졌는지**만 봅니다. **작업이 벌어졌는지**는 못 봅니다.
그건 사람이 합니다.

### PR 은 완성 후가 아니라 시작할 때 올립니다 (Draft)

Draft PR 은 "아직 머지하지 마세요, 그런데 제가 뭘 하고 있는지는
보세요" 입니다. 올리는 순간부터 CI 가 매 푸시마다 돌기 시작하고,
남들이 내 방향을 볼 수 있습니다.

완성한 다음에 올리면, 방향이 틀렸을 때 **되돌릴 양이 최대**인 시점에
알게 됩니다.

### 브랜치가 벌어지면 비용은 제곱으로 붙습니다

| 벌어진 정도 | 머지 비용 |
| --- | --- |
| 몇 커밋 | 자동 머지 |
| 하루치 | 충돌 한두 개, 몇 분 |
| 며칠치 | 겹친 파일마다 손으로. 어느 쪽이 맞는지 판단 필요 |
| 몇십 커밋 | 어느 쪽 로직이 맞는지 **원저자 아니면 판단 불가** |

그래서 **하루 한 번은 `main` 을 당겨옵니다.** 충돌이 나면 그날 것만
풉니다. 오래 미루면 남의 로직까지 읽어야 합니다.

```bash
git fetch origin && git merge origin/main
# 충돌 나면 그 파일만 풀고
cd backend && python -m pytest -q > /tmp/t.txt 2>&1; echo $?   # 0 확인
git push -u origin <내-브랜치>
```

**rebase 가 아니라 merge 를 씁니다.** 남이 이미 내 브랜치를 받아갔을 수
있고, rebase 는 그 사람 체크아웃을 깨뜨립니다. 머지 커밋이 지저분해
보여도 그게 안전합니다.

### 남이 알아야 하는 것은 `docs/to-<이름>.md` 에

머지 커밋 메시지만으로는 부족합니다. 통합하면서 발견한 문제, 그 사이
`main` 에서 바뀌어 상대 작업에 영향이 가는 것, 답이 필요한 질문 — 이런 건
상대가 찾아보지 않으면 영영 모릅니다.

**결론만 적지 않습니다.** "이게 틀렸다" 가 아니라 **어느 파일 몇 번째
줄이, 어떤 근거로 틀렸고, 어떻게 확인할 수 있는지**까지 씁니다. 적는
사람도 틀릴 수 있으니 확인 경로를 남깁니다.

왕복이 두 번 이상 필요해 보이면 md 로 계속하지 말고 GitHub Issue 를
파세요. 이슈에는 댓글·알림·@멘션이 있습니다.

### 마스터 PC 는 자동으로 최신을 물게 할 수 있습니다

`main` 이 움직였는데 마스터 PC 가 예전 것을 물고 있으면 **판정 기준만
조용히 예전 것**이 됩니다 (§10 과 같은 종류의 사고). 그걸 사람이 기억해서
당기는 대신, 마스터 PC 에 **systemd 타이머**를 겁니다:

```bash
cp ~/ROKEY_P1_B2/scripts/systemd/rokey-deploy.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rokey-deploy.timer
sudo loginctl enable-linger "$USER"      # 로그아웃해도 계속 돌게
```

3분마다 `main` 을 보고, 움직였으면 **안전 게이트를 통과할 때만** 서버를
내렸다 pull 하고 다시 띄웁니다. 절차는
[`scripts/master-deploy.sh`](../scripts/master-deploy.sh) 한 곳에 있고
(타이머도 슬래시 명령도 이걸 부릅니다), 설치·확인·함정은
[`master-deploy.md`](master-deploy.md) 에 있습니다. 게이트의 핵심은 이것입니다:

- **검사가 도는 중이면 아무것도 안 합니다.** 검사 노드는 백엔드와 다른
  tmux 세션에서 돌기 때문에, 백엔드를 내려도 **로봇은 계속 움직입니다** —
  화면만 사라지고 아무도 못 보는 상태가 됩니다
- 브랜치가 `main` 이 아니거나 작업 트리가 더러우면 **건드리지 않고 보고만**
  합니다
- 테스트가 빨간색이면 **원래 커밋으로 되돌리고** 다시 띄웁니다
- 뜬 뒤 `mode` 가 `ros` 인지 확인합니다. `synthetic` 이면 화면은 멀쩡한데
  곡선이 가짜입니다

로봇은 움직이지 않습니다. 화면을 최신으로 유지할 뿐입니다.

돌고 있는지 확인:

```bash
systemctl --user list-timers rokey-deploy.timer   # 다음 실행 시각
journalctl --user -u rokey-deploy -n 50           # 지난 판들 (판마다 최소 한 줄)
cd ~/ROKEY_P1_B2 && git reflog --date=iso -10     # pull 이 실제로 언제 일어났나
```

**로그가 없다는 것이 "잘 돌고 있다" 는 뜻이 아닙니다.** 할 일이 없어도
`변경 없음 (abc1234)` 한 줄은 남습니다. 3분 넘게 안 늘면 타이머가 안 도는
겁니다 — `loginctl show-user "$USER" | grep Linger` 를 보세요.

> Claude 세션의 `/loop 3m /master-deploy` 로도 되지만 권하지 않습니다.
> 세션이 열려 있어야 하고, 토큰을 쓰고, 재부팅을 못 넘깁니다. 타이머는
> 셋 다 해결합니다. 슬래시 명령은 **사람이 지금 한 판 돌려보고 결과를
> 읽고 싶을 때** 쓰세요.

### 한 PC 에서 세션을 여러 개 돌리면 워크트리

폴더 하나를 둘이 쓰면 한쪽의 `git switch` 가 다른 쪽 발밑을 바꿉니다.
하루에 네 번 났습니다. 절차는
[`docs/worktree-setup.md`](worktree-setup.md).

---

## 10. 실제로 났던 사고 — CI 를 만들면서

이 CI 자체가 처음 두 번 죽었습니다. **둘 다 남기는 이유는, 같은 종류가
또 날 것이기 때문입니다.**

### 10.1 `set -u` 아래에서 ROS 를 직접 `source` 했습니다

```
/opt/ros/jazzy/setup.bash: line 8: AMENT_TRACE_SETUP_FILES: unbound variable
```

colcon 이 만드는 `setup.bash` 는 미정의 변수를 참조합니다. `set -u` 를
켠 스크립트에서 그냥 `source` 하면 그 자리에서 즉사합니다.

**레포에 이미 그걸 감싸는 헬퍼가 있었습니다** —
`scripts/ros_source.sh`. 코드 리뷰에도 같은 항목이 적혀 있었고
([`code-review-2026-08-22.md`](code-review-2026-08-22.md) §1.5), 새로 짠
스크립트만 그걸 안 거치고 있었습니다.

> **교훈**: 새 스크립트를 짜기 전에 `scripts/` 를 먼저 봅니다. 이미 있는
> 것을 다시 짜면, 고칠 곳이 두 곳이 됩니다.

### 10.2 헬퍼 경로를 `cd` 뒤에 풀었습니다 — 메시지 없이 exit 1

`BASH_SOURCE` 는 **부른 그대로**입니다. CI 는
`bash docker/setup-dsr-deps.sh` 로 부르니 상대 경로인데, 스크립트가
`cd "$DSR_WS/src"` 를 한 **뒤에** 그 경로를 풀고 있었습니다. 그래서
엉뚱한 곳을 보고, fallback 까지 빗나가고, `set -e` 아래 `source` 실패라
**아무 메시지 없이** 죽었습니다.

고친 것 둘:
- 경로 해석을 스크립트 맨 위로 (어떤 `cd` 보다 먼저)
- 둘 다 없으면 **어디를 봤는지 찍고** 죽게

두 번째 고침은 CI 를 또 태우지 않으려고 **스텁으로 세 경우를 재현해서**
확인했습니다: CI 처럼 상대경로 호출 / 이미지 안(레포 없음) / 둘 다 없음.
그리고 **예전 코드로 되돌리면 같은 자리에서 죽는 것**도 확인했습니다.

> **교훈**: 조용히 죽는 스크립트를 남기지 않습니다. 실패 경로마다 "무엇을
> 어디서 못 찾았는지" 를 찍습니다. 다음 사람이 로그만 보고 알 수 있게.

### 10.3 취소되지 않는 잡이 겹쳐 쌓였습니다

위를 고치는 동안 10분짜리 `ros-build` 두 개가 동시에 러너를 붙들고
있었습니다. `concurrency` 가 없어서 앞 실행이 안 죽은 것입니다.

붙인 뒤로는 같은 브랜치의 앞 실행이 자동 취소됩니다. `main` 은 예외 —
머지된 커밋마다 결과가 남아야 하니까요.

---

## 11. 지금 검증되지 않은 것

정직하게 남깁니다.

- **`docker/Dockerfile` 의 `COPY` 경로는 CI 가 지나가지 않습니다.** CI 는
  공식 이미지를 쓰고 스크립트만 부르기 때문입니다. 개인 PC 에서 한 번
  `docker build -f docker/Dockerfile -t rokey-ros .` 를 돌려봐야 확실합니다
- **실기 브링업은 이 컨테이너로 못 합니다** — 설계상 그렇습니다 (§4)
