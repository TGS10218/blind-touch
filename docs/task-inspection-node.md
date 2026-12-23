# TASK: 검사 시퀀스 노드 (`inspection_node`)

**이 문서 하나만 있으면 됩니다.** 통째로 AI 도구에 붙여넣고 시작하셔도 됩니다.

---

## 1. 이 작업이 무엇인가

로봇이 트레이에서 시린지를 꺼내 지그에 꽂고, 플런저를 일정한 속도로 밀면서
힘–변위 곡선을 만든 뒤, 판정 결과에 따라 OK/NG 슈트로 배출하는 노드입니다.

**이것이 프로젝트의 크리티컬 패스입니다.** 이 노드가 없으면

- 웹 화면의 시작·정지 버튼이 제어할 대상이 없고
- 실기 곡선이 나오지 않아 관리한계를 세울 수 없으며
- 데모 자체가 성립하지 않습니다

나머지(계약·판정·리플레이·백엔드·화면)는 이미 서 있고, **이 노드만 채우면 연결됩니다.**

---

## 2. 지금 상태

```
ws_cobot1/src/syringe_inspection/syringe_inspection/inspection_node.py
```

토픽·서비스·상태 전이·데이터 수집은 **전부 붙어 있습니다.** 비어 있는 것은
실제 좌표와 모션뿐이고, `TODO(티칭)` 으로 7곳 표시해뒀습니다.

```bash
grep -n "TODO(티칭)" ws_cobot1/src/syringe_inspection/syringe_inspection/inspection_node.py
```

### 웹 화면과의 관계 — "왜 다 대기 상태냐" (08/22)

운전 패널에서 이 노드를 켜면 "실행 중"으로 뜨는데 로그에 `dry_run=True` 가
보입니다. **로봇을 움직이지 않고 상태·토픽 경로만 확인하는 모드**로 뜬 것이고,
고장이 아닙니다 (웹 운전 패널의 기동 명령이 현재 dry_run 기본값으로 띄웁니다 —
티칭이 끝나면 `supervisor.py` 의 기동 명령에 `-p dry_run:=false` 를 붙이는
변경이 필요합니다).

위쪽 BLIND TOUCH 화면(곡선·접촉 게이지·판정·이력)은 이 노드가 내보내는 토픽의
**소비자**입니다. 헤더의 [시작] 버튼 = 이 노드의 `/inspection/start` 호출.
그래서 티칭이 채워져 실제 사이클이 돌기 전까지 화면이 대기로 있는 게
정상이고, 이력에 보이는 OK/NG 는 합성·리플레이 테스트 데이터입니다.
지금 화면을 시연용으로 쓰려면 리플레이(`./scripts/run_replay.sh` + CSV)를
돌리세요 — 발표 백업 플랜과 같은 구성입니다.

---

## 3. 먼저 해볼 것 — 로봇 없이 띄워보기

`dry_run` 이 기본 `true` 라 **로봇 없이도 뜹니다.** 상태 전이와 곡선 발행이
어떻게 도는지 먼저 눈으로 보세요.

```bash
cd ws_cobot1 && colcon build --symlink-install --packages-select syringe_inspection
source install/setup.bash

ros2 run syringe_inspection inspection_node          # 터미널 1
ros2 service call /inspection/start std_srvs/srv/Trigger   # 터미널 2
ros2 topic echo /inspection/state
```

웹까지 같이 띄우면 화면에 곡선이 그려지는 것도 볼 수 있습니다.

```bash
./scripts/run_web.sh     # http://localhost:8000
```

---

## 4. 채워야 할 것 7곳

### ① 트레이 취출 — `cycle()`

팔레트 패턴 연산으로 `index` 번째 좌표를 만들어 `movej` 로 접근 → `movel` 하강 → 파지.

16개를 개별 티칭하지 않습니다. **모서리 몇 점만 티칭하고 수식으로 생성**하면
트레이 규격이 바뀌어도 대응됩니다. 순응 제어를 켜고 접근해야 얇은 배럴이 안 깨집니다.

### ② 지그 삽입 — `cycle()`

`movel` 로 직선 삽입하면서 **삽입력을 모니터링**해 안착 여부를 확인합니다.
규정 삽입력에 도달하지 않으면 미삽입으로 판정하고 재시도.

### ③ 접촉점 탐색 하강 — `find_contact()`

순응 제어를 켠 채 천천히 내려갑니다. **비동기 이동(`amovel`)** 으로 보내야
아래 루프가 힘을 보면서 멈출 수 있습니다. 동기 이동으로 보내면 다 내려간 뒤에야
제어가 돌아옵니다.

```python
d.amovel(d.posx(0, 0, -30, 0, 0, 0), vel=SEARCH_SPEED,
         ref=d.DR_BASE, mod=d.DR_MV_MOD_REL)
```

### ④ 접촉 시 정지 — `find_contact()`

힘이 `CONTACT_N` 을 넘는 순간 `d.stop(d.DR_SSTOP)`. **그 지점이 변위 원점**입니다.

> 비전이 없어도 되는 이유가 여기 있습니다. 플런저 헤드 높이를 미리 알 필요 없이
> 촉각이 개체 편차를 실시간으로 흡수합니다.

정지 직후 `self.contact(z, |ΔFz|, stopped_by_force)` 를 부르면 `/inspection/contact`
로 나가고, 웹의 게이지가 그 순간 초록으로 바뀝니다. **이 호출은 이미 붙어 있으므로
따로 하실 것은 없고**, `d.stop()` 을 넣을 때 순서만 지켜 주세요 —
정지 → `self._pos_z` 읽기 → `self.contact(...)`.

접촉을 **못 잡은 경우에도** 나갑니다(`stopped_by_force=False`). 조작자가
"지그가 빈 것"과 "감지가 안 되는 것"을 구분할 수 있어야 하기 때문입니다.

### ⑤ 등속 가압 — `press_and_record()`

`PRESS_SPEED = 1.67 mm/s` (= 100 mm/min). **이 속도는 타협 대상이 아닙니다.**
올리면 동적 효과가 섞여 마찰 특성이 왜곡됩니다. 이것도 비동기로 보내고
루프가 샘플을 모읍니다.

### ⑥ 분류 배출 — `cycle()`

판정 결과에 따라 `movec` 로 OK / NG 슈트로. 경유점에 반경을 줘 블렌딩하면
정지 없이 흐르는 경로가 되어 사이클 타임이 줄고 보기에도 좋습니다.

### ⑦ 좌표 티칭 — 웹으로 따면 됩니다

위 동작들에 필요한 실제 좌표. 지그·트레이가 자리 잡은 뒤에 하고,
**펜던트 없이 웹에서 끝낼 수 있습니다**:

1. 브링업 기동(virtual 로 연습 → real) 후, 로봇 조작 카드의
   **마우스 텔레옵**(좌클릭 드래그 XY · 휠 Z)과 조그로 로봇을 원하는
   지점(트레이 모서리, 지그 위, 가압 시작점, OK/NG 슈트)에 맞춥니다
2. **posx [복사]** 버튼을 누르면 `posx([x, y, z, a, b, c])` 가 DRL 형식
   그대로 클립보드에 담깁니다 (관절 자세가 필요하면 posj)
3. 그 값을 `TODO(티칭)` 자리에 붙여넣습니다

터미널에서 실제 구동으로 확인할 때는 dry_run 을 끕니다:

```bash
ros2 run syringe_inspection inspection_node --ros-args -p dry_run:=false
```

---

## 5. 반드시 지켜야 할 것

**앞선 작업에서 실제로 겪은 함정들입니다.** 모르고 밟으면 몇 시간씩 날아갑니다.

### `DSR_ROBOT2` 호출은 타임아웃이 없다

`spin_until_future_complete` 에 타임아웃 인자가 없어서, 컨트롤러가 응답하지 않으면
**로그 한 줄 없이 그 스레드가 영원히 멈춥니다.** 직접 서비스를 부를 때는 반드시
`timeout_sec` 을 거세요. (`session_check.py`, `dsr_task.py` 에 예시가 있습니다)

### 서비스 이름이 보이는 것과 부를 수 있는 것은 다르다

죽은 노드가 남긴 서비스 이름이 그래프에 한동안 남습니다. **브링업이 꺼져 있는데
"서비스 122개 확인" 이 찍히면서 통과하는** 일이 실제로 있었습니다.
이름이 아니라 `dsr_controller2` **노드가 살아 있는지** 보세요. (이미 그렇게 되어 있습니다)

### 순응 제어 해제를 `try/finally` 로

예외로 빠지면 순응 제어가 켜진 채 남아 다음 동작의 위치 정밀도가 무너집니다.
(`inspect_one()` 에 이미 적용되어 있습니다 — 새로 추가하는 구간에도 지키세요)

### 삽입 중 강성은 낮아야 한다

**뻣뻣하면 부품이 기울어진 채 끼어서 더 깊이 박힙니다.** 앞선 기어 조립 실습에서
이것 때문에 마지막 삽입이 계속 실패했습니다. 삽입은 위치를 정확히 맞추는 일이 아니라
**부품이 스스로 자리를 찾게 두는 일**입니다.

```python
STIFF_SEARCH = [500, 500, 500, 20, 20, 20]      # 탐색·삽입 — 부드럽게
STIFF_PRESS  = [3000, 3000, 3000, 100, 100, 100] # 가압 — 힘을 전달
```

### `check_force_condition()` 은 DRL 과 참거짓이 반대다

쓰게 되면 주의하세요. ROS 2 래퍼는 **조건 만족 시 `0`(거짓), 불만족 시 `-1`(참)** 을
돌려줍니다. DRL 방식대로 `if check_force_condition(...)` 라고 쓰면 접촉 전에 통과합니다.
반드시 `== 0` 으로 비교하세요.

---

## 6. 내보내야 하는 것 (계약)

`syringe_inspection/contract.py` 가 단일 진실 원천입니다. **이미 코드에 붙어 있으니
형식을 새로 만들 필요는 없고**, 무엇이 언제 나가는지만 알아두세요.

| 이름 | 내용 |
| --- | --- |
| `/inspection/sample` | `[t_s, disp_mm, force_n]` — 가압 중 고주기 |
| `/inspection/state` | `idle · picking · inserting · searching · pressing · judging · sorting · error` |
| `/inspection/contact` | 접촉 지점 — `z_mm`, `delta_fz_n`, `threshold_n`, `stopped_by_force` |
| `/inspection/result` | 3지표 + 판정 (+ `contact_z_mm`) |
| `/inspection/start` · `/stop` | `std_srvs/Trigger` |

**변위 원점은 이 노드가 잡습니다.** 접촉 감지 지점을 0으로 삼아 `disp_mm` 을
계산해 내보냅니다. 눌러 들어간 거리가 양수, 가압력이 양수입니다.

접촉 Z 를 `/inspection/contact` 와 결과의 `contact_z_mm` 양쪽으로 내보내는 이유가
있습니다. 접촉은 **가압이 시작되기 전에** 일어나므로 결과에만 실으면 조작자가
검사가 끝난 뒤에야 알게 됩니다. 결과 쪽은 이력에 저장돼서, 나중에 곡선을 다시
열었을 때 "어느 높이에서 잰 것인가"를 되찾는 용도입니다.

### 힘·변위는 `rt_topic` 으로 받습니다

`get_tool_force()` 서비스를 폴링하면 왕복 지연 때문에 곡선이 계단처럼 끊깁니다.
컨트롤러가 실시간 토픽을 발행할 수 있는데 **기본값이 꺼져 있습니다.**

```yaml
# dsr_controller2 파라미터
use_rt_topic_pub: true
rt_timer_ms: 10                 # 100 Hz
rt_topic_keys: ['external_tcp_force', 'actual_tcp_position']
```

> **미검증입니다.** 컨트롤러 소스에서 확인한 것이고 실기에서 돌려본 적이 없습니다.
> 08/21 세션에서 실제 발행 주기부터 재야 합니다 (§8).

---

## 7. 확인하는 법

```bash
# 상태 전이가 순서대로 도는가
ros2 topic echo /inspection/state

# 곡선이 나오는가
ros2 topic hz /inspection/sample

# 판정이 나오는가
ros2 topic echo /inspection/result
```

웹 화면(`./scripts/run_web.sh`)을 같이 띄우면 곡선과 판정이 눈에 보입니다.
**로봇을 실제로 움직일 때는 속도를 낮추고 E-Stop 에 손이 닿는 위치에 있으세요.**

---

## 8. 08/21 로봇 세션에서 같이 할 것

같은 로봇 점유 시간에 세 가지를 끝냅니다. **로봇을 움직이지 않는 측정 도구**입니다.

```bash
./scripts/session_check.sh check         # rt_topic 이 오는가, 몇 Hz 인가
./scripts/session_check.sh resolution 20 # 정지 상태 잡음 = 실질 분해능 (Go/No-Go)
./scripts/session_check.sh capture 30    # 곡선 CSV — 주말 작업 원본이 됩니다
```

`resolution` 은 두 번 돌립니다 — 툴에 아무것도 안 단 상태로 한 번,
알고 있는 무게(500 g = 4.90 N)를 매달고 한 번. 두 평균의 차이가 실제 하중과 맞으면
측정을 신뢰할 수 있습니다. 출력되는 **3σ** 가 잡음과 구분되지 않는 힘의 크기이며,
이 값이 그대로 판정 기준의 하한이 됩니다.

이 세션은 **실험 담당과 함께** 들어가는 것이 좋습니다. 한 사람이 노드를 돌리고
다른 사람이 절차·기록을 맡으면 부하가 나뉩니다.

---

## 9. 참고

| 문서 | 내용 |
| --- | --- |
| [`웹계층_실행계획.html`](웹계층_실행계획.html) | 전체 계획, 일정, 아키텍처 |
| [`촉각_품질검사_제안서_v2.html`](촉각_품질검사_제안서_v2.html) | §5 동작 시퀀스와 모션 선택 근거, §6 판정 지표 |
| [`../ws_cobot1/src/syringe_inspection/README.md`](../ws_cobot1/src/syringe_inspection/README.md) | 패키지 구조, 인터페이스 |
| [`../ws_cobot1/src/m0609_picknplace/README.md`](../ws_cobot1/src/m0609_picknplace/README.md) | 앞선 실습의 트러블슈팅 — 위 §5 함정들의 상세 |
