# syringe_inspection

시린지 활강력 촉각 검사 셀. 계약 · 판정 · 리플레이 · 세션 측정.

전체 계획은 [`docs/웹계층_실행계획.html`](../../../docs/웹계층_실행계획.html) 참고.

## 모듈

| 파일 | 내용 | ROS 의존 |
| --- | --- | --- |
| `contract.py` | 토픽·스키마·CSV **단일 진실 원천** | 없음 |
| `metrics.py` | 3지표 산출 + 관리한계 + 판정 | 없음 |
| `curves.py` | 합성 곡선 (리플레이·테스트 공용) | 없음 |
| `session_check.py` | 08/21 세션용 측정 도구 | 있음 |
| `replay_node.py` | CSV → 토픽 | 있음 |

앞의 셋은 ROS 없이 돈다. **백엔드가 이 모듈을 그대로 import 한다** — 판정 로직을
두 벌로 만들면 화면과 노드의 판정이 갈리기 때문이다.

## 인터페이스

커스텀 메시지를 만들지 않는다. `ament_python` 에서 `.msg`/`.srv` 를 쓰려면 별도
인터페이스 패키지와 `rosidl` 빌드가 필요해 빌드가 복잡해진다.

| 이름 | 타입 | 내용 |
| --- | --- | --- |
| `/inspection/sample` | `Float32MultiArray` | `[t_s, disp_mm, force_n]` |
| `/inspection/state` | `String` (JSON) | idle · picking · pressing · judging … |
| `/inspection/result` | `String` (JSON) | 3지표 + 판정 + 관리한계 |
| `/inspection/start` · `/stop` | `std_srvs/Trigger` | 시작 · 정지 |

**변위 원점은 노드가 잡는다.** 접촉 감지 지점의 TCP Z 를 0 으로 삼아 `disp_mm` 을
계산해 내보낸다. 웹이 원점을 계산하면 재검·재시작 때 어긋난다.

## 힘 데이터는 rt_topic 으로 받는다

`get_tool_force()` 서비스를 폴링하면 왕복 지연 때문에 곡선이 끊긴다.
컨트롤러가 실시간 토픽을 발행할 수 있다 — **기본값은 꺼져 있다.**

```yaml
# dsr_controller2 파라미터
use_rt_topic_pub: true
rt_timer_ms: 10                 # 100 Hz
rt_topic_keys: ['external_tcp_force', 'actual_tcp_position']
```

```
/dsr01/dsr_controller2/rt_topic/external_tcp_force    [fx,fy,fz,tx,ty,tz]
/dsr01/dsr_controller2/rt_topic/actual_tcp_position   [x,y,z,rx,ry,rz]
```

> **미검증.** `dsr_controller2.cpp` 소스에서 확인한 것이고 실기에서 돌려본 적이 없다.
> `session_check.sh check` 로 실제 발행 주기부터 재야 한다.

## 08/21 세션 — 로봇 한 번 점유로 세 가지

`session_check` 는 **로봇을 움직이지 않는다.** 측정만 한다.

```bash
./scripts/session_check.sh check              # rt_topic 살아 있나, 몇 Hz 인가
./scripts/session_check.sh resolution 20      # 정지 상태 잡음 = 실질 분해능
./scripts/session_check.sh capture 30         # 곡선을 CSV 로 (주말 작업 원본)
```

`resolution` 사용법 — 툴에 아무것도 안 단 상태로 한 번, 알고 있는 무게
(500 g = 4.90 N)를 매달고 한 번. 두 평균의 차이가 실제 하중과 맞으면 측정을
신뢰할 수 있다. 출력되는 `3σ` 가 **잡음과 구분되지 않는 힘의 크기**이며,
이 값을 `metrics.MIN_SD_N` 에 넣으면 "센서가 구분 못 하는 차이는 판정하지 않는다"
가 수치로 보장된다.

## 로봇 없이 개발하기

```bash
./scripts/run_replay.sh                   # 합성 곡선을 토픽으로
./scripts/run_replay.sh /tmp/capture.csv  # 실측 곡선으로
```

발표 백업이기도 하다. 당일 로봇이 안 돼도 화면 시연은 그대로 된다.

## 테스트

로봇도 ROS 도 필요 없다.

```bash
cd ws_cobot1/src/syringe_inspection && python3 -m pytest test/ -q
```

제안서 §7 의 불량 유형별 예상 반응을 그대로 검사한다 — 코팅 부족은 ①②가 같이
오르고, 가스켓 이물은 ③만 오른다.
