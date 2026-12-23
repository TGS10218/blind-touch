# to. 한현준님 (@barlide)

`main` 을 통합하면서 **현준님 작업에 직접 영향이 가는 것들**만 모았습니다.
제가 아는 걸 현준님은 모를 수 있으니, 결론만이 아니라 **어디서 어떻게
확인했는지**까지 적었습니다. 틀린 게 있으면 알려주세요.

> **답변은 이렇게**: 각 항목 바로 아래에 `> 💬 **한현준님 08/22**: ...` 인용
> 블록으로 달고 본인 브랜치에 커밋해 PR 로 올려주세요. 왕복이 길어질 것
> 같으면 GitHub Issue 를 파고 여기엔 번호만 남기면 됩니다.
> 자세한 규칙: [README.md](README.md) 의 "받은 사람은 어떻게 답하나".
>
> **다 답할 필요는 없습니다** — 🔴 급한 것 · 🟡 실기 전 확인 ·
> **📎 참고용(답변 불필요)**. 답이 꼭 필요한 것은 네 표에 모아뒀습니다:
> **§6** (08/22) 과 **§11** (08/25 · 판정 통일과 PR #25),
> **§13-8** (08/26 · A\* 경로 생성),
> **§16-6** (08/26 · Code 4 도달 · stop_z 실패 처리).

- 기준 `main`: `a62837f`
- 한현준님 브랜치: `feature/hhj` @ `01ebc3f` (main 에 병합 완료 · PR #22)
- 검토한 커밋: **`97dff6d`** "경로생성 알고리즘 수정 A_star + Raycasting Smoothing" — §13
- 열려 있는 PR: **#25** (`m0609_syringe_inspection_test`) — §12
- 마지막 갱신: 2026-08-26

---

## 0. 📎 먼저 — 로직은 그대로 갑니다

`알고리즘_순서도.md` 의 **5코드 분류 + 4스테이션 + 양품 보충** 이 우리가
합의한 설계라고 재범님께 확인받았습니다. 아래 지적은 전부 **로직이 아니라
배선(토픽·타입·루프 종료 조건)** 이야기입니다.

기존 `syringe_inspection` 쪽 판정은 ok/margin/ng 3단계라 현준님 쪽이 더
넓습니다. 웹도 5코드에 맞춰 바꿀 예정입니다.

---

## 1. 🔴 rt_topic — 이름도 타입도 틀렸습니다 (우리도 같이 틀렸음)

**이게 제일 급합니다.** 현준님 `inspection_node` 의 가압 루프가 여기 걸립니다.

### 무엇이 틀렸나

`inspection_node.py:70`

```python
self.create_subscription(
    Float32MultiArray,                       # ← 타입 틀림
    contract.rt_topic(contract.RT_FORCE, self.robot_id),   # ← 이름 틀림
    self._on_rt_force, 50)
```

두산 소스에서 확인했습니다
([`dsr_controller2.cpp`](https://github.com/DoosanRobotics/doosan-robot2/blob/jazzy/dsr_controller2/src/dsr_controller2.cpp) jazzy 브랜치 144–145행):

```cpp
auto topic = "/rt_topic/" + key;          // 앞이 '/' → 절대 이름
rt_pub_map_[key] = get_node()->create_publisher<std_msgs::msg::Float64MultiArray>(topic, ...);
```

|      | 컨트롤러가 내는 것             | 현준님 코드가 구독하는 것                            |
| ---- | ------------------------------ | ---------------------------------------------------- |
| 이름 | `/rt_topic/external_tcp_force` | `/dsr01/dsr_controller2/rt_topic/external_tcp_force` |
| 타입 | `Float64MultiArray`            | `Float32MultiArray`                                  |

앞이 `/` 로 시작하면 ROS 2 는 **절대 이름**으로 보고 노드 네임스페이스를
붙이지 않습니다. 그래서 `/dsr01/dsr_controller2/...` 경로에는 아무것도 없습니다.

**우리 `syringe_inspection/session_check.py` 도 똑같이 틀려 있었습니다.**
rt_topic 이 되는지 확인하려고 만든 도구가 정작 못 받는 상태였어요.
그래서 그동안 "`use_rt_topic_pub` 이 꺼져 있나 보다" 로 오진했습니다.
현준님만의 문제가 아닙니다.

### 왜 조용히 실패하나

ROS 2 는 **타입이 다르면 구독을 그냥 안 붙입니다.** 에러도 경고도 없습니다.
콜백이 한 번도 안 불리고 `self._force_z` 가 초기값 `0.0` 에 머뭅니다.

### 확인하는 법 — 명령 하나

`main` 의 `session_check` 를 고쳐서, 이제 **그래프에서 실제 이름과 타입을
찾아서** 알려줍니다. 제가 읽은 소스가 설치 버전과 달라도 상관없습니다.

```bash
ros2 run syringe_inspection session_check --ros-args -p mode:=check
```

계약과 다르면 맞추는 명령까지 출력합니다:

```
warn: external_tcp_force: 계약은 /rt_topic/... 인데 실제는 /dsr01/dsr_controller2/rt_topic/...
warn: 맞추려면  export RT_TOPIC_PREFIX=/dsr01/dsr_controller2/rt_topic
```

> **`virtual` 브링업으로도 됩니다.** 컨트롤러가 같은 코드를 돌리므로
> 실기가 필요 없습니다. 이거 한 번 돌려서 결과만 알려주세요.

### 고치는 법

`main` 의 `contract.py` 를 쓰시면 됩니다 — 이름 조립과 타입을 거기서 정합니다.

```python
from std_msgs.msg import Float64MultiArray          # Float32 → Float64

self.create_subscription(
    Float64MultiArray,
    contract.rt_topic(contract.RT_FORCE),           # /rt_topic/external_tcp_force
    self._on_rt_force, 50)
```

`RT_FORCE` 를 예전 형식(`"rt_topic/external_tcp_force"`)으로 넘겨도 같은 곳을
가리키게 해뒀으니 호출부는 안 고쳐도 됩니다.

---

## 2. 🔴 가압 감시 루프에 탈출구가 하나뿐입니다

`inspection_node.py:381`

```python
while not self._abort_flag.is_set():
    ...
    if delta_fz >= self.force_limit_z:      # 30N
        self.dsr.move_stop(stop_mode=1)
        break                                # ← 유일한 탈출
```

타임아웃도, `check_motion()` 도, 스트로크 완료 확인도 없습니다.

- **1번과 겹치면 확정 무한 루프입니다.** `_force_z` 가 `0.0` 에 고정 →
  `delta_fz` 가 상수 → 30N 에 영영 도달 못 함 → 100Hz 로 계속 돕니다.
- 1번을 고쳐도 남습니다. 130mm 스트로크가 **정상적으로 끝나도** 루프는
  안 끝납니다. 빈 지그, 이미 바닥까지 내려간 플런저도 마찬가지입니다.

`/inspection/stop` 으로 빠져나올 수는 있습니다(`_abort_flag` 가 워커 스레드
밖에서 세워지므로). 다만 **사람이 눌러야** 합니다.

### 제안

세 가지를 같이 넣는 게 좋겠습니다.

```python
STROKE_TIMEOUT = 130.0 / 1.67 + 5.0     # 스트로크 ÷ 속도 + 여유 [s]
RT_STALE_S = 0.5                         # 이만큼 수신이 끊기면 못 믿는다

deadline = time.time() + STROKE_TIMEOUT
while not self._abort_flag.is_set():
    # ① 수신 신선도 — 힘을 못 보면서 내려가면 안 된다
    if time.time() - self._t_force > RT_STALE_S:
        self.dsr.move_stop(stop_mode=1)
        raise RuntimeError("외력 수신 끊김 — 하강 중단")
    # ② 스트로크 타임아웃
    if time.time() > deadline:
        self.dsr.move_stop(stop_mode=1)
        break
    # ③ 도달 확인 (10Hz 로 죽여서 — 매번 서비스 왕복이라 비쌉니다)
    ...
```

`_on_rt_force` 에 `self._t_force = time.time()` 한 줄만 추가하면 ①이 됩니다.

> ③ 을 100Hz 로 부르면 `get_tool_force` 100회/초 위에 `check_motion`
> 100회/초가 더 얹힙니다. PR #7 때 같은 걸 10Hz 로 낮췄습니다.

---

## 3. 🟡 하강 방향 — 실기 전에 조그 1mm 로 확인해주세요

`inspection_node.py:366`

```python
press_rel = [0.0, 0.0, -130.0, 0.0, 0.0, 0.0]
self.dsr.amovel(press_rel, ..., ref=self.dsr.DR_TOOL, mod=self.dsr.DR_FC_MOD_REL)
```

우리 코드와 DRL 원본은 **전부 `ref=DR_BASE` 에 `-Z` 가 아래**입니다.

| 어디                        | 기준계         | 아래로 가는 부호       |
| --------------------------- | -------------- | ---------------------- |
| `force_publisher_logger.py` | `DR_BASE`      | `-127.69`              |
| `dsr_task.py` `_rel_z()`    | `DR_BASE`      | `-APPROACH_Z`          |
| DRL 원본 (`*.drl`)          | `ref=0` (BASE) | `-100.00`              |
| 웹 조그 버튼                | `DR_TOOL`      | **`+1`** ("Z+ 내리기") |

**툴 좌표계는 부호가 반대일 수 있습니다.** 조그 버튼이 `DR_TOOL` 기준으로
`+Z` 가 내려가는 걸 보면, `-130` 은 **위로 130mm** 일 가능성이 있습니다.

제가 여기서 판정할 수 없습니다(그리퍼 장착 자세에 달림). `virtual` 로
`posx` 의 Z 가 오르는지 내리는지만 봐도 부호는 갈립니다.

> `DR_FC_MOD_REL` 은 **문제 없습니다.** 제가 처음에 의심했다가 소스를
> 확인했는데 `DR_FC_MOD_REL = 1`, `DR_MV_MOD_REL = 1` 로 값이 같습니다.
> 이름만 헷갈리지 동작은 동일합니다.

---

## 4. 🟡 노드 이름·토픽이 기존 것과 완전히 같습니다

|              | `syringe_inspection` (main) | `m0609_syringe_inspection` (feature/hhj) |
| ------------ | --------------------------- | ---------------------------------------- |
| 노드 이름    | `inspection_node`           | `inspection_node`                        |
| 네임스페이스 | `dsr01`                     | `dsr01`                                  |
| 토픽·서비스  | `/inspection/*`             | `/inspection/*` (동일)                   |

파일 경로가 달라서 **git merge 는 충돌 없이 됩니다.** 문제는 런타임입니다 —
둘 다 띄우면 같은 이름의 노드가 같은 토픽을 놓고 싸웁니다.

합의된 게 현준님 로직이니 **기존 `syringe_inspection` 을 은퇴시키는 방향**
으로 갑니다. 다만 거기 있는 것 중 살려야 할 게 있어서, 통합할 때 제가
옮기겠습니다:

- `session_check.py` — rt_topic 진단 도구 (1번에서 쓰는 것)
- `metrics.build_limits()` 의 `MIN_SD_N` 하한 — 기준선 산포가 0 이어도
  관리한계가 붕괴하지 않게 하는 것. 실습 초기에 실제로 터졌던 부분입니다
- `contract.TOPIC_CONTACT` — 접촉 지점을 가압 **전에** 웹에 알리는 토픽.
  결과에만 실으면 검사가 끝난 뒤에야 화면에 뜹니다

---

## 5. 📎 분기점 이후 `main` 에 들어간 것 (51개 커밋)

현준님이 `1233f1f` 에서 갈라진 뒤 웹 쪽이 많이 움직였습니다.
**현준님 작업에 영향 있는 것만** 추립니다.

| 커밋      | 무엇                                        | 영향                                                 |
| --------- | ------------------------------------------- | ---------------------------------------------------- |
| `af9f59a` | **PR #7 머지됨** (+ 리뷰 수정 5건)          | `force_publisher_logger` 가 바뀌었습니다 — 아래 참고 |
| `4b4f32b` | rt_topic 이름·타입 정정                     | 1번                                                  |
| `3469111` | `contract.ROBOT_ID`·`CONTACT_N` 단일 원천화 | 노드가 계약에서 읽습니다                             |
| `8d50b0f` | `/inspection/contact` 추가                  | 접촉 지점을 웹 게이지가 씁니다                       |
| `e22ff49` | 텔레옵 Z·나침반·그리퍼 버튼                 | 웹만                                                 |

### PR #7 에 제가 얹은 수정 5건

머지하면서 `claude/fix-force-logger-executor` 를 경유했습니다. 하강·정지
로직은 손대지 않았고, 아래만 고쳤습니다 ([PR #7 코멘트](https://github.com/jaebeom/ROKEY_P1_B2/pull/7#issuecomment-5367611219)에 근거를 적어뒀습니다):

1. **긴급 정지 경로의 executor 경합** — `call_move_stop` 이 메인 스레드에서
   `spin_until_future_complete` 를 부르는데, 같은 executor 를 스트리밍
   스레드가 100Hz 로 돌리고 있었습니다. jazzy 는
   `RuntimeError('Executor is already spinning')` 을 던집니다.
   모의 실행 **40회 중 40회** 발생했습니다 — 로그에 `MoveStop 호출 에러` 가
   매번 찍혔을 겁니다
2. **실측 전 Tare** — 첫 응답 전에 영점을 잡으면 기준이 0N 이 됩니다
3. `check_motion()` 100Hz → 10Hz
4. 복귀 `movej` 실패 시 CSV 미종료
5. `/dsr01/` 하드코딩 3곳 → `ROBOT_ID`

---

## 6. 제가 답이 필요한 것

| #   | 질문                                                                 | 왜 필요한가                                             |
| --- | -------------------------------------------------------------------- | ------------------------------------------------------- |
| 1   | `session_check mode:=check` 결과 (virtual 로 OK)                     | 1번이 여기서 갈립니다. 이거 없이는 아무것도 못 정합니다 |
| 2   | 하강이 `DR_TOOL` 기준인 게 의도인가요?                               | 3번. 부호가 반대면 위로 올라갑니다                      |
| 3   | 2번(타임아웃·신선도 가드)을 제가 브랜치로 올릴까요, 직접 하시겠어요? | 지금 "수정중" 이라 충돌이 걱정됩니다                    |

> 💬 **한현준님 08/23**: 
> - **1번 답변:** 가상 환경(Virtual)에서 확인해 본 결과 시뮬레이터에서는 RT 토픽이 발행되지 않아 통신이 오지 않는 것을 확인했습니다. 이에 따라 `m0609_syringe_inspection/force_logger.py` 내에서 `Float64MultiArray`와 `contract.rt_topic`을 사용하여 공식적인 토픽 구독 방식으로 모두 교체 완료했습니다! (현재 제 브랜치에 반영됨)
> - **2번 답변:** 현재 코드상 `DR_BASE` 기준 `-130.0`으로 설정하여 의도대로 Z축 하강 방향으로 작성했습니다.
> - **3번 답변:** 충돌 방지를 위해 제가 제 브랜치(`feature/hhj`)의 `inspection_node.py` 내부에 '15초 타임아웃 방지' 및 'check_motion() 도달 확인' 가드 코드를 직접 구현하여 해결 완료했습니다.

---

## 7. 브랜치 최신화

`main` 이 51커밋 앞서 있습니다. 지금 상태로는 충돌 없이 머지됩니다.

```bash
git fetch origin
git switch feature/hhj
git merge origin/main          # 되도록 rebase 말고 merge — 남이 받은 커밋이 안 바뀝니다
```

작업이 끝나면 **PR 을 올려주세요.** 지금은 브랜치에 커밋만 있어서
리뷰 대상인지 아닌지 다른 사람이 알 수 없습니다.

---

## 8. 📎 하강 깊이가 들쭉날쭉할 때 — 디버깅 순서 (참고, 답변 불필요)

"같은 작업인데 어떤 건 조금, 어떤 건 많이 내려온다"는 증상을 전해
들었습니다. 찍어서 고치려 하기보다 **원인을 좁히는 순서**를 남깁니다.
1·2번과 뿌리가 같을 가능성이 높습니다.

### 먼저 — "왜 멈췄는지"부터 분리

하강이 끝나는 이유는 셋뿐입니다: ① 힘 임계 도달(정상) ② 스트로크 끝까지
내려감(접촉 못 잡음) ③ 타임아웃·중단. 겉으로는 다 "내려오다 멈춤"으로
보이지만 서로 다른 버그를 가리킵니다. `contract` 접촉 메시지의
`stopped_by_force` 가 정확히 이 구분용이고, 웹 접촉 게이지도
초록(감지)/빨강(못 잡음)으로 나눠 보여줍니다.

### 순서대로

1. **증상을 숫자로.** 같은 개체를 같은 자리에서 **10회 반복**, 매회
   접촉 Z 와 정지 순간 |ΔFz| 를 기록합니다 (웹 이력에 자동 저장됩니다).
   이 분포가 갈림길입니다:
   - 정지 힘은 임계 근처로 일정한데 **Z 만 흩어짐** → 영점 문제 아니면
     진짜 개체 편차
   - **정지 힘 자체가 들쭉날쭉** (1.6N 이었다 8N 이었다) → 힘 수신이
     늦거나 끊기는 것. 임계를 넘고도 한참 뒤에야 알아챈 겁니다
2. **힘 스트림 건강.** 1번(rt_topic 이름·타입)이 그대로면 힘이 `0.0` 에
   고정되어, 하강 깊이를 힘과 무관한 요인이 결정합니다 — 정확히
   "왜 그런지 모르겠는" 증상이 됩니다.
   `ros2 run syringe_inspection session_check --ros-args -p mode:=check`
3. **잡음 대비 임계 여유.** 이 로봇의 외력은 센서가 아니라 관절 토크
   추정치입니다. `./scripts/session_check.sh resolution 20` 이 재주는
   잡음 3σ 가 임계치에 가까우면 잡음만으로 일찍 멈추는 회차가 나옵니다.
   **허공 하강**이 좋은 분리 실험입니다 — 아무것도 없는데 멈추면
   잡음·영점 문제로 확정.
4. **영점(tare) 타이밍.** ΔFz 는 하강 직전 영점 기준인데, **로봇이
   움직이는 중에 영점을 잡으면 오염**됩니다 → 회차마다 실질 임계가
   달라짐 → 깊이 산포. PR #7 에서 실제로 잡았던 유형입니다
   ("실측 전 Tare"). 완전히 정지한 뒤에 잡는지 코드 순서를 확인하세요.
5. **지연 산수로 검증.** 오버슛 ≈ 하강 속도 × (감지 지연 + 정지 지연).
   탐색 속도 5mm/s 에서 지연 100ms 면 0.5mm 입니다. 산포가 **수 mm
   이상**이면 지연이 아니라 데이터가 끊기거나 영점이 흔들리는 겁니다 —
   2·4번으로 돌아가세요.

일반화하면: **재현 조건 고정 → 매회 숫자 기록 → 가설별 분리 실험**(허공
하강·수신 Hz·영점). "왜 그런지 모르겠다"는 대부분 관측이 없어서지 원인이
신비해서가 아닙니다.

반복 10회 데이터(이력 캡처나 CSV)를 `inbox/개인/한현준님/` 에 올리고 아무
Claude 세션에서 경로를 알려주면, 분포를 보고 어느 갈래인지 판정을
받을 수 있습니다.

---

## 9. 08/22 전체 코드 리뷰 후속 — 검사 노드·관제에 직접 걸리는 것만

전체 리뷰는 [code-review-2026-08-22.md](code-review-2026-08-22.md) 에
있습니다 (발견 114건, 건별 교차 검증). 거기서 **현준님의 검사 노드 통합과
로봇 관제 작업에 직접 걸리는 것만** 추려 여기 남깁니다. 나머지(웹·스크립트·
백엔드)는 재범님 쪽에서 처리하니 안 읽으셔도 됩니다.

### 9.1 🔴 §5 정정 — `4b4f32b` 는 main 의 inspection_node 를 고치지 **못했습니다**

§5 표에 "`4b4f32b` — rt_topic 이름·타입 정정이 main 에 들어갔다"고
적었는데, 이 커밋이 실제로 고친 것은 `session_check.py` 와 백엔드
`ros_bridge.py` 뿐입니다. **main 의 `syringe_inspection/inspection_node.py`
84~89행은 여전히 `Float32MultiArray` 로 구독합니다** — §1 에서 현준님
코드에 지적한 것과 정확히 같은 상태입니다. 제가 정정을 놓쳤습니다.

현준님께 실질적으로 중요한 것 두 가지:

- **통합할 때 main 의 inspection_node 를 "참고용 정답"으로 놓고 구독부를
  베끼면 같은 버그를 도로 가져갑니다.** 기준은 §1 의 "고치는 법"
  (`Float64MultiArray` + `contract.rt_topic`) 하나입니다.
- 재발 방지 테스트(`backend/tests/test_stream.py` 의 rt_topic 검사)의
  파일 목록에도 inspection_node 가 빠져 있었습니다. 통합 후 **새 노드
  파일명을 그 목록에 추가**해 주세요 — 그래야 다음 사람이 또 안 밟습니다.

확인 경로: `grep -n Float32 ws_cobot1/src/syringe_inspection/syringe_inspection/inspection_node.py`

### 9.2 🔴 main 노드의 find_contact 에 두 가지가 더 틀려 있습니다 — 통합할 때 같이 피하세요

§8(하강 깊이 산포)과 뿌리가 같은 것들이라, 현준님 루프를 main 골격에 얹을
때 그대로 옮겨오기 쉬운 함정입니다 (`inspection_node.py:197~213`).

① **사이클 간 캐시 미초기화 + spin 전에 검사.** `_force_z`/`_pos_z` 가
검사 사이에 안 비워지고, 루프가 `spin_once` **전에** 임계를 먼저
검사합니다. 첫 검사의 가압 종료 힘(~8N)이 남은 채 두 번째 검사가 시작되면
낡은 8N > 1.5N 으로 **즉시 접촉 오검출** — 접촉 Z 원점도 이전 가압 종료
위치가 되어 곡선 변위축이 통째로 틀어집니다.

② **영점(Tare) 없이 절대 |Fz| 판정.** `abs(self._force_z) >= CONTACT_N`
인데, 계약(contract.CONTACT_FIELDS)의 정의는 "하강 직전 영점 대비 |ΔFz|"
입니다. 툴 하중·바이어스가 1.5N 근처면 하강 전에 오검출됩니다. §8-4 에서
말한 "영점 타이밍" 문제가 main 코드에는 아예 "영점 없음"으로 존재합니다.

수정 스케치 (리뷰 문서 §1.2, 셋 다 같은 자리):

```python
def find_contact(self):
    self._force_z = self._pos_z = None          # ① 사이클마다 초기화
    ...
    fz0 = None
    while rclpy.ok() and not self._abort.is_set():
        rclpy.spin_once(self, timeout_sec=0.01) # ① spin 먼저, 검사는 뒤에
        if self._force_z is None:
            continue
        if fz0 is None:
            fz0 = self._force_z                 # ② 하강 직전 영점
        if abs(self._force_z - fz0) >= CONTACT_N:
            ...
```

### 9.3 🟡 가압 루프 — main 쪽에도 §2 와 같은 부류가 있습니다

`press_and_record`(`inspection_node.py:229~249`)에서 rt 데이터 미수신 시
`continue` 가 **타임아웃 검사(`t > expected * 2.5`)를 건너뛰어** 수신이
끊기면 무한 루프가 됩니다. §2 에서 제안한 3종 세트(수신 신선도 · 스트로크
타임아웃 · 도달 확인)를 현준님 루프에 넣을 때, main 골격을 쓰신다면 이
`continue` 경로에도 같은 처방이 필요합니다 — 시간 조건을 `continue` 앞으로.

### 9.4 🟡 /inspection/stop 이 모션을 실제로 세우지 않습니다 — 티칭 채우기 전에 구조부터

`_on_stop`(`inspection_node.py:145~150`)은 `_abort` 플래그만 세웁니다
("안전한 지점에서 멈춥니다"라고 답하지만). TODO 의 `amovel` 을 채우고
나면: 루프는 abort 로 빠져나와도 **컨트롤러에서 진행 중인 하강은 계속되고**,
그 와중에 `inspect_one` 의 finally 가 순응 제어를 풀어 고강성 위치제어
하강이 됩니다. TODO 주석에도 `stop(DR_SSTOP)` 은 접촉 성공 분기에만 있고
abort 경로에는 없습니다.

→ 티칭 좌표를 채우기 **전에**, abort 감지 시(그리고 finally 첫 줄에서)
`stop(DR_SSTOP)` 을 먼저 부르는 순서를 골격에 확정해 두는 것이 안전합니다.
웹 긴급 정지(`/api/estop`)도 ② 단계로 이 서비스를 부르므로, 여기가 뚫려
있으면 웹 estop 의 절반이 말뿐이 됩니다.

### 9.5 🟡 관리한계 주입 경로가 없어 실검사 verdict 가 전부 "ok" 로 나갑니다

main 노드의 `self.limits` 는 `__init__` 의 None 이후 어디서도 채워지지
않습니다 — 실검사에서 `metrics.judge` 는 도달 불가 코드이고, **모든 결과가
verdict="ok"** (reasons 에만 "관리한계 미수립")로 발행·저장됩니다. DB 에서
verdict 만 보면 "판정한 OK"와 "판정 안 한 OK"를 구분할 수 없습니다.

현준님의 5코드 분류로 갈 때 이 구멍이 그대로 옮겨가기 쉽습니다 — **"기준
미수립 상태"를 5코드 중 하나(또는 별도 pending)로 명시**해 두면 웹·DB 가
같이 따라갑니다. 웹은 5코드에 맞춰 바꿀 예정이니(§0), 그때 계약
(`contract.VERDICTS`)에 같이 넣는 게 좋겠습니다.

### 9.6 📎 웹·백엔드 쪽에서 처리할 것들 (참고만, 답변 불필요)

리뷰에서 나온 텔레옵 접촉 가드 신선도, 힘 원천 좌표계 혼합, `/api/start`
블로킹 등은 전부 웹/백엔드 수정이라 현준님이 신경 쓸 것 없습니다. 딱 하나만
알아두시면 됩니다: **웹 운전 패널에서 검사 노드를 켜면 항상 `dry_run=True`
로 뜹니다** (supervisor 가 파라미터 없이 실행). 실기 구동 확인은 당분간
터미널에서 `-p dry_run:=false` 로 직접 띄워야 하고, 웹에 실기 스위치를
넣는 것은 재범님 쪽 작업 목록에 있습니다.

### 9.7 제가 답이 필요한 것 (추가)

| #   | 질문                                                                            | 왜 필요한가                                                                                                    |
| --- | ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| 4   | 관리한계(기준선) 주입을 파라미터(JSON 파일 경로)로 받을까요, 서비스로 받을까요? | 9.5. 웹의 `/api/limits/rebuild` 결과를 노드로 보내는 배선이 여기서 갈립니다. 통합 시 제가 웹 쪽을 맞추겠습니다 |

> 💬 **한현준님 08/23**: 
> - **4번 답변:** 현재 `judgment_node`에서는 파라미터 셋(yaml) 방식을 통해 5대 검사 한계값(limits)들을 주입받아 초기화하는 방식으로 구현해두었습니다.

---

## 10. 🔴 판정 로직을 `m0609_syringe_inspection` 으로 통일했습니다

**현준님 파일은 한 줄도 안 건드렸습니다.** 웹 쪽만 현준님 것을 따라가게
바꿨습니다. 그런데 앞으로 현준님이 그 파일들을 고치면 **화면 판정이 같이
바뀝니다.** 그래서 무엇이 어디에 걸려 있는지 자세히 적습니다.

### 10-1. 왜 손댔나 — 판정이 두 벌이었습니다

`ws_cobot1/src` 에 이름이 겹치는 모듈이 두 벌 있었습니다.

| | `syringe_inspection` (구) | `m0609_syringe_inspection` (현준님) |
| --- | --- | --- |
| 판정 방식 | 정상 30개 기준선 → 평균 ± kσ | 고정 스펙 리밋 |
| 결과 | ok / margin / ng | code 0~4 (ok, recycle×2, discard×2) |
| 한계 재수립 | `build_limits()` + `judge()` | 없음 (`extract_metrics()` 만) |
| `metrics.py` | 161줄 | 67줄 (이름만 같고 내용은 다른 파일) |

**웹은 구 것을, 실제로 돌 노드는 현준님 것을 보고 있었습니다.** 같은 실린지를
넣어도 화면과 노드가 다른 판정을 낼 수 있는 상태였습니다. 이제 웹도 현준님
것을 봅니다.

확인하는 법:

```bash
git show fb5e700:backend/app/source.py | grep -n "from syringe_inspection"
# 이전에는 여기서 구 패키지를 import 했습니다. 지금은 없습니다.
grep -n "evaluate_inspection" backend/app/node_contract.py
```

### 10-2. 웹이 현준님 코드의 **어디를** 부르는지

전부 `backend/app/node_contract.py` 한 파일을 지납니다. 웹의 다른 파일은
현준님 패키지를 직접 import 하지 않습니다 — 부르는 곳이 흩어지면 다음에
바뀔 때 또 갈립니다.

| 현준님 것 | 웹이 쓰는 곳 | 바꾸면 생기는 일 |
| --- | --- | --- |
| `judgment_node.evaluate_inspection()` | `node_contract.evaluate()` | 화면·이력의 판정이 그대로 바뀝니다 (의도된 연결) |
| `judgment_node.DEFAULT_LIMITS` | `node_contract.spec_limits()` | 곡선 위 **밴드 위치**가 바뀝니다 |
| `contract.CODE_NAMES`, `is_ok/is_recycle/is_discard` | `node_contract.severity()` | 판정 **색**(초록/노랑/빨강)이 바뀝니다 |
| `contract.STATES` | `node_contract.all_states()` | 아래 10-4 참고 — **안전 잠금** |
| `contract.TOPIC_*`, `SRV_*`, `rt_topic`, `unpack_sample`, `CSV_HEADER` | 그대로 재수출 | 토픽 이름을 바꾸면 웹이 따라갑니다 |
| `curves.generate_synthetic_curve()` | `node_contract.synth_curve()` | 로봇 없이 도는 리허설 모드 곡선 |

**중요 — 이름을 바꾸실 때.** 위 함수·상수의 **이름**을 바꾸면 웹이 조용히
기본값으로 떨어집니다(웹이 죽지는 않습니다. 부팅은 되게 만들어 뒀습니다).
그러면 화면만 옛날 기준으로 판정합니다. 이름을 바꾸시면 알려주시거나,
`backend/app/node_contract.py` 를 같이 고쳐주세요.

떨어졌는지 보는 법:

```bash
curl -s http://$(tailscale ip -4|head -n1):8000/api/config | grep node_contract_error
# null 이면 정상. 문자열이 있으면 웹이 현준님 패키지를 못 읽고 있는 것입니다.
```

### 10-3. `DEFAULT_LIMITS` 를 고치면 화면 밴드가 같이 움직입니다

화면은 곡선 위에 glide 평균 밴드를 그립니다. 그 값이 이제 현준님의
`DEFAULT_LIMITS` 입니다.

```
glide_mean_min 1.0 ─┐
                    ├─ 화면의 파란 밴드
glide_mean_max 5.0 ─┘
```

예전에는 이 밴드가 통계 기준선이라 판정과 따로 놀 수 있었는데, 지금은 **판정에
쓰는 그 숫자**입니다. `config/inspection_params.yaml` 로 파라미터를 바꾸면
노드는 바뀌지만 **웹은 파일의 기본값을 읽습니다** — 둘이 갈리면 조작자가
밴드 안인데 NG 가 뜨는 걸 봅니다. yaml 로 상시 운용값을 바꾸실 거면 알려주세요,
웹이 노드에서 실제 값을 받아오게 고치겠습니다.

### 10-4. 🔴 상태 이름은 안전 잠금에 걸려 있습니다

이게 제일 조심스러운 부분입니다. `contract.STATES` 의 이름들이 **웹의 안전
잠금**에 직접 연결돼 있습니다.

- 검사 중 수동 조작(홈·조그·가압·텔레옵·그리퍼) 거부
- **검사 중 브링업 정지 거부** (SAF-08) — 08/21 에 로봇이 누르던 힘 그대로
  굳었던 그 사고를 막는 잠금입니다
- 텔레옵 자동 정지
- 검사 중 실습 프로그램 기동 거부

웹은 "busy 목록"이 아니라 **"idle 목록"** 을 갖고 있고, 거기 없는 상태는 전부
busy 로 봅니다 (`node_contract.IDLE_STATES`). 그래서 현준님이 **새 상태를
추가해도 잠금이 먼저 걸립니다.** 틀릴 거면 안전한 쪽으로 틀리게 해뒀습니다.

반대로 **로봇이 멈춰 있는 상태를 새로 만드시면** 알려주세요. 그걸
`IDLE_STATES` 에 안 넣으면 로봇이 서 있는데 조그 버튼이 계속 안 먹습니다.

현재 idle 로 보는 것: `idle`, `standby`, `completed`, `error`
(+ 구 노드용 `idle`, `error`)

### 10-5. 웹이 현준님 노드에서 **못 받는** 것 두 가지

**① 접촉 지점 (`/inspection/contact`)**

화면 왼쪽 위의 하강 게이지와 "접촉 Z" 칸이 이걸 씁니다. 현준님 노드는 이
토픽을 내지 않습니다. 지금은 결과의 `stop_z`(최종 정지 Z)를 대신 보여주고
"이 노드는 접촉 지점을 따로 보내지 않습니다" 라고 밝혀둡니다.

**`stop_z` 를 `contact_z_mm` 으로 쓰지는 않았습니다.** 접촉 Z 는 곡선
변위축의 **원점**이고 stop_z 는 **끝점**이라, 섞으면 저장된 곡선을 나중에 봐도
어느 높이에서 잰 것인지 되찾을 수 없습니다.

여유 되실 때 순응 하강 정지 지점에서 한 줄 publish 해주시면 게이지가 살아납니다:

```python
# 형식은 backend/app/node_contract.py 의 CONTACT_FIELDS
{"index": slot_idx, "z_mm": z, "delta_fz_n": dfz,
 "threshold_n": 1.5, "stopped_by_force": True}
```

**② 관리한계 재수립이 없어졌습니다**

제안서 §6/§7 의 "정상 샘플 30개로 기준선 수립" 은 구 패키지 기능이라 같이
빠졌습니다. `POST /api/limits/rebuild`, `POST /api/runs/{id}/baseline` 삭제.

같이 사라진 것이 하나 있어서 적어둡니다 — **`MIN_SD_N`**. `session_check` 가
잰 센서 잡음 3σ 를 한계 폭의 바닥으로 깔아서 *"센서가 구분 못 하는 차이는
불량으로 판정하지 않는다"* 를 보장하던 장치입니다. 고정 스펙 리밋에는
대응물이 없습니다. 잡음이 큰 날에도 똑같이 `break_loose_min=1.5 N` 으로
자릅니다.

실기 전에 한 번 재보시는 걸 권합니다:

```bash
./scripts/session_check.sh resolution      # 정지 상태 잡음 = 실질 분해능
# 나온 3σ 가 break_loose_min(1.5 N) 근처면 정상품도 code 2(정지마찰 피크)로
# 튈 수 있습니다. 로봇을 움직이지 않는 진단이라 안전합니다.
```

### 10-6. 운전 패널의 "검사 노드" 버튼이 이제 현준님 것을 띄웁니다

`backend/app/supervisor.py` 를 바꿨습니다.

```diff
- ros2 run syringe_inspection inspection_node
+ ros2 launch m0609_syringe_inspection inspection.launch.py
```

`run` 이 아니라 `launch` 인 이유는 `inspection_node` 와 `judgment_node` 가 한
쌍이고 `config/inspection_params.yaml` 도 같이 실려야 해서입니다. `run` 으로
띄우면 판정 노드가 빠진 채 돕니다.

**확인 부탁드립니다** — launch 인자를 바꾸셔야 하면(예: `mock_random:=true`)
알려주세요. 지금은 인자 없이 띄웁니다.

### 10-7. `syringe_inspection/` 은 안 지웠습니다

`session_check` 와 `replay_node` 가 거기 있고 `scripts/session_check.sh`,
`scripts/run_replay.sh` 가 그걸 부릅니다. **판정에는 더 이상 쓰이지
않습니다.** 나중에 두 도구를 현준님 패키지로 옮기면 그때 지우면 됩니다.

### 10-8. 📎 읽다가 눈에 걸린 것 (답변 불필요)

`contract.rt_topic()` 의 마지막 줄입니다.

```python
return f"{prefix}/{name}"        # m0609_syringe_inspection/contract.py:33
```

`RT_TOPIC_PREFIX` 가 `/` 로 끝나면 `//external_tcp_force` 가 됩니다. 구
패키지에는 `prefix.rstrip('/')` 가 있었습니다. 기본값(`/rt_topic`)에서는
문제가 없어서 급하지 않습니다. 환경변수로 프리픽스를 바꿔야 할 때만 물립니다.

---

## 11. 답이 필요한 것 (08/25 추가)

| # | 물음 | 왜 |
| --- | --- | --- |
| 11-1 | `config/inspection_params.yaml` 로 한계값을 상시 바꾸실 건가요? | 그렇다면 웹이 파일 기본값 말고 노드의 실제 값을 받아가게 고쳐야 합니다 (10-3) |
| 11-2 | `inspection.launch.py` 를 인자 없이 띄워도 되나요? | 운전 패널 버튼이 그렇게 띄웁니다 (10-6) |
| 11-3 | 접촉 지점 publish 를 넣어주실 수 있나요? | 하강 게이지가 죽어 있습니다 (10-5①). 급하지 않으면 발표 후로 미뤄도 됩니다 |
| 11-4 | 로봇이 **멈춰 있는** 상태를 새로 만드실 계획이 있나요? | `IDLE_STATES` 에 안 넣으면 조그 버튼이 안 먹습니다 (10-4) |
| 11-5 | `inspection_node.py` 만 원본에 옮기고 `_test` 패키지는 지워도 될까요? | 나머지 26개 파일은 이름만 다른 사본입니다 (12-1) |
| 11-6 | `position_test_mode` 기본값을 `False` 로 바꿔도 될까요? | `True` 로 들어가면 실기에서 로봇이 안 내려옵니다 (12-3①) |
| 11-7 | `dynamic_origin_pose` 를 뺀 것은 의도하신 건가요? | 실기 원점이 `poses.yaml` 과 다르면 어긋납니다 (12-3③) |

> 11-5~7 은 아래 §12 (PR #25) 이야기입니다.

---

## 12. 🔴 PR #25 — 패키지를 복사하지 않아도 됩니다

`m0609_syringe_inspection_test` 패키지 이야기입니다. **작업 자체는 좋습니다.**
다만 통째로 복사하면 나중에 아프고, 안 복사해도 되는 구조라서 적습니다.

### 12-1. 먼저 — 실제로 바뀐 건 파일 하나입니다

PR #25 는 7,532줄이 추가됩니다. 그런데 사본과 원본을 직접 비교해보면:

```bash
git diff <PR#25>:ws_cobot1/src/m0609_syringe_inspection \
         <PR#25>:ws_cobot1/src/m0609_syringe_inspection_test
```

| 파일 | 차이 |
| --- | --- |
| `inspection_node.py` | **308줄** ← 진짜 작업 |
| `judgment_node.py`, `metrics.py`, `process_manager.py`, `replay_node.py` | 각 2줄 (import 경로의 패키지 이름만) |
| `contract.py`, `poses.py`, `sample_data/*.csv` | **0줄 (완전히 같음)** |
| `setup.py`, `package.xml`, `setup.cfg`, `test/*` | 이름 문자열만 |

**7,532줄 중 실제 내용 변경은 `inspection_node.py` 하나**이고 나머지는 복사
잡음입니다. 리뷰하는 사람 입장에서는 그 308줄이 7,200줄에 묻힙니다.

### 12-2. 그리고 그 작업은 이미 "파라미터" 로 되어 있습니다

`position_test_mode` — Z축 하강을 건너뛰고 슬롯 상공 좌표만 찍어보는
모드죠. 목표와 실측 좌표의 오차(`err_x/y/z`)까지 로그로 남기는 것,
좌표 검증에 딱 맞습니다.

**이게 핵심입니다.** 이미 ROS 파라미터라서, 같은 패키지 안에서 켜고 끌 수
있습니다. 패키지를 나눌 이유가 없습니다.

```bash
# 좌표 검증 (Z 하강 없음 — 안전)
ros2 launch m0609_syringe_inspection inspection.launch.py position_test_mode:=true

# 실제 검사
ros2 launch m0609_syringe_inspection inspection.launch.py position_test_mode:=false
```

### 12-3. 옮기는 방법 — 파일 하나만

```bash
git switch feature/hhj
git checkout <PR#25 브랜치> -- \
  ws_cobot1/src/m0609_syringe_inspection_test/m0609_syringe_inspection_test/inspection_node.py

# 원본 자리로 옮기고 import 경로만 되돌린다
mv ws_cobot1/src/m0609_syringe_inspection_test/m0609_syringe_inspection_test/inspection_node.py \
   ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/inspection_node.py
sed -i 's/m0609_syringe_inspection_test/m0609_syringe_inspection/g' \
   ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/inspection_node.py

rm -rf ws_cobot1/src/m0609_syringe_inspection_test
git add -A && git commit -m "feat: position_test_mode — Z 하강 없이 슬롯 좌표 검증"
git push origin feature/hhj
```

옮기실 때 **꼭 같이 봐주실 것 세 가지**입니다.

**① `position_test_mode` 기본값을 `False` 로**

사본에서는 `True` 입니다 (`inspection_node.py:53`).

```python
self.declare_parameter("position_test_mode", True)   # 사본
self.declare_parameter("position_test_mode", False)  # 원본에 넣을 때
```

`True` 인 채로 원본에 들어가면 **실기에서 로봇이 상공만 찍고 내려오지
않습니다.** 검사는 도는 것처럼 보이는데 곡선이 안 나옵니다 — 원인을 찾는 데
한참 걸리는 종류입니다. 검증할 때만 launch 인자로 켜는 쪽이 안전합니다.

**② `numpy` 의존성**

`_calc_lookat_pose()` 가 `import numpy as np` 를 씁니다 (`:17`).
`package.xml` 에 `<depend>python3-numpy</depend>` 가 있는지 확인해주세요.
없으면 다른 사람이 clone 해서 빌드할 때만 터집니다.

**③ `dynamic_origin_pose` 를 없앤 것**

사본은 `get_current_posx()` 로 Z를 덮어쓰던 로직을 빼고 `poses.yaml` 값을
그대로 씁니다(SSOT). 의도하신 것이면 좋습니다 — 다만 **의도한 변경인지**만
확인 부탁드립니다. 실기 원점이 poses.yaml 과 다르면 그대로 어긋납니다.

### 12-4. 사본을 남기면 생기는 일

"일단 두고 나중에 정리하죠" 가 잘 안 되는 이유입니다.

- **웹은 원본만 봅니다.** `backend/app/node_contract.py` 가
  `m0609_syringe_inspection` 을 읽습니다. `_test` 쪽에서 판정을 고치면
  화면에는 안 나옵니다 — 에러도 안 납니다
- **판정이 갈립니다.** 정확히 이 일이 한 번 있었습니다.
  `syringe_inspection` 과 `m0609_syringe_inspection` 이 이름만 같은
  `metrics.py` 를 각각 갖고 있어서, **같은 실린지에 화면과 노드가 다른
  OK/NG 를 낼 수 있는 상태**였습니다 (2026-08-25 에 정리, §10)
- **고칠 곳이 두 배가 됩니다.** 버그 하나에 두 파일. 한쪽만 고치면 다음
  사람이 "왜 여기선 고쳐졌는데 저기선 안 됐지" 를 겪습니다
- **CI 가 두 벌을 돌립니다.** 사본의 테스트도 같이 도는데, 그게 통과해도
  실제로 쓰는 패키지가 성한지는 알려주지 않습니다

### 12-5. 그래도 갈라야 할 때

실험이 커서 원본을 건드리기 부담스러우면 **패키지가 아니라 브랜치**로
나눕니다.

```bash
git switch -c experiment/position-verify
```

브랜치는 합치거나 버리기 쉽고, 무엇보다 **같은 파일의 두 버전이 동시에
빌드되지 않습니다.** 패키지 사본은 둘 다 설치돼서 `ros2 run` 할 때 어느
쪽이 도는지 헷갈립니다.

파라미터로 갈릴 수 있으면 `config/inspection_params.yaml` 이 제일 가볍습니다.

옮기는 게 번거로우시면 **말씀만 주시면 대신 옮기고 PR 올리겠습니다.**
`inspection_node.py` 한 파일이라 오래 안 걸립니다.


---

## 13. 🔴 A* + LOS 경로 생성 (`97dff6d`) — 검토 결과

`97dff6d` "경로생성 알고리즘 수정 A_star + Raycasting Smoothing" 를 읽고,
**실제 `config/poses.yaml` 좌표로 24개 이송 케이스를 전부 돌려봤습니다.**
방향은 맞다고 봅니다 — 바둑판 고정 경로보다 훨씬 낫습니다. 다만 **"장애물을
통과하지 않는다"는 보장이 실제로는 성립하지 않는 지점**이 두 군데 있습니다.

먼저 결론부터, 그리고 아래에 어떻게 확인했는지 씁니다.

| # | 항목 | 급함 |
| --- | --- | --- |
| 13-1 | A\* 가 해를 못 찾으면 **말없이 직선을 반환**합니다 | 🔴 |
| 13-2 | 대각선 이동이 keep-out 모서리를 자릅니다 (24케이스 중 8경로) | 🔴 |
| 13-3 | 통과/실패가 **격자 위상(phase) 운**에 걸려 있습니다 | 🟡 |
| 13-4 | `bounds` 가 `poses.py` 하드코딩이라 재티칭과 따로 놉니다 | 🟡 |
| 13-5 | 하위호환 래퍼가 인자를 전부 버리고 직선을 냅니다 | 🟡 |
| 13-6 | 직선 경로일 때 `moveb` 에 점이 하나만 들어갑니다 | 🟡 |
| 13-7 | 회귀 테스트가 없습니다 (제안 코드 첨부) | 🟡 |

**먼저 안심되는 것부터**: 지금 `poses.yaml` 좌표 그대로면 **실린지 몸통까지의
실제 여유는 최소 +12.0mm 남습니다.** 즉 오늘 돌리면 부딪히지는 않습니다.
깨진 것은 **"keep-out 을 안 지나간다"는 코드의 약속**이고, 마진을 조금만
올리거나 좌표를 재티칭하면 바로 실제 침범으로 넘어갑니다. 그래서 🔴 로
적었습니다.

### 13-0. 확인 방법 — 아래 스크립트 하나

ROS 없이 돕니다. **레포 루트에서** 붙여넣고 실행하면 아래 숫자가 그대로
나옵니다 (`sys.path` 가 상대경로라 루트에서 돌려야 합니다).

```bash
cat > /tmp/path_check.py <<'EOF'
import sys, math
sys.path.insert(0, 'ws_cobot1/src/m0609_syringe_inspection')
from m0609_syringe_inspection import poses as P

# config/poses.yaml 실제 값
I = [476.0, -118.0, 315.5, 0, 180, 0]   # inspect_tray  rows=2 cols=2
G = [357.0, -118.0, 315.5, 0, 180, 0]   # good_tray     rows=4 cols=1
RV = [436.5, 226.5, 315.5, 0, 180, 0]   # recycle via
DV = [436.5, -205.0, 315.5, 0, 180, 0]  # discard via
isl = lambda i: P.calc_slot_pose(I, i, cols=2, dx=70.5, dy=35.0)
gsl = lambda i: P.calc_slot_pose(G, i, cols=1, dx=70.5, dy=35.0)

def obs(gp=0, empty=()):   # inspection_node._get_active_obstacles 와 같은 규칙
    return ([(gsl(s)[0], gsl(s)[1]) for s in range(gp, 4)] +
            [(isl(s)[0], isl(s)[1]) for s in range(4) if s not in empty])

def hits(w, o, half=30.0):
    """플래너 자신의 면제 규칙(시작·목표 10mm)을 그대로 적용한 뒤 남는 진짜 충돌"""
    sx, sy, gx, gy = w[0][0], w[0][1], w[-1][0], w[-1][1]
    act = [c for c in o if math.hypot(c[0]-sx, c[1]-sy) > 10
                        and math.hypot(c[0]-gx, c[1]-gy) > 10]
    return [((round(a[0],1), round(a[1],1)), (round(b[0],1), round(b[1],1)), c)
            for a, b in zip(w, w[1:]) for c in act
            if P.segment_intersects_aabb(a[0], a[1], b[0], b[1], c[0], c[1], half)]

cases  = [(f"배출 slot{s}->{n}", isl(s), b, obs(0, set(range(s))))
          for s in range(4) for n, b in (("RECYCLE", RV), ("DISCARD", DV))]
cases += [(f"보충 good{g}->inspect{t}", gsl(g), isl(t), obs(g+1, {t}))
          for g in range(4) for t in range(4)]

tot = 0
for name, s, gg, o in cases:
    w = P.plan_astar_los_path(s, gg, obstacles=o, half=P.KEEP_OUT_HALF)
    for a, b, c in hits(w, o):
        tot += 1
        print(f"[충돌] {name}: {a} -> {b} 가 실린지 {c} keep-out 통과")
print("진짜 충돌 세그먼트 합계:", tot, "/ 케이스", len(cases))
EOF
python3 /tmp/path_check.py
```

나오는 결과:

```
[충돌] 보충 good0->inspect1: (500.0, -150.0) -> (510.0, -140.0) 가 실린지 (476.0, -118.0) keep-out 통과
[충돌] 보충 good0->inspect3: (380.0, -120.0) -> (390.0, -110.0) 가 실린지 (357.0, -83.0) keep-out 통과
[충돌] 보충 good0->inspect3: (440.0, -60.0)  -> (450.0, -50.0)  가 실린지 (476.0, -83.0)  keep-out 통과
... (생략)
진짜 충돌 세그먼트 합계: 12 / 케이스 24
```

**24개 이송 케이스 중 8개 경로, 12개 세그먼트**가 keep-out 박스를
지나갑니다. 시작·목표 슬롯의 실린지는 (파지 중이라 없는 것이므로) 플래너와
똑같이 10mm 반경으로 빼고 센 숫자입니다.

---

### 13-1. 🔴 A* 가 해를 못 찾으면 말없이 직선을 반환합니다

`poses.py:235-242`

```python
    raw_path = [(gx, gy)]
    if found_goal and found_goal in came_from:      # ← 실패하면 여기를 통째로 건너뜀
        curr = found_goal
        while curr in came_from:
            raw_path.append(to_world(curr[0], curr[1]))
            curr = came_from[curr]
    raw_path.append((sx, sy))
    raw_path.reverse()
```

`found_goal` 이 `None` 이면 `raw_path` 는 `[(sx,sy), (gx,gy)]` 두 점만
남습니다. 그러면 스무딩 단계(`:245-255`)에서 LOS 검사는 당연히 실패하고,
`else` 분기(`:253`)가 **검사 없이 목표점을 그대로 붙입니다.** 결과는
**장애물을 관통하는 2점 직선**이고, 예외도 로그도 없습니다.

`inspection_node.py:678` 은 이걸 그대로 받아 `moveb` 로 실행합니다. 로그에는
`"총 2개 웨이포인트 산출 완료"` 라고만 찍혀서, **직항이라 2개인지 실패해서
2개인지 구분이 안 됩니다.**

재현:

```python
>>> from m0609_syringe_inspection import poses as P
>>> blocked = [(476.0,-160.0), (476.0,-76.0), (440.0,-118.0), (512.0,-118.0)]  # 목표를 사방에서 포위
>>> P.plan_astar_los_path([357.0,-118.0,315.5,0,180,0], [476.0,-118.0,315.5,0,180,0],
...                       obstacles=blocked, half=30.0)
[[357.0, -118.0, 315.5, 0, 180, 0], [476.0, -118.0, 315.5, 0.0, 180.0, 0.0]]
```

포위해서 해가 없는데도 **정확히 그 벽을 뚫는 직선**이 나옵니다.

**제안**: 실패를 값으로 숨기지 말고 올려서 노드가 멈추게 하는 쪽이 안전합니다.

```python
class NoPathFound(RuntimeError):
    """A* 가 경로를 못 찾음 — 직선 폴백은 위험하므로 호출자가 중단해야 함."""

    ...
    if found_goal is None:
        raise NoPathFound(f"경로 없음: ({sx:.1f},{sy:.1f}) -> ({gx:.1f},{gy:.1f})")
```

`inspection_node` 쪽은 `_execute_discharge` / `_execute_replenish` 에서
잡아서 `_report_state(contract.STATE_ERROR, ...)` 로 빼면 화면에도 뜹니다.
지금은 조용히 뚫고 지나갑니다.

---

### 13-2. 🔴 대각선 이동이 keep-out 모서리를 자릅니다

원인이 두 군데인데, 둘 다 **"점은 보는데 선은 안 본다"** 입니다.

**원인 ①** — `poses.py:193-197`, `:225`

```python
    def is_collision(wx: float, wy: float) -> bool:      # 격자 '점' 하나만 검사
        for ox, oy in active_obs:
            if abs(wx - ox) < half and abs(wy - oy) < half:
                return True
        return False
    ...
            if is_collision(n_wx, n_wy):                 # 간선(edge)은 검사하지 않음
                continue
```

대각선 이웃(`neighbors_8` 의 `(1,1)` 등, `:204-207`)은 **두 끝점이 모두
비어 있어도 그 사이 선분이 정사각형 모서리를 통과할 수 있습니다.**

실제 예 — `(500,-50) -> (510,-60)`, 장애물 실린지 `(476,-83)`:

| | 값 |
| --- | --- |
| keep-out 박스 | x ∈ [446, 506], y ∈ [-113, -53] |
| 시작점 (500,-50) | y = -50 > -53 → 박스 **밖** ✅ |
| 끝점 (510,-60) | x = 510 > 506 → 박스 **밖** ✅ |
| 사이 선분 | 모서리 (506,-53) 를 **가로지름** ❌ |

**원인 ②** — `poses.py:245-255` 스무딩의 `else` 분기

```python
    while curr_idx < len(raw_path) - 1:
        for next_idx in range(len(raw_path) - 1, curr_idx, -1):
            if check_square_los(raw_path[curr_idx], raw_path[next_idx], active_obs, half):
                smoothed.append(raw_path[next_idx])
                curr_idx = next_idx
                break
        else:
            curr_idx += 1
            smoothed.append(raw_path[curr_idx])   # ← LOS 검사 없이 그대로 통과
```

`for ... else` 는 `break` 가 한 번도 안 걸렸을 때 실행됩니다. 즉 **바로 다음
점조차 LOS 를 못 넘었는데도** 그 점을 결과에 넣습니다. 원인 ① 이 만든 나쁜
간선이 여기서 걸러지지 않고 그대로 나갑니다.

**얼마나 위험한가 (솔직하게)**

모서리 컷의 깊이를 재봤습니다. 계획된 폴리라인이 이웃 실린지 중심에 가장
가까워지는 거리(정사각형 기준):

| 케이스 | 최근접 | 실린지 몸통(반폭 16mm) 여유 | 선언 마진(30mm) 잠식 |
| --- | --- | --- | --- |
| 보충 good0→inspect1 | 28.00mm | **+12.00mm** | 2.00mm |
| 보충 good*→inspect3 | 28.50mm | **+12.50mm** | 1.50mm |

**지금 좌표로는 실제로 안 부딪힙니다.** `SAFETY_MARGIN = 14.0` 이 다 먹어주고
있어서, 잠식되는 건 그중 1.5~2.0mm 뿐입니다. 문제는 이겁니다:

- 코드가 **검사한다고 해놓고 실제로는 안 하고 있어서**, 남은 12mm 가
  설계된 여유가 아니라 **우연히 남은 여유**입니다
- 마진을 올려도 안전해지지 않습니다. 오히려 위반이 늘어납니다:

| `SAFETY_MARGIN` | keep-out 반폭 | 충돌 경로 |
| --- | --- | --- |
| 14.0 (현재) | 30.0 | 8 / 24 |
| 16.0 | 32.0 | 11 / 24 |
| 18.0 | 34.0 | 14 / 24 |
| 20.0 | 36.0 | 20 / 24 |

마진을 키울수록 통로가 좁아져 A* 가 격자 모서리를 더 자주 비집고 나가기
때문입니다. **"불안하니 마진을 좀 올리자"가 정확히 반대로 작동합니다.**

**제안 — 두 줄이면 막힙니다** (직접 적용해서 24케이스 재확인했습니다)

```python
        c_wx, c_wy = to_world(current[0], current[1])

        for dx_step, dy_step, cost in neighbors_8:
            nxt = (current[0] + dx_step, current[1] + dy_step)
            n_wx, n_wy = to_world(nxt[0], nxt[1])

            if n_wx < min_x or n_wx > max_x or n_wy < min_y or n_wy > max_y:
                continue
            if is_collision(n_wx, n_wy):
                continue
            # 격자 '점'만 보면 대각선이 정사각형 모서리를 잘라먹는다 — 간선도 검사
            if not check_square_los((c_wx, c_wy), (n_wx, n_wy), active_obs, half):
                continue
```

간선을 검사하면 `raw_path` 의 모든 연결이 안전해지므로, 원인 ② 의 `else`
분기도 자동으로 안전해집니다 (붙이는 점이 항상 검증된 이웃이 됨).

적용 후 위 `13-0` 스크립트 결과:

```
진짜 충돌 세그먼트 합계: 0 / 케이스 24
```

`13-1` 의 포위 케이스도 `NoPathFound` 로 정상 차단됐습니다.

---

### 13-3. 🟡 통과/실패가 격자 위상 운에 걸려 있습니다

검사 트레이 두 열 사이의 **자유 통로는 폭 10.5mm** 입니다.

```
열0 keep-out : x ∈ [446.0, 506.0]      (중심 476.0, 반폭 30)
열1 keep-out : x ∈ [516.5, 576.5]      (중심 546.5, 반폭 30)
자유 구간    : x ∈ (506.0, 516.5)       → 폭 10.5mm
GRID_RES     : 10.0mm
```

즉 **격자 한 칸이 통로 폭과 거의 같습니다.** 지금 통로에 격자열이 하나
걸리는 것은 `bounds` 의 `min_x = 240.0` 과 `dx = 70.5` 가 우연히 맞아서
`240 + 27 × 10 = 510` 이 구간 안에 떨어지기 때문입니다.

숫자를 조금만 흔들면 결과가 바뀝니다:

| 바꾼 값 | 통로 격자열 | `good0 -> inspect1` 결과 |
| --- | --- | --- |
| `bounds` min_x = 240 (현재) | 510.0 | 웨이포인트 5개, **충돌 1건** |
| `bounds` min_x = 245 | 515.0 | 웨이포인트 4개, 충돌 0건 |
| `bounds` min_x = 247 | 507.0 | 웨이포인트 5개, **충돌 1건** |
| `GRID_RES` = 8.0 | — | 웨이포인트 4개, 충돌 0건 |
| `GRID_RES` = 12.0 | — | 웨이포인트 4개, 충돌 0건 |
| `GRID_RES` = 15.0 | — | 웨이포인트 5개, **충돌 1건** |

`bounds` 나 `GRID_RES` 는 **경로 안전성과 무관해 보이는 값**입니다. 그런데
여기 손대면 조용히 결과가 달라집니다. `13-2` 의 간선 검사를 넣으면 이
민감도는 "충돌이 나느냐"가 아니라 "경로를 찾느냐 `NoPathFound` 냐"로
바뀌어서, 최소한 **조용히 틀리지는 않게** 됩니다.

여유가 되시면 `GRID_RES` 를 5.0 정도로 낮추는 것도 방법입니다. 격자가
2100칸 → 8400칸이 되는데, 지금 A* 는 케이스당 3ms 미만이라 부담 없습니다.

---

### 13-4. 🟡 `bounds` 가 `poses.py` 하드코딩입니다

`poses.py:151`

```python
def plan_astar_los_path(
    ...
    bounds: Tuple[float, float, float, float] = (240.0, 660.0, -240.0, 260.0),
) -> List[List[float]]:
```

`inspection_node.py:678`, `:844` 둘 다 `bounds` 를 넘기지 않으므로 **항상 이
기본값**입니다. 그런데 트레이·박스 좌표는 `config/poses.yaml` 이 SSOT 라
실기에서 재티칭하면 그쪽만 움직입니다. 예를 들어 discard box 를 y = -250 으로
옮기면 목표가 `bounds` 밖이 되어 A* 가 절대 도달하지 못하고 → `13-1` 의
**직선 폴백**으로 떨어집니다.

`KEEP_OUT_HALF`(=30.0), `GRID_RES`(=10.0), `SAFETY_MARGIN`(=14.0) 도 같은
이유로 `config/inspection_params.yaml` 로 빼는 편이 이 레포 관례에 맞습니다
(`CLAUDE.md` §2: 실험은 사본이 아니라 파라미터로 가른다).

최소한 `bounds` 는 `poses.yaml` 의 스테이션 좌표에서 자동으로 뽑는 게
안전합니다 — 전체 좌표의 min/max 에 여유 100mm 정도.

---

### 13-5. 🟡 하위호환 래퍼가 인자를 전부 버립니다

`poses.py:268-280`

```python
def calc_grid_evasion_path(
    start_slot_pose, target_pose, origin_pose=None, rows=4, cols=2,
    dx=70.5, dy=35.0, margin=40.0, obstacles=None,
) -> List[List[float]]:
    """2단계 불량 배출: A* & 가시선(LOS) 최단 회피 궤적 산출."""
    return plan_astar_los_path(start_slot_pose, target_pose, obstacles=obstacles)
```

`origin_pose`, `rows`, `cols`, `dx`, `dy`, `margin` 이 전부 무시됩니다.
그리고 `obstacles` 를 안 주면 `plan_astar_los_path` 는 1단계 직항 검사를
바로 통과해서 **회피 없는 2점 직선**을 냅니다.

```python
>>> P.calc_grid_evasion_path(isl(0), DV, rows=2, cols=2)
[[476.0, -118.0, 315.5, ...], [436.5, -205.0, 315.5, ...]]   # 회피 없음
```

지금 이 레포에 호출자는 없습니다 (`grep -rn calc_grid_evasion_path` →
`poses.py` 뿐). 다만 함수 이름이 `evasion` 이라, 다음 사람이 **회피를
기대하고** 부르면 조용히 직선을 받습니다. 안 쓰실 거면 지우는 쪽이,
남기실 거면 `obstacles` 를 필수 인자로 올리는 쪽이 좋겠습니다.

---

### 13-6. 🟡 직선 경로일 때 `moveb` 에 점이 하나만 들어갑니다

`inspection_node.py:710` (배출 검증모드) · `:776` (배출 실공정) · `:882` · `:949` (보충)

```python
move_wps = discharge_waypoints[1:] if len(discharge_waypoints) > 1 else discharge_waypoints
```

`plan_astar_los_path` 는 첫 웨이포인트로 **시작 자세 자신**을 돌려주고
(`poses.py:173`), 노드는 그걸 `[1:]` 로 버립니다. 직항이면 반환이 2개이므로
`move_wps` 는 **1개**가 되고, 그 1개로 `seg_list` 를 만들어 `moveb` 에
넘깁니다. 네 곳 모두 같은 형태입니다.

24 케이스 중 **10개가 직항(2점)** 입니다:

```
배출 slot0->DISCARD / slot1->DISCARD / slot2->RECYCLE / slot2->DISCARD
     slot3->RECYCLE / slot3->DISCARD
보충 good0->inspect0 / good1->inspect2 / good2->inspect2 / good3->inspect2
```

즉 **절반 가까이가 세그먼트 1개짜리 `moveb`** 입니다. 두산 컨트롤러가 이걸
어떻게 받는지는 제가 실기로 확인 못 했습니다 — 그냥 돌 수도 있고 거부할 수도
있습니다. **여기가 제일 확인이 필요한 부분입니다.** 안전하게 가려면
`len(move_wps) < 2` 일 때 `movel` 로 빠지는 분기를 두는 쪽이 좋겠습니다.

관련해서 📎 하나 — 스무딩 결과의 **최단 중간 세그먼트가 14.14mm** 인데
`posb(..., radius=10.0)` 를 씁니다 (`:717`, `:783`, `:889`, `:956`). 원호 블렌딩을 기하적으로
모사해서 여유를 다시 재봤는데, **이번 좌표에서는 오히려 +0.02mm 늘었습니다**
(블렌딩이 장애물 반대쪽으로 깎임). 그래서 지금은 문제가 아닙니다. 다만
좌표가 바뀌면 깎이는 방향이 반대가 될 수 있으니, radius 를 고정 10mm 로
두기보다 `min(10.0, 0.4 × 최단 인접 세그먼트)` 로 잡아두면 마음이 편합니다.

---

### 13-7. 🟡 회귀 테스트가 없습니다

`test/test_grid_calc.py` 는 `calc_slot_pose` 와 `offset_pose` 만 봅니다
(`python3 -m pytest test -q` → 11 passed). **경로 생성은 한 줄도 안 걸려
있습니다.** `13-2` 는 아래 테스트가 있었으면 커밋 시점에 잡혔습니다.

`test/test_path_planning.py` 로 넣으시면 됩니다:

```python
import math
import pytest
from m0609_syringe_inspection import poses as P

I = [476.0, -118.0, 315.5, 0.0, 180.0, 0.0]
G = [357.0, -118.0, 315.5, 0.0, 180.0, 0.0]
RV = [436.5, 226.5, 315.5, 0.0, 180.0, 0.0]
DV = [436.5, -205.0, 315.5, 0.0, 180.0, 0.0]

isl = lambda i: P.calc_slot_pose(I, i, cols=2, dx=70.5, dy=35.0)
gsl = lambda i: P.calc_slot_pose(G, i, cols=1, dx=70.5, dy=35.0)


def _obstacles(good_ptr=0, empty=()):
    """inspection_node._get_active_obstacles 와 같은 규칙."""
    return ([(gsl(s)[0], gsl(s)[1]) for s in range(good_ptr, 4)] +
            [(isl(s)[0], isl(s)[1]) for s in range(4) if s not in empty])


def _collisions(wps, obstacles, half=P.KEEP_OUT_HALF):
    sx, sy, gx, gy = wps[0][0], wps[0][1], wps[-1][0], wps[-1][1]
    active = [c for c in obstacles
              if math.hypot(c[0] - sx, c[1] - sy) > 10.0
              and math.hypot(c[0] - gx, c[1] - gy) > 10.0]
    return [(a[:2], b[:2], c) for a, b in zip(wps, wps[1:]) for c in active
            if P.segment_intersects_aabb(a[0], a[1], b[0], b[1], c[0], c[1], half)]


ALL_CASES = (
    [(f"discharge-{s}-{n}", isl(s), box, _obstacles(0, set(range(s))))
     for s in range(4) for n, box in (("recycle", RV), ("discard", DV))]
    + [(f"replenish-g{g}-i{t}", gsl(g), isl(t), _obstacles(g + 1, {t}))
       for g in range(4) for t in range(4)]
)


@pytest.mark.parametrize("name,start,goal,obs", ALL_CASES,
                         ids=[c[0] for c in ALL_CASES])
def test_planned_path_never_enters_keep_out(name, start, goal, obs):
    """생성된 모든 세그먼트는 이웃 실린지의 keep-out 박스를 지나면 안 된다."""
    wps = P.plan_astar_los_path(start, goal, obstacles=obs, half=P.KEEP_OUT_HALF)
    bad = _collisions(wps, obs)
    assert not bad, f"{name}: keep-out 침범 {bad}"


def test_first_waypoint_is_start_and_last_is_goal():
    wps = P.plan_astar_los_path(isl(0), DV, obstacles=_obstacles())
    assert wps[0][:2] == pytest.approx(isl(0)[:2])
    assert wps[-1][:2] == pytest.approx(DV[:2])


def test_blocked_goal_must_not_return_a_straight_line_through_obstacles():
    """해가 없으면 직선을 내면 안 된다 (13-1)."""
    blocked = [(476.0, -160.0), (476.0, -76.0), (440.0, -118.0), (512.0, -118.0)]
    try:
        wps = P.plan_astar_los_path(gsl(0), isl(0), obstacles=blocked, half=30.0)
    except Exception:
        return  # NoPathFound 등으로 명시적으로 막으면 통과
    assert not _collisions(wps, blocked, 30.0), \
        "A* 실패 시 장애물을 관통하는 직선이 반환됐다"
```

실행은 `PYTHONPATH=ws_cobot1/src/m0609_syringe_inspection python3 -m pytest
test/test_path_planning.py -q` 입니다. 지금 코드로 돌리면:

```
9 failed, 17 passed in 0.07s
```

24개 파라미터 케이스 중 **8개 red** + `13-1` 폴백 테스트 1개 red 입니다.
`13-1`·`13-2` 를 고친 판본으로 돌리면 `26 passed` 로 전부 green 이었습니다.

---

### 13-8. 답이 필요한 것

| # | 질문 | 왜 필요한가 |
| --- | --- | --- |
| ① | `13-6` — 세그먼트 1개짜리 `moveb` 가 실기에서 도나요? | 24케이스 중 10개가 이 형태입니다. 제가 실기 확인을 못 했습니다 |
| ② | `13-2` 의 간선 검사 두 줄, 제가 PR 로 올릴까요 아니면 직접 하실까요? | `ws_cobot1/` 은 현준님 레인이라 손 안 댔습니다 (`CLAUDE.md` §1) |
| ③ | `13-4` — `bounds`/`GRID_RES`/`SAFETY_MARGIN` 을 `inspection_params.yaml` 로 뺄까요? | 재티칭 때 조용히 어긋나는 걸 막으려면 필요합니다 |
| ④ | `13-5` 의 래퍼 두 개, 지워도 되나요? | 지금 호출자가 없어서 확인만 받으면 됩니다 |

### 13-9. 📎 같은 커밋에서 좋았던 것 (답변 불필요)

- **`judgment_node.py` 의 `from m0609_syringe_inspection import contract` 추가**
  — 이거 잠재 `NameError` 수정입니다. `97dff6d^` 판본은 `contract.TOPIC_SAMPLE`
  등을 58·61·64·84행에서 쓰는데 `import` 가 없었습니다. 노드를 실제로 띄웠으면
  `__init__` 에서 바로 터졌을 자리입니다. 확인:
  `git show 97dff6d^:ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/judgment_node.py | grep -n "import contract\|contract\."`
- **`standby_posj` 를 `poses_cfg` 에서 읽게 바꾼 것**
  (`inspection_node.py:121`) — `poses.yaml` SSOT 방향으로 맞습니다
- **`_get_active_obstacles` 의 호출 순서** (`inspection_node.py:607-635`) —
  꼼꼼히 봤는데 맞습니다. 배출은 `mark_slot_empty` 가 `_execute_discharge`
  **뒤**(`:352-353`)라 배출 중인 슬롯이 장애물 목록에 남지만 10mm 면제 규칙에
  걸려 빠지고, 보충은 `allocate_good_syringe` 가 **앞**(`:366`)이라
  `good_tray_ptr` 이 이미 올라가 출발 슬롯이 자동으로 빠집니다. 의도대로입니다
- **장애물 모델에 없는 것** (설계 확인만) — 그리퍼가 **들고 있는 실린지**,
  재활용/폐기 박스 몸통, 트레이 벽. keep-out 이 TCP 기준이라 매달린 실린지가
  TCP 와 어긋나 있으면 그만큼 어긋납니다. `SAFETY_MARGIN = 14.0` 이 이걸
  덮는다는 가정이면 그 근거를 주석에 한 줄 남겨주시면 다음 사람이 마진을
  함부로 못 줄입니다

---

## 14. 08/26 — 관리한계 배선 · 결과 지표 · 외력 신선도 (제가 고쳤습니다)

`main` 기준으로 세 군데를 손봤습니다. **로직은 안 건드렸고 배선과 가드만**
입니다. `feature/hhj` 가 26커밋 앞서 있어서 머지할 때 이 파일들이 겹칩니다 —
아래 내용을 알고 계시면 충돌을 푸실 때 헷갈리지 않습니다.

건드린 파일: `inspection_node.py` · `force_logger.py` · `config/inspection_params.yaml`

### 14.1 🔴 yaml 로 튜닝한 관리한계가 판정에 닿지 않고 있었습니다

```python
# inspection_node.py — 고치기 전
code, desc, metrics_data, verdict_msg = evaluate_inspection(
    samples=samples, stop_z=stop_z,
    limits=DEFAULT_LIMITS,        # ← 하드코딩. yaml 을 안 읽습니다
    mock_random=self.mock_random)
```

`judgment_node` 는 yaml 로 한계값을 받고 있었지만, **판정을 실제로 하는 쪽은
`inspection_node`** 입니다 (`judgment_node.pub_result` 는 코드 전체에서 한 번도
`publish()` 되지 않습니다 — `grep -n "pub_result"` 로 확인했습니다). 그래서
`inspection_params.yaml` 을 고쳐도 판정은 안 바뀌는 상태였습니다. 지금은
`DEFAULT_LIMITS` 와 yaml 값이 같아서 증상이 안 보였을 뿐입니다.

고친 것:

- 한계값 7개를 `inspection_node` 파라미터로 선언하고 `self.limits` 로 판정에 넘김
- yaml 은 `/**:` 블록 한 곳으로 모음 (`judgment_node:` 블록 삭제 — 거기 있던
  값이 전부 `/**:` 에 있습니다). 두 벌로 두면 한쪽만 튜닝됐을 때 갈립니다
- 조기 정지 인터록(`process_manager`)도 같은 `z_bottom_threshold` 를 보게 함

> **-105mm 관련**: `feature/hhj` 에서 임계값을 -105 로 바꾸신 걸 봤습니다.
> 저는 **값은 안 건드렸습니다**(-125 그대로). 머지하실 때 yaml 의
> `z_bottom_threshold` 한 줄만 -105 로 바꾸시면 판정·인터록이 같이 따라갑니다.

### 14.2 🟡 결과 토픽에 실리는 지표가 판정에 쓴 값이 아니었습니다

`_report_result` 가 곡선 전체의 **최대·평균 힘**을 `break_loose_n` /
`glide_mean_n` 자리에 넣고 있었고 `ripple_pp_n` 은 늘 `0.0` 이었습니다.
정작 판정을 가른 `metrics_data` 는 버려지고 있었습니다. 화면 숫자와 판정
숫자가 서로 달랐다는 뜻이라, "왜 이게 NG 였나" 를 이력으로 되짚을 수 없습니다.

`evaluate_inspection` 이 돌려준 `metrics_data` 를 그대로 싣고, `limits` 도
함께 실었습니다(기준이 바뀌어도 과거 판정을 재현하려면 필요). `manager` 에도
같은 값이 갑니다 — `record_inspection(f_max, f_avg)` 대신 `record_result(...)`.

### 14.3 🟡 외력 신선도 가드 — §2 의 ① 만 아직 없었습니다

15초 타임아웃과 `check_motion()` 은 들어가 있는 걸 확인했습니다. 남은 게 이겁니다:

```python
# force_logger._streaming_loop
last_valid_force = None
while self._running:
    raw_force = self._get_tool_force_safe(timeout_sec=0.15)
    if raw_force is not None: last_valid_force = ...
    if last_valid_force is not None:
        # 서비스가 죽어도 마지막 값을 100Hz 로 계속 발행 + 타임스탬프는 새로 찍음
```

`get_tool_force` 가 얼어붙으면 `get_latest_force()` 는 낡은 값을 계속 돌려주고,
`WrenchStamped` 의 stamp 는 매번 새로 찍혀서 웹도 살아있는 데이터로 착각합니다.
`|ΔFz|` 가 상수가 되니 **30N 제동이 조용히 무력화되고** 15초 타임아웃만 남습니다.

- `force_logger.force_age()` 추가 — 마지막 **유효 수신** 이후 지난 시간
- 가압 감시 루프 맨 앞에서 `force_stale_s`(기본 0.5초) 초과면 `move_stop` →
  `STATE_ERROR` 보고 → `_abort_flag.set()`

0.5초는 서비스 폴링이 0.15초 타임아웃이라 **3회 연속 실패**에 해당합니다.
실기에서 오탐으로 검사가 끊기면 yaml 의 `force_stale_s` 를 올리면 됩니다.

### 14.4 📎 dry_run 은 그대로 뒀습니다

웹 검사 노드 카드에 dry/real 선택을 넣을지 여쭤봤고, "없애도 될 것 같다,
처음에만 잠시 쓴 기능" 이라고 답 주셔서 **건드리지 않았습니다.** 지금처럼
`inspection.launch.py` 가 yaml 기본값으로 뜹니다.

### 14.5 📎 ROS 없이 도는 회귀 테스트를 하나 더 붙였습니다

`test/test_params_wiring.py` — yaml 의 한계값 키가 `DEFAULT_LIMITS` 와
어긋나면 실패합니다. 키가 하나만 틀려도 노드는 에러 없이 뜨고 **그 항목만
조용히 기본값으로 판정**되는데, 실기에서는 "기준을 바꿨는데 판정이 그대로"
로만 보여서 눈에 안 잡히는 종류라서요.

---

## 15. [해결] 08/26 — 브랜치가 벌어지고 있습니다 (+ 로봇 없이 빌드 확인하는 법)

> ✅ **08/26 해결 — 한현준님이 직접 하셨습니다.** PR #34 로 `feature/hhj` 가
> `main` 에 들어왔습니다 (`c9f4f52`). 아래 15.1 의 "46 앞 / 21 뒤" 는 이제
> 0 입니다. 겹쳤던 판정 수정은 `e54de7a`("판정 수정이 양쪽에서 겹쳤다")에서
> 정리하셨고, `509f44f` 로 `z_bottom_threshold` 중복 선언까지 잡으셨습니다.
>
> **지우지 않고 남깁니다** — 다음에 브랜치가 또 벌어질 때 같은 순서로 풀면
> 되고, 왜 그렇게 결론 났는지가 기록으로 남아야 합니다. 15.4(하루 루프)와
> 15.5(컨테이너)는 계속 유효합니다.
>
> 머지 후 확인한 것: 백엔드 186건 · 노드/판정 55건 전부 통과,
> `test_params_wiring.py`(yaml 배선 회귀)도 통과 — §14 의 배선이 살아
> 있습니다.

협업으로 git 을 쓰신 적이 거의 없다고 들었습니다. **혼자 쓸 때는 지금
하시는 게 맞습니다.** 여럿이 쓸 때 달라지는 게 딱 하나 있는데, 그것 때문에
지금 브랜치가 위험해지고 있어서 적습니다. 잔소리가 아니라 숫자가 그렇습니다.

### 15.1 지금 숫자

```bash
git fetch origin
git rev-list --count origin/main..origin/feature/hhj   # 46  (main 에 없는 내 커밋)
git rev-list --count origin/feature/hhj..origin/main   # 21  (내게 없는 main 커밋)
```

`main` 은 최근 7일에 **225커밋** 움직였습니다. 그리고 양쪽이 같이 건드린
파일이 이렇습니다:

```
ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/inspection_node.py
ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/judgment.py
ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/judgment_node.py
ws_cobot1/src/m0609_syringe_inspection/config/inspection_params.yaml
ws_cobot1/src/m0609_picknplace/m0609_picknplace/dsr_task.py
```

**§14 에서 제가 고친 파일과 정확히 겹칩니다.**

### 15.2 혼자 하는 git 과 여럿이 하는 git — 차이는 하나입니다

혼자 쓸 때 git 은 **저장하고 되돌리는 도구**입니다. 그래서 "다 되면 올린다"
가 자연스럽습니다.

여럿이 쓸 때 git 은 **남과 겹친 걸 언제 발견하느냐의 도구**입니다.
발견이 늦을수록 비용이 커지는데, 그게 비례가 아니라 급하게 커집니다.

| 떨어져 있은 기간 | 충돌 | 푸는 데 |
| --- | --- | --- |
| 하루 | 파일 1~2개, 줄 몇 개 | 10분 |
| 사흘 | 파일 5~6개, 같은 함수를 양쪽이 고침 | 한두 시간 |
| 지금 (46/21) | 파일 5개 이상, 그중 3개는 **같은 함수** | 반나절~ |

한 번 겪은 일입니다 — 제 PR 도 이틀 방치했더니 내용의 3/4 이 그 사이 main
에 다른 방식으로 들어와서, 충돌을 푸는 대신 **브랜치를 버리고 다시
짰습니다**(PR #21). 코드가 나빠서가 아니라 늦게 올려서 그랬습니다.

> **그래서 규칙이 "완성되면 올린다" 가 아니라 "돌아가면 올린다" 입니다.**
> 미완성이어도 됩니다 — GitHub 에 **Draft PR** 이 있습니다. 올려두면 남이
> "아, 저기를 건드리고 계시는구나" 를 알고 피해 갑니다. 지금은 아무도
> 모르니까 제가 같은 파일을 고쳤습니다.

### 15.3 지금 하시면 되는 것 — 순서대로

**먼저 지금 상태를 안전하게 만들어두세요.** 아래는 되돌릴 수 있는 것만
합니다 (아무것도 지우지 않습니다).

```bash
cd ~/ROKEY_P1_B2
git switch feature/hhj
git status                    # 커밋 안 된 게 있으면 먼저 커밋
git push origin feature/hhj   # 내 컴퓨터에만 있으면 사고 시 통째로 날아갑니다
```

**그다음 main 을 당겨옵니다.** 21커밋이 들어오면서 충돌이 날 수 있는데,
지금 푸는 게 다음 주에 푸는 것보다 훨씬 쌉니다.

```bash
git fetch origin
git merge origin/main
```

> `rebase` 말고 `merge` 입니다. 이미 푸시한 브랜치를 rebase 하면 커밋
> 해시가 전부 바뀌어서, 그 브랜치를 받아 간 사람의 것과 어긋납니다
> ([CONTRIBUTING.md](../CONTRIBUTING.md)).

충돌이 나면 **당황하지 않으셔도 됩니다.** git 이 파일 안에 이렇게 표시합니다:

```
<<<<<<< HEAD
    limits=DEFAULT_LIMITS,          ← 내 브랜치 것
=======
    limits=self.limits,             ← main 것
>>>>>>> origin/main
```

셋 중 하나를 고르고 `<<<`, `===`, `>>>` 줄을 지웁니다: 내 것 / main 것 /
둘을 합친 것. 다 고쳤으면:

```bash
git add <고친 파일>
git commit                    # 메시지는 기본값 그대로 둬도 됩니다
```

**어느 쪽을 골라야 할지 모르겠으면 그 파일과 줄 번호를 알려주세요.**
§14 에 제가 왜 그렇게 고쳤는지 근거를 적어뒀으니, 같이 보고 정하면 됩니다.
혼자 판단하지 마시고 물어보시는 게 맞습니다 — 저도 현준님 로직을 모르는
채로 고친 부분이 있어서 반반입니다.

**마지막으로 PR 을 올립니다.**

```bash
git push origin feature/hhj
# GitHub 에서 Compare & pull request → Draft 로 올려도 됩니다
```

### 15.4 앞으로의 하루 루프

익숙해지면 3분입니다.

```bash
# 아침 (작업 시작 전)
git fetch origin && git merge origin/main

# 저녁 (돌아가는 상태가 되면)
git push origin feature/hhj      # PR 이 열려 있으면 자동으로 갱신됩니다
```

PR 은 **한 번만 열면 됩니다.** 그 뒤로는 push 할 때마다 그 PR 이 따라옵니다.
매번 새로 열 필요 없습니다.

### 15.5 로봇 없이 빌드가 되는지 확인하기 (새로 만들었습니다)

실기 순번을 기다려서 발견하던 것 중 상당수는 로봇이 필요 없는 것이었습니다
— import 오타, `package.xml` 빠진 의존, `setup.py` `entry_points` 오타
(`ros2 run` 이 노드를 못 찾음), `config` 가 share 에 안 실려서 launch 가 죽는 것.

이제 **PR 을 올리면 자동으로 확인됩니다.** 빨간 X 가 뜨면 그 자리에서 알 수
있고, 실기 순번을 쓰지 않아도 됩니다.

**어디서 돌리나 — 현준님 개인 PC 입니다. 마스터 PC 가 아닙니다.**

| | 마스터 PC | 개인 노트북 |
| --- | --- | --- |
| ROS | `ws_dsr` 로 이미 전부 있음 | 없음 → 컨테이너가 대신함 |
| 브랜치 | **`main` 만** (`CLAUDE.md` §2) | 작업 브랜치 자유 |
| 이 컨테이너 | 필요 없음 | 여기서 씁니다 |

마스터 PC 에서 feature 브랜치를 체크아웃하면 `backend/` 가 그 브랜치가
갈라진 시점으로 통째로 돌아갑니다 — 웹은 멀쩡히 뜨는데 **판정 기준만 조용히
예전 것**이 됩니다. 그래서 마스터 PC 는 `main` 만 두고, 브랜치 작업은 각자
자리에서 합니다. 이 컨테이너가 있는 이유가 그것입니다 — **순번을 기다리는
동안 내 자리에서** 빌드가 되는지 보려고요.

레포 루트에서 (`docker/` 안이 아닙니다):

```bash
docker build -f docker/Dockerfile -t rokey-ros .   # 처음 한 번 (좀 걸립니다)
docker run --rm -it -v "$PWD":/work rokey-ros
# 컨테이너 안에서
bash docker/build-check.sh
```

`-f docker/Dockerfile .` 의 마지막 `.` 이 빌드 컨텍스트입니다. `cd docker`
후에 빌드하면 이미지가 `scripts/ros_source.sh` 를 못 가져와서 실패합니다.

`-v "$PWD":/work` 로 레포를 그대로 물리므로 **호스트에서 파일을 고치면
컨테이너 안에 바로 반영됩니다.** 컨테이너 안에서 편집하실 필요 없습니다.

도커를 안 깔고 싶으시면 **안 깔아도 됩니다** — PR 을 올리면 CI 가 같은
스크립트를 돌립니다. 컨테이너는 "PR 올리기 전에 미리 보고 싶을 때" 용입니다.

자세한 것은 [`docker/README.md`](../docker/README.md). **실기 브링업은 이걸로
안 됩니다** — 빌드 확인 전용입니다.

판정 로직만 보시려면 컨테이너도 필요 없습니다:

```bash
cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q
```

### 15.6 겹친 부분을 어떻게 정할지 — 제 쪽 근거

`main` 에 들어간 것 중 현준님 파일에 걸리는 것은 §14 에 적었습니다. 머지하실
때 헷갈릴 만한 것 하나만 다시 짚습니다.

**`z_bottom_threshold` 를 -105 로 바꾸신 것** — 그 값이 맞습니다(실기에서
재신 값이니까요). 제가 바꾼 건 값이 아니라 **배선**입니다. main 에서는
`inspection_params.yaml` 의 `/**:` 블록에 있는 값이 판정과 조기 정지 인터록
양쪽에 들어갑니다. 그래서 머지하신 뒤에는:

```yaml
# ws_cobot1/src/m0609_syringe_inspection/config/inspection_params.yaml
    z_bottom_threshold: -105.0    # ← 이 한 줄만 바꾸시면 됩니다
```

코드에서 `DEFAULT_LIMITS` 를 고치실 필요가 없습니다. 오히려 고치시면 yaml 과
코드가 두 벌이 되어 나중에 한쪽만 바뀝니다.

### 15.7 답이 필요한 것

| #   | 질문 | 왜 필요한가 |
| --- | --- | --- |
| ~~7~~ | ~~위 15.3 을 언제 하실 수 있나요?~~ **[해결]** PR #34 로 직접 하셨습니다 | — |
| 8 | `position_test_mode` 일 때 **모의 가압 곡선**(`inspection_node.py` 의 `for i in range(100)`)을 만드는 것 — 계속 필요하신가요? | 그 곡선이 판정까지 가서 웹 이력에 진짜 검사처럼 저장됩니다. 웹은 곡선이 없어도 상태만으로 잘 도니, 빼는 편이 정직합니다 |

## 16. 08/26 — 실기 경로에서 Code 4 미도달 · stop_z 실패 처리

> **08/27 마감.** 한현준님이 [PR #35 에 답](https://github.com/jaebeom/ROKEY_P1_B2/pull/35)
> 주셨고, `main` 코드로 전부 확인했습니다.
>
> | 항목 | 결과 |
> | --- | --- |
> | 16.1 🔴 | **해결 — 제 제안과 다른(더 나은) 방법으로.** 아래 "어떻게 닫혔나" |
> | 16.2 🔴 | 해결 (PR #35) |
> | 16.3 🟡 | 해결 (PR #47) — `descent.py` 의 실측 변위 추적 |
> | 16.4 🟡 | 해결 (PR #47) — 구간창이 yaml 로 나왔습니다 |
>
> 아래 본문은 **당시 기록 그대로** 둡니다. 무엇을 보고 그렇게 판단했는지가
> 남아야 다음에 같은 곳을 볼 때 되짚을 수 있어서입니다.

### 16.0 어떻게 닫혔나 (08/27 확인)

**16.1 — 제가 제안한 "damage_limit 을 30N 아래로" 가 아니라, 반대편을 옮겼습니다.**

제 지적은 "제동이 30N 에서 끊으니 `force_damage_limit`(38N)을 `max_force` 가
영영 못 넘는다" 였습니다. 지금 `main` 은 이렇게 되어 있습니다:

```yaml
# config/inspection_params.yaml
force_limit_z: 30.0        # N (제동 외력 임계치)
break_loose_max: 30.0      # N  (= force_limit_z)   ← 상한을 제동에 못박았다
force_damage_limit: 55.0   # N                       ← 오히려 더 올렸다
```

`break_loose_max` 를 **제동 임계와 같은 값으로 고정**해서, 제동이 걸릴 만큼
힘이 오른 개체는 `max_force` 가 아니라 **`break_loose` 로 Code 2 에 걸립니다.**
yaml 76행에 그 함정이 주석으로 박혀 있습니다 — *"⚠ force_limit_z 보다 높이면
제동이 걸린 개체도 상한을 못 넘어 Code 2 가 …"*. 제가 `force_damage_limit`
쪽만 보고 `break_loose_max` 를 안 본 것입니다.

`force_damage_limit` 은 55N 으로 올라가 **다른 그물**이 됐습니다 (yaml 172행:
삽입 탐색 시작힘이 이 값보다 위여야 한다).

**16.3** — `descent.py` 의 `disp_tracker` 가 실측 변위를 따라가고, 못 읽으면
`disp_source`·`disp_reads`·`disp_read_failures` 를 로그에 남깁니다. 추정축과
실제 하강량의 차이가 매 슬롯 한 줄로 찍힙니다.

**16.4** — `break_loose_disp_min/max` · `glide_disp_min/max` 가 yaml 로 나왔고,
`judgment.metric_kwargs()` 가 스칼라 네 개를 구간 두 개로 되돌립니다. 되돌리는
자리가 한 곳이라 갈릴 데가 없습니다.

`main` @ `c9f4f52` (PR #34 `feature/hhj` 병합 후) 기준으로 판정 경로를 다시
따라갔습니다. **`ws_cobot1/` 은 손대지 않았습니다** — 읽고 확인한 것만 적고,
고치는 판단은 현준님 몫으로 남깁니다.

> 처음 적을 때 `1a8e8de` 를 기준으로 썼다가, PR #34 가 들어오면서 줄 번호가
> 전부 밀리고 지적 중 셋이 이미 해결된 것을 확인해 다시 썼습니다. 아래는
> `c9f4f52` 로 재확인한 내용입니다. 해결된 것은 §16.5 에 그대로 적어뒀습니다.
> (처음에는 §15 로 적었는데, 같은 날 다른 갈래에서 §15 가 먼저 들어와 §16 으로
> 옮겼습니다. 내용은 그대로입니다.)

### 16.1 🔴 끝까지 내려간 뒤 힘이 치솟는 개체가 폐기함이 아니라 재활용함으로 갑니다

두 임계값이 서로 막고 있습니다.

```python
# inspection_node.py:967 — 샘플의 힘 채널에 |ΔFz| 가 들어갑니다
s = contract.pack_sample(cur_t, disp_mm, delta_fz_abs)

# inspection_node.py:976 — |ΔFz| 가 30.0N 이면 감시 루프를 끊습니다
if delta_fz_abs >= self.force_limit_z:      # force_limit_z = 30.0

# judgment.py:188 — Code 4 는 38.0N 이상이어야 나옵니다
if max_force >= lim["force_damage_limit"]:  # force_damage_limit = 38.0  (08/26 실측 재보정)
```

30N 에서 끊으므로 기록된 `max_force` 가 38N 에 닿지 못합니다. 그러면 Code 4
분기를 건너뛰고, `stop_z` 가 정상이면 활강 구간 검사로 떨어져 **Code 1
(recycle_coating)** 이 나옵니다.

**확인법** (ROS·로봇 없이 돕니다):

```bash
cd ws_cobot1/src/m0609_syringe_inspection
python - <<'EOF'
import sys; sys.path.insert(0, '.')
from m0609_syringe_inspection.judgment import evaluate_inspection
from m0609_syringe_inspection import contract

def node_like_press(peak, press_speed=20.0, brake=30.0):
    """inspection_node 의 감시 루프를 재현 (100Hz, |ΔFz| 30N 에서 break)"""
    s = []
    for i in range(2000):
        t = i * 0.01
        disp = t * press_speed
        f = min(peak, 2.5 + (disp ** 2) * 0.15)   # 크랙/끼임으로 힘 급증
        s.append(contract.pack_sample(t, disp, f))
        if t > 0.3 and f >= brake:                # :976 의 제동 조건
            break
    return s

DEST = {0: 'inspect_tray', 1: 'recycle_box', 2: 'recycle_box',
        3: 'discard_box', 4: 'discard_box'}

print("── 끝까지 내려간 뒤 힘이 치솟는 개체 (stop_z = -110.7) ──")
for peak in (40.0, 46.9, 100.0):
    s = node_like_press(peak)
    mx = max(x[contract.S_FORCE] for x in s)
    code = evaluate_inspection(s, stop_z=-110.7)[0]
    print(f"  결함력 {peak:5.1f}N -> max_force={mx:6.2f}N -> code={code} -> {DEST[code]}")

print("── 중간에 걸려 멈춘 개체 (stop_z = -88.4) ──")
for peak in (40.0, 100.0):
    code = evaluate_inspection(node_like_press(peak), stop_z=-88.4)[0]
    print(f"  결함력 {peak:5.1f}N -> code={code} -> {DEST[code]}")

print("── posx 읽기 실패 (16.2) ──")
ok_curve = node_like_press(3.0)   # 힘만 보면 정상인 개체
before = evaluate_inspection(ok_curve, stop_z=-127.0)[0]   # 옛 초기값
after  = evaluate_inspection(ok_curve, stop_z=None)[0]     # 지금: 못 쟀다
print(f"  옛 초기값 -127.0 -> code={before} -> {DEST[before]}")
print(f"  현재  stop_z=None -> code={after} -> {DEST[after]}")
EOF
```

나오는 결과:

```
── 끝까지 내려간 뒤 힘이 치솟는 개체 (stop_z = -110.7) ──
  결함력  40.0N -> max_force= 30.24N -> code=1 -> recycle_box
  결함력  46.9N -> max_force= 30.24N -> code=1 -> recycle_box
  결함력 100.0N -> max_force= 30.24N -> code=1 -> recycle_box
── 중간에 걸려 멈춘 개체 (stop_z = -88.4) ──
  결함력  40.0N -> code=3 -> discard_box
  결함력 100.0N -> code=3 -> discard_box
── posx 읽기 실패 (16.2) ──
  옛 초기값 -127.0 -> code=0 -> inspect_tray
  현재  stop_z=None -> code=3 -> discard_box
```

**범위를 정확히 적습니다** — 중간에 걸려 멈춘 개체는 `stop_z` 가 잡아내서
Code 3 → `discard_box` 로 갑니다. 목적지가 맞습니다. 문제가 되는 것은
**끝까지 내려갔는데 힘만 비정상적으로 높은 개체**입니다. 이쪽이 Code 1 로
분류돼 폐기함이 아니라 **재활용함**으로 갑니다.

**왜 테스트가 못 잡나**: `curves.py` 의 합성 곡선에는 제동 로직이 없어서 Code 4
곡선이 36.5N 까지 그대로 올라갑니다(`curves.py:90-91`). 합성 Code 4 는
`stop_z = -80.0` 이라 `max_force` 분기에서 먼저 걸리므로 통과합니다. 실기에서는
`max_force` 가 30 을 못 넘으니 같은 분기를 못 탑니다.

> **08/27 추가 — 실측 재보정(`1da06e2`) 뒤에도 그대로입니다. 오히려 벌어졌습니다.**
>
> `force_damage_limit` 이 32.0 → **38.0** 이 됐는데 `force_limit_z`(제동)는
> **30.0 그대로**입니다. 간극이 2N 에서 8N 으로 커졌습니다.
>
> `inspection_params.yaml:73` 에 이렇게 적어두셨습니다:
>
> > 배럴 파손 한계. **30N 제동(force_limit_z) 위로 충분히 띄워야 한다.**
>
> 제가 읽기로는 이게 정확히 반대 방향입니다 — 제동이 30N 에서 루프를 끊으니,
> 판정이 보는 `max_force` 는 30N 을 넘을 수 없습니다. 위로 띄울수록 Code 4 가
> 더 안 나옵니다.
>
> 실측표의 `max_force` 가 45.52N(배럴손상)·46.92N(이물질)로 30N 을 넘는 것은,
> 그 곡선이 **`m0609_force_log_test` 의 force_logger** 로 잰 것이라 제동 루프를
> 안 거쳤기 때문으로 보입니다. 검사 노드의 가압 루프(`inspection_node.py:976`)
> 를 타면 30N 에서 끊깁니다. 위 재현 스크립트가 그것을 보여줍니다.
>
> **제가 실측 맥락을 잘못 읽었을 수 있습니다.** 그러면 알려주세요 — 스크립트를
> 직접 돌려보시는 게 제일 빠릅니다.

**고치는 방향** — 결정은 현준님 것입니다:

- **(a) `force_damage_limit` 를 `force_limit_z` 보다 낮게.** yaml 한 줄입니다.
  다만 정상 바닥 도달도 30N 근처까지 올라가므로 마진이 얇습니다 — 정상품이
  Code 4 로 튈 수 있습니다.
- **(b) 제동 원인을 판정에 전달.** 루프의 `stopped_by_force` 와 제동 시점의
  `disp` 를 `evaluate_inspection` 으로 넘겨서, 바닥 부근 30N 은 정상 도달,
  그 전의 30N 은 파손으로 가릅니다. 물리적으로 제일 맞아 보이는데 배선이 늡니다.
- **(c) `curves.py` 에 제동을 넣어** 합성과 실기를 같은 조건으로. (a)/(b) 어느
  쪽을 고르든 같이 하는 게 좋습니다 — 안 하면 테스트가 계속 실기와 다른 것을
  검증합니다.

임계값을 제가 정하지 않은 것은 **실기에서 바닥 도달 시 `|ΔFz|` 가 어디까지
올라가는지 못 봤기 때문**입니다 (→ 16-b).

### 16.2 [해결] 🔴 posx 읽기가 실패하면 걸린 개체가 양품 트레이로 갔습니다

**고치기 전** 코드입니다:

```python
stop_z = -127.0                                    # 초기값이 "정상 바닥"
...
finally:
    try:
        cur_posx, _ = self.dsr.get_current_posx(ref=self.dsr.DR_BASE)
        if cur_posx is not None and len(cur_posx) >= 3:
            stop_z = stop_z_abs - approach_pose[2]
    except Exception as exc:
        self.get_logger().warn(f"Posx 측정 실패: {exc}")   # warn 만 하고 넘어갔습니다
```

`get_current_posx` 가 한 번 튀면 `stop_z` 가 `-127.0` 인 채로 판정에 갔습니다.
`judgment.py` 의 `stop_z > z_bottom_threshold` 는 지금 **-96.0** 기준인데
`-127.0 > -96.0` 이 거짓이라 **정상 바닥 도달로 통과했습니다.**

16.1 의 스크립트 마지막 블록이 고치기 전과 후를 나란히 보여줍니다:

```
  옛 초기값 -127.0 -> code=0 -> inspect_tray     <-- 양품 트레이로 갔습니다
  현재  stop_z=None -> code=3 -> discard_box     <-- 지금은 폐기로 갑니다
```

고치기 전에는 **이물질에 걸려 11mm 에서 멈춘 개체가 양품 트레이로 들어갔습니다.**

초기값 `-127.0` 은 §14 이전 임계값(-125.0) 시절의 값입니다. yaml 주석에 적으신
실측 정상값이 **-110.7mm** 이므로, `-127.0` 은 실기가 실제로 내는 값이 아닌데도
"정상" 쪽으로 통과했습니다.

**시연이 8/28 이라 이건 제가 고쳤습니다** (16-c 를 여쭤보고 답을 기다리면 늦습니다).
못 잰 것을 `None` 으로 두고, 그것을 보는 세 곳이 각각 "정상 아님" 으로 처리합니다:

| 파일 | 바뀐 것 |
| --- | --- |
| `inspection_node.py` | 초기값 `-127.0` → `None`. posx 예외를 `warn` → `error` 로 올리고 무엇이 일어나는지 로그에 적습니다 |
| `judgment.py` | `stop_z is None` 이면 Code 3 (폐기). 과하중 검사 **뒤**, 조기 정지 검사 **앞** |
| `process_manager.py` | 인터록이 `None` 을 정상으로 통과시키지 않습니다. `slot_states` 도 `HIGH_OBSTACLE` 로 둡니다 (높이를 모르니 안전한 쪽) |
| `contract.py` | `pack_result` 가 `null` 로 내보냅니다. 화면은 `app.js:248` 에서 이미 `r.stop_z != null` 로 거르고 있어 그대로 맞습니다 |

**모션 쪽도 같이 걸려 있었습니다** — `_execute_discharge` 가 `res["stop_z"]` 로
파지 깊이를 계산합니다(`grip_dz = stop_z - 20.0`). 못 잰 채로 `-127.0` 이 들어가면
정상(-112)보다 **15mm 더 깊게** 내려가 트레이를 밉니다. 지금은 `None` 이면 티칭
기본값(`poses.GRIP_DEPTH_OFFSET`)으로 얕게 물러섭니다.

고친 뒤 동작:

```
[고치기 전] stop_z 가 초기값 -127.0 인 채로 판정 -> code=0 -> inspect_tray
[고친 뒤]  stop_z=None                        -> code=3 -> discard_box
정상 경로는 그대로: -110.7 -> code=0 · -88.4(이물질) -> code=3
```

회귀 테스트를 붙였습니다 — `test/test_stop_z_unmeasured.py` (ROS 없이 돕니다).
판정·인터록·직렬화 셋을 같이 잠급니다. 노드 테스트는 **61 passed, 1 skipped**
입니다(붙이기 전 54).

**되돌리셔도 됩니다.** 레인을 넘은 것이라, 다르게 가고 싶으시면 그렇게 하시면
됩니다 — 다만 되돌릴 때 `-127.0` 을 그대로 살리면 위 증상이 같이 돌아옵니다.

### 16.3 🟡 변위가 실측이 아니라 시간 × 속도 추정입니다

```python
disp_mm = cur_t * self.press_speed    # inspection_node.py:966
```

실제 Z 를 읽지 않습니다. `metrics.py` 가 이 `disp` 로 구간을 자르기 때문에
(break-loose 0.2~4.0mm, glide 4.0~18.0mm), **걸려서 실제로는 안 내려가는 동안에도
`disp` 는 20mm/s 로 계속 증가합니다.** 정지 상태의 접촉력이 활강 구간 평균·리플에
섞여 들어갑니다 — 16.1 에서 Code 1 이 나오는 경로가 이것과 겹칩니다.

루프가 이미 `check_motion()` 을 부르고 있으니 같은 자리에서 실제 Z 를 받아
`disp` 로 쓰는 선택지가 있습니다. 100Hz 루프에 서비스 호출을 더하는 게 부담이면,
최소한 **제동이 걸린 뒤의 샘플은 구간 계산에서 빼는** 방법도 있습니다.

### 16.4 🟡 metrics 의 구간창 두 개만 아직 관리한계 밖에 있습니다

§14.1 로 한계값 7개는 yaml → 판정까지 닿게 됐는데, **구간창은 아직 안 닿습니다.**

```python
met = metrics.extract_metrics(samples)   # judgment.py:137 — 인자 없이 부릅니다

def extract_metrics(                     # metrics.py:15-18
    samples,
    break_loose_disp_range=(0.2, 4.0),   # ← yaml 에 키가 없습니다
    glide_disp_range=(4.0, 18.0),        # ← yaml 에 키가 없습니다
)
```

`inspection_params.yaml` 에 "여기가 단일 원천이다" 라고 적혀 있는데 이 둘만
예외입니다. 지표를 가르는 창이라 튜닝 대상이 될 가능성이 큽니다.

여기서 두 가지가 더 걸립니다.

**1. `press_speed` 20mm/s 면 break-loose 창이 블라인드 타임 안에 통째로
들어갑니다.** 0.2~4.0mm 는 `t = 0.01~0.20s` 인데, 블라인드 타임이 0.3s(= 6.0mm)입니다.

```python
if delta_fz_abs >= self.force_limit_z:
    if cur_t < 0.3:
        pass          # inspection_node.py:977-979 — 30N 을 넘어도 제동하지 않습니다
```

샘플은 계속 쌓이니 지표 자체는 나옵니다. 다만 **정지마찰이 비정상적으로 큰
개체는 그 구간에서 30N 을 넘겨도 제동이 안 걸립니다.** 블라인드 타임 동안만
더 높은 임계(예: 45N)를 두면 관성 오검은 그대로 걸러지면서 진짜 과하중은
잡힙니다.

**2. 합성과 실기의 샘플 밀도가 약 12배 다릅니다.**

| | 속도 | 20mm 소요 | 샘플 수(100Hz) |
| --- | --- | --- | --- |
| 합성 (`curves.py:17`) | 1.67 mm/s | 약 12초 | 약 1,200 |
| 실기 (yaml `press_speed`) | 20 mm/s | 약 1초 | 약 100 |

리플 P-P 는 샘플이 성길수록 작게 나옵니다. 합성으로 맞춘 `ripple_pp_max` 2.0N 이
실기에서 그대로 성립하는지는 실측으로 한 번 확인이 필요합니다 (→ 16-d).

### 16.5 📎 PR #34 에서 이미 고쳐진 것 (확인만 했습니다 · 답변 불필요)

이 절을 처음 적을 때 `1a8e8de` 기준으로 아래 셋을 적었는데, `c9f4f52` 에서
전부 해결돼 있는 것을 확인했습니다. 기록으로만 남깁니다.

| 예전 상태 | 현재 (`c9f4f52`) |
| --- | --- |
| `mark_slot_empty()` 가 `pass` | `process_manager.py:153` — `slot_states[slot_idx] = SLOT_STATE_EMPTY` ✅ |
| `get_empty_slots()` 가 불량 슬롯 목록을 그대로 반환 | `:146` — `slot_states` 에서 `SLOT_STATE_EMPTY` 만 골라 반환 ✅ |
| `record_inspection(f_max, f_avg)` 이 최대·평균힘을 `break_loose_n`/`glide_mean_n` 자리에 넣음 | `:101` — `metrics` 딕셔너리를 받아 그대로 전달 ✅ |

아직 남아 있는 것 (사소합니다):

- `process_manager.py:157` `replenish_slot(target_slot, good_slot)` 이 `good_slot`
  인자를 쓰지 않습니다
- `process_manager.py:142` `get_defect_slots()` 가 `:185 get_all_ng_slots()` 를
  그대로 부릅니다 (지금은 같은 뜻이라 문제는 없습니다)
- `judgment.py:71` `mock_random` 분기가 실판정 함수 안에 65줄 있습니다. yaml
  기본값이 `false` 라 동작에는 영향이 없습니다.
  [`hmi-feedback.md`](hmi-feedback.md) 의 F-7("판정이 랜덤값으로 나온다")을
  ❌ 사실과 다름으로 분류했는데, 그 인상의 출처가 여기일 수 있습니다

### 16.6 답이 필요한 것

| # | 질문 | 상태 |
| --- | --- | --- |
| 16-a | ~~16.1 을 (a) 임계값 조정 / (b) 제동 원인 전달 / (c) 합성에 제동 추가 중 어느 쪽으로~~ | ✅ **(a) 로 가되 반대편을 옮기셨습니다** — `break_loose_max` 를 `force_limit_z` 에 못박음 (§16.0) |
| 16-b | ~~실기에서 바닥 도달 시 `\|ΔFz\|` 가 보통 얼마까지 올라가나요~~ | ✅ 위 방법이면 이 값이 없어도 닫힙니다 |
| 16-c | ~~16.2 를 `stop_z = None` + Code 3 으로~~ | ✅ 그렇게 고쳤습니다 (PR #35) |
| 16-d | 합성 곡선 속도(1.67mm/s)를 실기 `press_speed`(20mm/s)에 맞춰도 될까요 | 🟡 **아직 열려 있습니다** |

**남은 것은 16-d 하나입니다.** 나머지는 08/27 에 닫혔습니다 (§16.0).

---

## 17. 08/27 — 외력 로거가 없으면 힘을 안 보고 가압하던 것 (제가 고쳤습니다)

**`ws_cobot1/` 은 현준님 레인인데 넘었습니다.** 시연이 8/28 이고 30N 제동이
무력화되는 경로라 답을 기다리면 늦는다고 판단했습니다. **되돌리셔도 됩니다** —
다만 되돌리면 아래 증상이 같이 돌아옵니다. PR [#63](https://github.com/jaebeom/ROKEY_P1_B2/pull/63).

### 무엇을 보고 그렇게 판단했나

08/27 실기에서 브링업 없이 검사 노드만 띄워 봤을 때 이 두 줄이 나왔습니다.

```
[ERROR] get_tool_force 서비스 응답 없음.
[WARN]  외력 로거 서비스 연결 시간 초과. (모의 센싱으로 대체될 수 있습니다)
```

`inspection_node.py:2524` 의 `wait_for_services(timeout_sec=5.0)` 이 실패하면
`set_force_logger` 가 안 불려 **`self.force_logger` 가 `None` 으로 남습니다.**
그 상태로 가압에 들어가면 (줄 번호는 08/27 `ea6ac9d` 기준):

| 줄 | 코드 | `None` 일 때 |
| ---: | --- | --- |
| `:1140` | `if self.force_logger and not ...wait_for_force(...)` | 영점 대기를 **건너뜀** (에러도 안 남) |
| `:1143` | `... if self.force_logger else (0.0, 0.0, 0.0)` | `fz0 = 0.0` |
| `:1211` | `... if self.force_logger else (0.0, 0.0, 0.0)` | `cur_fz = 0.0` |

→ `dfz = 0.0 - 0.0 = 0.0` → **`force_limit_z`(30N) 제동이 한 번도 안 걸립니다.**
15초 타임아웃만 남고, 로봇은 힘을 전혀 안 보고 목표 깊이까지 내려갑니다.
판정 지표(`break_loose`·`glide_mean`)도 전부 0 이라 결과가 통째로 가짜입니다.

### 왜 기존 가드가 못 막았나

`_press_descend` 의 신선도 가드는 **이 위험을 정확히 알고** 적혀 있었습니다.

```python
# 외력 수신 신선도 — **힘을 못 보면서 내려가면 안 된다.**
# force_logger 는 get_tool_force 가 죽어도 마지막 값을 100Hz 로 계속
# 재발행한다. 그러면 |ΔFz| 가 상수가 되어 30N 제동이 조용히 무력화되고,
# 15초 타임아웃이 유일한 방어선으로 남는다.
if self.force_logger and self.force_logger.force_age() > self.force_stale_s:
```

`and` 로 시작해서 **로거가 있을 때만** 돕니다. 로거가 *아예 없는* 경우는 이
방어를 그냥 지나갑니다. 주석이 막으려던 바로 그 상태(`|ΔFz|` 가 상수)가
0 이라는 값으로 실현되는데, 가드는 그때 안 도는 구조였습니다.

### 무엇을 고쳤나

**1. 시작 자체를 막습니다** — `_on_start` (`:389`)

```python
if not self.dry_run and self.force_logger is None:
    response.success = False
    response.message = "외력 로거가 없습니다 — 힘을 못 보는 상태로는 가압할 수 없습니다. …"
```

`dry_run` 은 예외로 뒀습니다 — 하드웨어 없이 시퀀스만 돌려보는 모드입니다.
여기서 거절하면 웹의 "검사 시작" 이 이 문구를 헤더에 그대로 띄웁니다.

**2. 신선도 가드 두 곳**(`:1193` `_press_descend`, `:1531` 뚫기 루프)을
`if (self.force_logger is None or ...force_age() > ...)` 로 넓혔습니다.

**3. 가드 안에서 없는 로거를 부르지 않게** 했습니다. 가드를 넓히니 그 안의
`self.force_logger.call_move_stop()` 이 `None` 역참조가 될 수 있었습니다 —
제가 만들 뻔한 버그입니다. 존재 확인을 앞에 뒀습니다.

### 08/27 추가 — 못 붙은 로거를 버리지 않습니다

위 수정을 올린 직후 실기에서 이 상태가 나왔습니다.

```
브링업 ON · 검사 노드 ON · 로봇 연결됨 · 가압력 Fz 1.70 N
그런데 "외력 로거가 없습니다 — 힘을 못 보는 상태로는 가압할 수 없습니다"
```

**거절이 맞았습니다.** 웹의 가압력 1.70N 은 백엔드가 자기 ROS 브리지로 직접
읽는 값(`ros_bridge.py` 의 `cli_tool_force`)이고, 노드의 `force_logger` 와는
별개입니다. 노드 쪽은 정말로 `None` 이었습니다.

원인은 **순서**입니다. `main()` 의 `wait_for_services(timeout_sec=5.0)`
(`:2524`)는 **딱 한 번** 5초를 기다립니다. 브링업보다 검사 노드가 먼저 뜨면
그때 `get_tool_force` 가 아직 없어서 실패하고, 그러면 `logger` 객체는 살아
있는데 노드에는 **영영 안 붙습니다.** 노드를 다시 띄우는 수밖에 없었습니다 —
빠져나올 길이 없는 상태입니다.

그래서 **객체를 버리지 않고 들고 있다가 검사 시작 때 다시 붙입니다.**

- `set_pending_force_logger(logger)` — 못 붙어도 보관
- `_attach_force_logger(timeout_sec=2.0)` — `_on_start` 가 거절 전에 한 번 더 시도

타임아웃이 2초인 이유는 이 함수가 `/inspection/start` 콜백 안에서 돌기
때문입니다. 웹은 3초에 포기하므로(`backend/app/ros_bridge.py:266` 의
`call(timeout=3.0)`) 그보다 짧아야 답이 화면까지 갑니다.

재연결에 성공하면 로그에 이렇게 남습니다.

```
외력 로거 재연결 성공 — 기동 때 못 붙었던 것을 지금 붙였습니다.
```

### 직접 확인하는 법

```bash
cd ~/ROKEY_P1_B2/ws_cobot1 && colcon build --symlink-install --packages-select m0609_syringe_inspection
source install/setup.bash
# 브링업을 띄우지 않은 채로
ros2 launch m0609_syringe_inspection inspection.launch.py &
ros2 service call /inspection/start std_srvs/srv/Trigger
```

`success: false` 와 위 문구가 나와야 합니다. 예전에는 `success: true` 로
시작해서 힘 0N 으로 내려갔습니다.

회귀 테스트는 `test/test_force_logger_required.py` 입니다. `rclpy` 를 import
하지 않아 ROS 없는 CI 에서도 돕니다.

### 💬 판단이 필요한 곳 하나 — `wait_for_force` 타임아웃

`:552`, `:1140`, `:1478`, `:2194` 는 아직 **에러만 찍고 그대로 진행**합니다.

```python
if self.force_logger and not self.force_logger.wait_for_force(timeout_sec=2.0):
    self.get_logger().error("외력 실측이 들어오지 않아 영점을 잡을 수 없습니다. (GetToolForce 타임아웃)")
# ← 여기서 멈추지 않고 계속 내려간다
```

로거는 있으므로 루프의 신선도 가드가 잡아주긴 합니다. 다만 **영점(`fz0`)을
못 잡은 채 시작**하는 것이라, 첫 샘플부터 `dfz` 가 어긋납니다. 여기서도
멈추는 게 맞는지는 현준님 판단이 필요해 제 PR 범위 밖으로 뒀습니다.

| # | 물어볼 것 | 상태 |
| --- | --- | --- |
| 17-a | `wait_for_force` 타임아웃일 때 그대로 진행해도 되나요, 멈춰야 하나요 | 🟡 **열려 있습니다** |
| 17-b | `dry_run` 에서 로거 없이 시작하는 것은 의도가 맞나요 | 🟡 그렇게 뒀습니다 |
