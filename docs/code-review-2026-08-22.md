# 전체 코드 리뷰 — 2026-08-22

저장소 전체(백엔드 · 프론트엔드 · ROS 패키지 · 스크립트 · 테스트 · 문서)를
11개 관점으로 나눠 리뷰한 결과입니다. 기준은 `main` @ `5304164`.

**어떻게 리뷰했나** — 영역별 리뷰에서 나온 발견 **114건**을 그대로 싣지 않고,
발견마다 별도의 검증 단계에서 *"이 주장을 반박해보라"* 는 방식으로 코드를
다시 열어 교차 확인했습니다. **100건이 검증을 통과**했고, 1건은 반박되어
버렸으며(부록 참고), 문서 영역 13건은 검증 단계가 중간에 끊겨 아래에서
`※` 로 표시했습니다 (그중 제일 큰 1건은 손으로 재검증 완료).

**읽는 법** — [docs/README.md](README.md)의 to-문서 관례 그대로입니다:

- 🔴 **실기 전에 반드시** — 기능이 깨지거나 안전 문제. 다음 로봇 세션 전에.
- 🟡 **조건부 문제** — 특정 상황에서만 터지지만 그 상황이 현실적인 것.
- 🟢 **개선하면 좋은 것** — 급하지 않음. 손이 갈 때.
- 📎 **참고** — 답변·조치 불필요.

항목마다 **어디서 어떻게 확인했는지**를 남겼습니다. 틀렸을 수 있으니
믿지 말고 확인 경로를 따라가 보세요. 답변은 해당 항목 아래
`> 💬 **이름 날짜**: ...` 인용 블록으로.

> ## 처리 현황 — 08/25 기준
>
> **🔴 10건 전부 처리했습니다.** 제목에 `[해결]` 을 붙이고 항목마다 무엇을
> 어떻게 고쳤는지, 어떻게 확인하는지를 아래에 답으로 달았습니다. 규칙대로
> 항목 자체는 지우지 않습니다 — 왜 그렇게 결론 났는지가 남아야 합니다.
>
> 🟡 34건과 🟢 44건은 그대로입니다. 다만 §2.6 의 `run_web.sh:17`
> (`.env` 가 소싱에 반영 안 됨)만 §1.6 과 뿌리가 같아 같이 고쳤습니다.
> 🟡 §2.3 의 관리한계 미주입과 §2.5 의 외력 신선도는 **PR #21** 이
> `m0609_syringe_inspection` 쪽에서 다루고 있습니다.
>
> 이 문서의 기준 커밋은 `5304164` 그대로입니다. 그 뒤 `main` 에
> `m0609_syringe_inspection` 패키지(PR #10)와 `get_tool_force` 방식
> 외력 측정(PR #18)이 들어왔지만, 위 10건은 전부 08/25 `main` 에서
> **여전히 재현되는 것을 확인한 뒤** 고쳤습니다.

---

## 0. 한눈에 보기

**전체 인상부터**: 이 코드베이스는 부트캠프 수준을 상당히 넘어서 있습니다.
`contract.py` 단일 진실 원천, ROS 없이 도는 테스트 계층, 08/21 실기 사고를
회귀 테스트와 가드로 되먹임한 흔적, 설계 이유를 남긴 주석이 일관되게
유지되고 있습니다 (§6에 따로 정리). 아래 발견들은 그 위에 남은 구멍이지,
구조를 다시 짜야 한다는 얘기가 아닙니다.

| 심각도 | 건수 | 비고 |
| --- | --- | --- |
| 🔴 high | **10** | ✅ **10건 처리 완료 (08/25)** — 실기 검사 경로 2 + 텔레옵 2 + 안전 경로 3 + 스크립트 1 + 보안 1 + 문서발 1 |
| 🟡 medium | **34** | 영역별로 §2에 정리 |
| 🟢 low | **44** | §3 표 |
| 제안 | **6** | 버그 아님. §4 |
| 문서 불일치 | **12** | §5 (🔴 1건은 §1로 승격) |

**패턴이 하나 보입니다.** 발견의 절반 이상이 같은 뿌리입니다 —
**"정상 구성에서는 완벽한데, 구성이 어긋나면 가드가 소리 없이 사라진다."**
힘 스트림이 끊기면 접촉 가드가 조용히 무력화되고, 소싱을 잊으면 estop이
합성 모드에서 헛돌고, 타입이 틀리면 구독이 조용히 0을 읽습니다. 팀이 이미
`session_check` 로 이 부류와 싸워온 만큼, "데이터가 **없을 때** 어떻게
되나"를 기본 질문으로 삼으면 이런 부류가 한 번에 줄어듭니다.

**실기 세션 전 처리 순서 (추천)** — ~~취소선~~ 대신 ✅ 로 표시합니다:

1. ✅ §1.1 — inspection_node rt_topic 타입 (없으면 실기 검사가 아예 안 됨)
2. ✅ §1.2 — find_contact 스테일 캐시 + 영점 (2번째 검사부터 판정 전체가 오염)
3. ✅ §1.5 — 스크립트 2개 `set -u` (현장에서 진단 도구가 안 켜짐)
4. ✅ §1.3 + §1.4 — 텔레옵 프론트 결함 2건 (실기 텔레옵 쓸 거면)
5. ✅ §1.6~1.8 — 안전 경로 3건 (estop·순응 해제·접촉 가드)
6. ✅ §1.9 — 0.0.0.0 바인딩 (5분 컷)

**대신 실기에서 확인해야 할 것이 남습니다.** 고친 것 중 로봇 없이 확인이
불가능한 것들입니다:

- §1.1 — 실기에서 `_force_z` 가 실제로 갱신되는지 (타입이 맞아야 붙습니다)
- §1.2 — 영점이 잡히는지(`영점 Fz = …` 로그), 두 번째 검사의 접촉 Z 가
  첫 번째와 독립인지
- §1.7 — 실습 중 Ctrl+C 후 순응·힘 제어가 실제로 꺼져 있는지 (펜던트 확인)
- §1.8 — 브링업이 외력을 주는 구성인지. 안 주면 텔레옵이 시작을 거부합니다
  (그때는 `TELEOP_REQUIRE_FORCE=0` 이지만, 접촉 가드가 사라집니다)

---

## 1. 🔴 실기 전에 반드시

### 1.1 [해결] inspection_node 가 rt_topic 을 여전히 Float32 로 구독 — 실기에서 힘·위치 수신 불가

`ws_cobot1/src/syringe_inspection/syringe_inspection/inspection_node.py:84-89`

이건 좀 아픈 발견입니다. [to-한현준.md](to-한현준.md) §1 에서 현준님 브랜치의
Float32/Float64 문제를 그렇게 자세히 지적해놓고, **정작 main 의
inspection_node 도 똑같이 Float32 로 구독하고 있습니다.** 커밋 `4b4f32b`
(rt_topic 이름·타입 정정)가 `ros_bridge.py` 와 `session_check.py` 는
고쳤는데 이 파일만 빠뜨렸습니다.

```python
# inspection_node.py:84 — 현재
self.create_subscription(
    Float32MultiArray, contract.rt_topic(contract.RT_FORCE, self.robot_id), ...)
# contract.py:56 은 RT_MSG_TYPE = "std_msgs/msg/Float64MultiArray" 라고 명시
```

**무슨 일이 나나**: ROS 2 는 타입이 다르면 구독을 조용히 안 붙입니다.
에러도 경고도 없이 `_force_z`/`_pos_z` 가 영원히 `None` 에 머물고,
`dry_run:=false` 실기에서 `find_contact()` 가 매번 15초 타임아웃으로
실패합니다. dry_run 과 replay 는 이 경로를 안 타서 지금까지 안 보였습니다.

**재발도 막혀 있지 않습니다**: `backend/tests/test_stream.py` 의
rt_topic 회귀 테스트가 검사하는 파일 목록에 ros_bridge 와 session_check 만
있고 inspection_node 가 빠져 있습니다.

**처방**: `Float64MultiArray` 로 바꾸고 (to-한현준.md §1 의 "고치는 법"
예시가 그대로 적용됨), `test_stream.py` 의 검사 파일 목록에
`inspection_node.py` 를 추가. 근본적으로는 `session_check._resolve` 처럼
타입을 그래프에서 찾는 헬퍼를 `contract.py` 에 두고 두 노드가 같이 쓰는 것.

**확인 경로**: virtual 브링업 + `ros2 run syringe_inspection session_check
--ros-args -p mode:=check` → 타입이 Float64 로 찍히는 것 확인 후,
inspection_node 를 dry_run:=false 로 띄워 `_force_z` 갱신 여부 로그 확인.


> 💬 **Claude 08/25**: 고쳤습니다 (`inspection_node.py:86-95`). 타입 이름을
> 다시 적지 않고 `contract.RT_MSG_TYPE` 으로 클래스를 고르게 했습니다 —
> 계약이 바뀌면 노드가 따라갑니다. 모르는 타입이면 import 시점에 KeyError 로
> 시끄럽게 죽습니다(조용히 못 받는 것보다 낫습니다). 회귀 테스트는
> `backend/tests/test_stream.py` 의 rt_topic 항목에 inspection_node 를
> 추가했습니다. **확인**: `cd backend && python3 -m pytest tests -q`.

### 1.2 [해결] find_contact 가 이전 사이클의 낡은 값으로 접촉을 오검출 + 영점(Tare) 없음

`inspection_node.py:199` (스테일 캐시), `:203` (영점)

두 문제가 같은 루프에 있어 같이 고치는 게 좋습니다.

**① 스테일 캐시**: `find_contact` 루프가 `rclpy.spin_once` 를 돌리기 **전에**
`abs(self._force_z) >= CONTACT_N` 을 먼저 검사하는데, `_force_z`/`_pos_z`
캐시는 사이클 사이에 초기화되지 않습니다. 첫 검사의 가압 종료 시점 힘
(글라이드 ~8N)이 남아 있으면, **두 번째 검사의 find_contact 첫 반복에서
낡은 8N > 1.5N 으로 즉시 접촉이 선언**되고, 접촉 Z 원점도 이전 가압 종료
위치가 됩니다. 이후 곡선의 변위축 전체가 틀어져 판정이 무의미해집니다.

**② 영점 없음**: `contract.py` 는 `delta_fz_n` 을 "하강 직전 영점 대비
|ΔFz|" 로 정의하는데, 노드는 영점을 잡지 않고 원시 `abs(self._force_z)` 를
그대로 비교·발행합니다. 툴 하중·센서 바이어스가 1.5N 근처면 하강 전에
오검출, 음의 바이어스면 감지 지연. `force_publisher_logger` 와 웹 게이지는
전부 Tare 기준인데 본체 노드만 다릅니다.

**처방**: `find_contact` 진입 시 `self._force_z = self._pos_z = None` 으로
비우고, 루프를 spin → 검사 순서로 바꾸고, 하강 시작 직전 몇 샘플 평균을
`fz0` 로 잡아 `abs(fz - fz0) >= CONTACT_N` 으로 판정. 셋 다 같은 자리 수정.

📎 참고로 `press_and_record` 에도 관련 결함이 하나 더 있습니다: rt 수신이
없으면 `continue` 가 타임아웃 검사를 건너뛰어 무한 루프가 됩니다 (§3 표의
`:239`). 이 루프를 손볼 때 같이 처리하면 됩니다. to-한현준.md §2 에서
현준님 브랜치에 지적한 "탈출구 하나뿐인 루프"와 정확히 같은 부류입니다.


> 💬 **Claude 08/25**: 셋 다 같은 자리에서 고쳤습니다.
> ① `_rt_clear()` 를 `find_contact()` 진입에서 부릅니다 — 사이클 사이에 캐시가
> 남지 않습니다. ② 루프를 **spin → 검사** 순서로 뒤집었습니다. ③ `_tare()` 가
> 하강 직전 10샘플(최대 1초)을 평균해 `_fz0` 로 잡고, 판정은 `delta_fz()`
> = `|Fz − fz0|` 로 합니다. `press_and_record` 의 곡선 힘도 같은 기준으로
> 바꿨습니다 — 안 바꾸면 화면 게이지와 곡선의 축이 서로 다릅니다.
> 덧붙여 📎 로 적어주신 `press_and_record` 의 탈출구 없는 `continue` 도
> 같이 막았습니다(타임아웃 검사를 건너뛰지 않습니다).
> rt 가 아예 안 오면 15초를 기다리지 않고 3초 만에 **하강 자체를 거부**하고,
> 무엇을 확인해야 하는지(토픽 이름·타입·session_check)를 로그로 찍습니다.
> **확인**: virtual 브링업 + `dry_run:=false` 로 띄워 `영점 Fz = …` 로그가
> 찍히는지, 그 다음 접촉 로그가 `ΔFz` 로 나오는지 보세요.

### 1.3 [해결] 텔레옵: 시작 응답 대기 중 mouseup 유실 — 버튼을 뗐는데 세션이 켜짐

`frontend/public/app.js:843-855`

`tpStart` 는 `await postJSON("/api/robot/teleop/start")` 응답이 온 **뒤에야**
`tpDrag = true` 를 세웁니다. 응답 대기 중(tailnet 경유면 수백 ms)에 버튼을
떼면, mouseup 핸들러의 `tpEnd` 는 `if (!tpDrag) return` 으로 무시하고 —
그 다음 응답이 도착하며 세션이 켜집니다. 이후 **버튼을 누르지 않아도**
패드 위 mousemove 가 목표를 갱신해 실제 로봇이 마우스를 따라오고, 200ms
하트비트가 서버 데드맨(0.6초)을 계속 리셋해 자동 정지도 안 걸립니다.
"짧게 클릭했다 뗌"이라는 아주 현실적인 조작으로 재현됩니다.

**처방**: 시작 요청 in-flight 플래그를 두고, await 후 그 사이 mouseup 이
있었는지(또는 `e.buttons` 로 버튼이 아직 눌려 있는지) 확인 — 아니면 즉시
`/api/robot/teleop/stop` 을 보내고 드래그를 시작하지 않기. 같은 대기 구간의
재클릭으로 `tpBeat` 인터벌이 이중 생성되는 누수도 이 플래그로 같이 막힙니다.


> 💬 **Claude 08/25**: `tpPressed`(버튼이 지금 눌려 있는가)와
> `tpStarting`(시작 응답 대기 중)을 두었습니다 (`app.js:651`, `:849`).
> 응답이 온 뒤 `tpPressed` 가 false 면 세션을 켜지 않고 곧바로
> `/api/robot/teleop/stop` 을 보냅니다. `tpStarting` 이 대기 중 재클릭을
> 막아 `tpBeat` 이중 생성 누수도 같이 닫힙니다.
> **확인**: 패드를 아주 짧게 클릭했다 떼면 "짧은 클릭 — 세션을 켜지
> 않았습니다" 가 뜨고, 그 뒤 마우스를 움직여도 로봇이 따라오지 않습니다.

### 1.4 [해결] 텔레옵: mousemove 가 휠로 지정한 Z 목표를 지움 — 로봇이 제멋대로 원래 높이로 복귀

`frontend/public/app.js:894` (원인은 `tpEvtMm`, `:681-687`)

`tpEvtMm` 은 `[x, y]` **2요소**를 반환하는데 mousemove 는
`tpTarget = tpEvtMm(e)` 로 배열을 통째로 교체합니다. 휠로 넣어둔
`tpTarget[2]` 가 사라지고, `tpSend` 의 `dz: tpTarget[2]` 는 undefined 라
JSON 에서 키가 빠져 서버는 `dz=0` 을 받습니다. 즉 **휠로 Z 를 올리거나
내려둔 직후 마우스를 조금만 움직여도 체이스가 Z 를 세션 원점으로 되돌리는
의도치 않은 모션**이 나갑니다. 장애물을 넘으려 +Z 로 들어 올렸다면 로봇이
도로 내려갑니다. 드래그 중 `tpZBar` 가 `undefined.toFixed(1)` 로
TypeError 를 던지는 문제도 같은 원인입니다.

**처방**: mousemove 에서
`const [x, y] = tpEvtMm(e); tpTarget = [x, y, tpTarget[2] || 0];` 로 Z 보존.


> 💬 **Claude 08/25**: `const [x, y] = tpEvtMm(e); tpTarget = [x, y, tpTarget[2] || 0];`
> 로 Z 를 보존합니다 (`app.js:898`). `tpSend` 의 `dz` 도 `|| 0` 로 막아
> 키가 통째로 빠지는 경우가 없습니다. `tpZBar` 의 TypeError 도 같이 사라집니다.
> **확인**: 휠로 +Z 로 들어 올린 뒤 마우스를 조금 움직여 보세요 — Z 눈금이
> 유지되어야 합니다.

### 1.5 [해결] run_replay.sh · session_check.sh 가 `set -u` 때문에 첫 소싱에서 죽음

`scripts/run_replay.sh:8`, `scripts/session_check.sh:9`

두 스크립트 모두 `set -euo pipefail` 을 켠 채 `source install/setup.bash` 를
실행합니다. colcon 이 만드는 setup.bash 는 `COLCON_TRACE` 등 미정의 변수를
참조하므로 `set -u` 아래에서 "unbound variable" 로 즉사합니다.
**run_web.sh:14 에는 이걸 겪고 `set +u` 로 감싼 주석까지 있는데**, 나중에
만든 두 스크립트에는 빠졌습니다. 로봇 세션 현장에서 진단 도구
(`session_check.sh`)가 첫 실행부터 실패하는 상황입니다.

**처방**: run_web.sh 와 동일하게 소싱 구간을 `set +u` / `set -u` 로 감싸기.
`install/setup.bash` 없으면 "colcon build 먼저" 안내도 한 줄.
셋이 공유하는 소싱 헬퍼로 빼면 재발이 막힙니다.

**확인 경로**: `bash -c 'set -u; source ws_cobot1/install/setup.bash'` 한 줄로 재현 가능.


> 💬 **Claude 08/25**: 세 스크립트가 공유하는 `scripts/ros_source.sh` 를
> 만들었습니다. `ros_source` 는 `set -u` 를 저장·복원하며 있는 것만 소싱하고,
> `ros_source_required` 는 없으면 "colcon build 먼저" 를 안내하고 종료합니다.
> run_web.sh 도 자기 사본 대신 이 헬퍼를 씁니다(재발 방지).
> **확인**: `cd backend && python3 -m pytest tests/test_safety.py -q`
> — 미정의 변수를 참조하는 가짜 setup.bash 를 실제로 소싱해 봅니다.

### 1.6 [해결] 백엔드가 합성(synthetic) 모드로 떨어져도 실기 기동은 되는데 estop 은 헛돎

`backend/app/main.py:391`, `backend/app/source.py:143`

`make_source()` 는 rclpy 임포트 실패 시 조용히 합성 소스로 폴백합니다.
그런데 수퍼바이저는 소스 모드와 무관하게 동작하므로, **이 상태에서도
웹에서 real 브링업과 실습 프로그램(실제 모션)을 띄울 수 있습니다.** 문제는:

- 검사-중 잠금·`_robot_danger()` 가드가 전부 `mode == "ros"` 조건이라 조용히 사라지고,
- **`/api/estop` 이 `SyntheticSource.estop()` 을 불러 "합성 모드 — 스트림
  정지 (로봇 없음)" 만 반환** — `move_stop` 이 컨트롤러로 안 나갑니다.
  tmux C-c 로 실습을 끊어도 이미 나간 모션은 끝까지 진행됩니다.

소싱 실수 하나로 긴급정지가 소리 없이 무력화되는, 08/21 사고의 사촌입니다.

**처방**: `mode != "ros"` 면 practice/real 브링업 기동을 거부(또는 428 로
"백엔드가 ROS 미연결 — 소프트웨어 긴급정지 불가" 명시 확인), estop 응답에서
move_stop 미발송을 `ok=False` 로 구분. 브링업이 떠 있는데 소스가 합성이면
화면에 경고 승격.


> 💬 **Claude 08/25**: 두 방향으로 막았습니다.
> ① `SyntheticSource.estop()` 이 이제 **ok=False** 와 "로봇에 정지 명령이
> 나가지 않았습니다 — 물리 E-Stop 을 누르세요" 를 돌려줍니다. 화면도 성공과
> 다른 문구(⚠)로 보여줍니다 (`app.js:doEstop`).
> ② `_no_software_estop()` 을 두고, **실제로 팔이 움직이는 기동**
> (real 브링업, 또는 real 브링업 위의 실습)만 428 로 거부합니다 —
> virtual 브링업과 그 위의 실습은 그대로 됩니다. 원인(`ros_error`)을 메시지에
> 같이 실어서 "왜 안 되는지" 를 화면에서 바로 봅니다.
> 근본 원인 쪽도 하나 막았습니다: `run_web.sh` 가 이제 소싱 **전에**
> `backend/.env` 를 읽습니다 (§2.6 의 `run_web.sh:17` — `.env` 에만
> `WS_DSR_SETUP` 을 적어둔 사람이 조용히 합성으로 떨어지던 경로).

### 1.7 [해결] dsr_task 계열: 순응·힘 제어 해제가 try/finally 로 보호되지 않음 — Ctrl+C 하면 10N 압입이 지속

`ws_cobot1/src/m0609_picknplace/m0609_picknplace/dsr_task.py:551-614` (detacting, pick, place 공통)

`detacting()` 은 순응 제어 + `set_desired_force(10N)` 를 켠 뒤 **함수 맨
끝에서만** 해제합니다. 대기 루프(`d.wait`) 중 KeyboardInterrupt 나 서비스
예외가 나면 해제가 통째로 건너뛰어져, 로봇이 **10N 으로 기어를 계속 누르는
상태 + TOOL 좌표계**로 남습니다. 그런데 Ctrl+C 는 이 프로그램의 공식 정지
수단이고(`ask_speed_percent` 안내문), **웹의 실습 정지·estop 도 tmux 로
C-c 를 보냅니다** — "웹에서 실습 정지"라는 정상 경로가 곧 이 사고 경로입니다.
`pick()`/`place()` 의 순응 구간, 세 실습 노드의 `main` (KeyboardInterrupt 만
잡고 복구 없음, `picknplace.py:92` 등)도 같은 무방비입니다.
inspection_node 는 같은 교훈(SAF-04)을 finally 로 지키는데 이 패키지만 빠졌습니다.

**처방**: `detacting()`·`pick()`·`place()` 의 힘/순응 구간을 try/finally 로
감싸 `release_force → release_compliance_ctrl → set_ref_coord(DR_BASE)` 를
best-effort 로 보장하고, 세 노드의 `main` finally 에도
`force_publisher_logger` 처럼 해제 시도를 추가. 그리퍼는 물건을 문 채
낙하시키지 않도록 자동 release 대신 경고 로그만.


> 💬 **Claude 08/25**: `RobotOps.release_ctrl(force=True)` 을 만들고
> `detacting()` · `pick()` · `place()` 의 힘·순응 구간을 전부 try/finally 로
> 감쌌습니다. 세 실습 노드의 `main` finally 에도 `ops.release_ctrl()` 을
> 넣었습니다. 해제는 best-effort 라 하나가 실패해도 나머지를 시도하고,
> 여기서 예외를 올려 원래 예외(KeyboardInterrupt)를 덮지 않습니다.
> 말씀대로 **그리퍼는 건드리지 않습니다** — 물건을 문 채 열면 떨어뜨립니다.
> **확인**: 실습 중 Ctrl+C 후 펜던트에서 순응/힘 제어가 꺼져 있고 기준
> 좌표계가 BASE 인지. 로그에 해제 실패가 있으면 그 줄이 남습니다.

### 1.8 [해결] 텔레옵 접촉 가드(8N)가 힘 데이터가 없거나 얼어붙으면 조용히 무력화

`backend/app/ros_bridge.py:633` (`_teleop_abort_reason`)

접촉 정지는 `if f and abs(f.get("delta_fz_n")...) >= 8N` 인데 —
`latest_force` 가 None 이면 조건이 그냥 거짓이 되어 **가드 없이 텔레옵이
계속됩니다.** 관절 각도는 "수신 끊김 = 정지 사유"로 다루면서, 힘은 시작
조건도 신선도 검사도 없습니다(`latest_force` 에 타임스탬프 자체가 없음).
세션 중 힘 원천이 죽으면 마지막 값이 영원히 남아 접촉을 절대 못 잡습니다.
주석 스스로 "이 가드가 없으면 웹에서 지그를 부술 수 있다"고 적어둔 그
유일한 방어선입니다.

**처방**: force 페이로드에 수신 시각을 같이 저장하고, 관절 가드처럼 "힘
수신 없음/1초 이상 끊김"을 정지 사유에 추가. `teleop_start` 도 신선한 힘
값이 없으면 시작 거부(최소한 Z 이동만이라도 차단).

📎 같은 급소가 `force_publisher_logger.py:410` 의 하강 감시에도 있습니다
(§2.5 ZOH 항목) — 두 곳 다 "타임스탬프 없는 캐시로 안전 판단"이 뿌리입니다.


> 💬 **Claude 08/25**: 외력에 수신 시각을 붙였습니다
> (`source.py: latest_force_at`). `force_stale_reason()` 이 "외력 수신 없음 /
> 끊김"(기본 1.0초)을 판단하고, **시작(`teleop_start`)과 세션 중
> (`_teleop_abort_reason`) 두 곳 모두**에서 봅니다 — 관절 각도와 같은 취급입니다.
> 브링업이 외력을 아예 안 주는 구성을 위해 `TELEOP_REQUIRE_FORCE=0` 탈출구를
> 뒀지만, 끄면 접촉 가드가 사라진다는 것을 `.env.example` 에 적어뒀습니다.
> 📎 로 적어주신 `force_publisher_logger.py:410` 의 같은 뿌리는 아직입니다
> (🟡 §2.5 — m0609 쪽 `force_logger.py` 는 PR #21 에서 처리 중).

### 1.9 [해결] 인증 없는 로봇 제어 API 가 0.0.0.0 에 바인딩 — Tailscale 전제가 성립 안 함

`scripts/run_web.sh:42` (`--host "${HOST:-0.0.0.0}"`), `backend/.env.example:2`

백엔드는 인증이 전혀 없이 estop·jog·press·teleop·real 브링업 기동까지
노출하는데, 기본 바인딩이 0.0.0.0 이라 마스터 PC 가 물린 **로봇망
(192.168.1.x)과 공용 LAN 전부에 포트 8000 이 열립니다.** "보안 전제는
Tailscale" 이라는 운영 방침이 바인딩 수준에서 깨져 있고, 같은 LAN 의 누구든
`http://192.168.1.x:8000` 으로 로봇을 조작할 수 있습니다.

**처방**: 기본 HOST 를 `127.0.0.1` 로 낮추고, tailnet 노출은
`tailscale serve`(또는 tailnet IP 명시 바인딩)로만. `.env.example` 에 위험
주석 한 줄. 부트캠프 실습실 공용 Wi-Fi 라는 환경을 생각하면 5분 투자
가치가 충분합니다.


> 💬 **Claude 08/25**: 기본 바인딩을 **tailnet 주소**로 좁혔습니다
> (`tailscale ip -4`, 없으면 `127.0.0.1`). 127.0.0.1 로 못 박으면 팀이
> 노트북에서 붙던 경로가 끊기므로, 지금 쓰는 방식은 그대로 살리고 공용
> LAN·로봇망에서만 사라지게 한 것입니다. 전부 열어야 하면
> `HOST=0.0.0.0` 을 명시해야 하고, `.env.example` 의 `HOST=0.0.0.0` 은
> 주석 처리하며 왜 위험한지 적었습니다. `backend/README.md` 의 바인드 절도
> 고쳤습니다.
>
> **이 항목의 전제 절반은 그 사이 없어졌습니다.** `d8aa9c0` (운영자 토큰
> 인증)이 `main` 에 들어와서, "무인증 로봇 제어 API" 는 더 이상 사실이
> 아닙니다. 그래도 바인딩은 좁혔습니다 — **조회·이력·WebSocket 은 여전히
> 무인증**이라 0.0.0.0 이면 같은 LAN 의 누구나 검사 이력을 다 읽고 토큰을
> 찍어볼 수 있고, 방어를 토큰 한 겹에만 두지 않기 위해서입니다.
> **확인**: `./scripts/run_web.sh` 를 띄우면 첫 줄에 어느 주소에 붙었는지
> 찍힙니다. 다른 기기에서 `http://192.168.1.x:8000` 이 더 이상 안 열려야 합니다.

### 1.10 [해결] /api/start · /api/stop 이 이벤트 루프를 최대 6초 얼림 — 그동안 긴급 정지도 안 먹음

`backend/app/main.py:174,181`

다른 로봇 명령(estop·home·jog·press·gripper)은 전부
`await asyncio.to_thread(...)` 인데 **start/stop 두 개만** `source.start()` 를
async 핸들러에서 직접 부릅니다. ROS 모드에서 이는 `node.call()` 로 이어져
`wait_for_service(3초)` + 폴링 3초 — 검사 노드가 안 떠 있는 흔한 상황에서
**uvicorn 이벤트 루프 전체가 3~6초 얼어붙습니다.** 그동안 WebSocket 은 물론
`/api/estop` 요청 자체가 디스패치되지 못합니다. 로봇이 움직이는 중이라면
소프트웨어 비상 정지가 몇 초 막히는 셈입니다.

**처방**: 두 줄 수정 — `ok, msg = await asyncio.to_thread(source.start)`
(stop 동일). SyntheticSource 의 None 반환 처리는 기존 `or (True, ...)` 그대로.


> 💬 **Claude 08/25**: 두 핸들러 모두 `await asyncio.to_thread(...)` 로
> 바꿨습니다. 없는 경우(`hasattr`)는 먼저 503 으로 빠지게 해서 표현식이
> 읽기 쉬워졌습니다. 회귀는 `test_safety.py` 가 `main.py` 에서
> `source.start()` 직접 호출이 되살아나는지 봅니다.

---

## 2. 🟡 조건부 문제 — 영역별

각 항목: **무엇이** → 처방. 상세 근거가 필요하면 파일:줄로 코드를 여세요.

### 2.1 백엔드 웹 계층 (main.py · store.py · supervisor.py)

- **`main.py:429` — 정지 가드가 bringup 에만 있고 inspection_node 에는 없음.**
  검사 BUSY 중에도 `node` 는 무경고 C-c → 8초 후 kill 로 끊김. "모션의
  근원을 먼저 세운다"는 원칙과 어긋남. → 가드를 `name in ("bringup", "node")`
  로 확장.
- **`main.py:437` — 브링업 정지 가드에 텔레옵·단발 모션(home/jog/press) 누락.**
  텔레옵 중에 다른 사람이 force 없이 브링업을 끊을 수 있음 — 08/21 사고
  (하트비트 유실 → 누르던 힘 그대로 동결)와 같은 경로. → reason 판정에
  `teleop["active"]` 와 모션 락 보유 여부 추가.
- **`main.py:172` — /api/start 가 데모·텔레옵과의 동시 실행을 안 막음.**
  데모 8초 중 검사를 시작하면 두 주체가 같은 컨트롤러에 동시에 명령 — 08/21
  의 "큐에 끼어 나오는" 유형. → start 에서 demo/teleop/모션락 확인 후 409.
- **`store.py:164` — rebuild_limits 가 검증 전에 기존 기준선을 전부 지움.**
  잘못된 ids 로 한 번 부르면 사람이 골라둔 기준선이 영구 유실. → 검증·
  build_limits 성공 후에 갱신 commit (또는 단일 트랜잭션 + rollback).
- **`main.py:116 등` — SQLite 접근(잠금·commit·zlib 해제)이 이벤트 루프 위에서 실행.**
  수퍼바이저는 다 to_thread 로 넘기면서 DB 만 예외. 15Hz 텔레옵 처리에
  지터. → Store 호출을 `asyncio.to_thread` 로 (락이 이미 있어 안전).
- **`supervisor.py:88` — 웹에서 켜는 inspection_node 가 항상 dry_run=True.**
  real 브링업 위에서 가짜 곡선이 실기처럼 흘러 "실기 검사 중" 착각 유발,
  반대로 실기 검사 스위치는 웹에 없음. → node 에도 modes("dry"/"real") 도입,
  real 은 confirm + `-p dry_run:=false`, 카드에 dry_run 표시.

### 2.2 ROS 브리지 (ros_bridge.py)

- **`:201` + `:467` — 세 힘 원천(WrenchStamped·rt_topic·서비스 폴링)을 좌표계
  구분 없이 하나의 영점으로 혼합.** 폴링은 ref 미지정(=DR_BASE), 로거의
  WrenchStamped 는 DR_TOOL — 툴이 아래를 볼 때 부호가 반대라 원천이 교차하는
  순간 ΔFz 가 2|Fz| 만큼 튐 → 가짜 접촉 정지 or 영점 오염. → 폴링 요청에
  `ref=DR_TOOL` 명시 + emit_force 를 원천별 영점으로 분리(또는 우선순위제).
- **`:286` — executor.spin 스레드에 예외 방호가 없음.** 콜백 예외 한 번
  (깨진 JSON 등)이면 spin 스레드가 죽고 **모든 ROS 스트림이 조용히 정지** —
  "연결됨인데 값이 안 바뀐다"의 재발 경로. → spin_once 루프 + try/except,
  스레드 사망을 `/api/status` 의 ros_error 로 노출.
- **`:611` — 텔레옵 세션에 소유자 개념이 없음.** 두 명이 동시에 조작하면
  latest-wins 로 목표가 교차하고, A 의 탭이 닫혀도 B 의 하트비트가 데드맨을
  리셋. → teleop_start 응답에 세션 토큰, target/stop 에 토큰 요구.
- **`:561` — 웹 press 가 순응 제어·힘 감시 없이 위치 제어로 5mm 압입.**
  이미 접촉한 상태에서 누르면 힘이 보호정지 한계까지 상승(지그·주사기 파손
  위험). → press 전후 |ΔFz| 확인 + 초과 시 move_stop, 장기적으로는 검사
  노드 쪽(순응 하) 서비스로 이관.

### 2.3 검사 노드 (syringe_inspection)

- **`inspection_node.py:281` — 관리한계를 주입할 경로가 없어 실검사 verdict 는
  항상 "ok".** `self.limits` 는 None 에서 재할당되지 않음 — **미판정품이
  OK 로 발행·저장**됨. DB 의 verdict 만 보면 구분 불가. → limits 주입 경로
  (파라미터/서비스)를 만들고, 그 전까지 VERDICTS 에 "pending" 추가해 미판정을
  OK 와 구분.
- **`inspection_node.py:146` — /inspection/stop 이 플래그만 세우고 모션 정지
  API 를 안 부름.** 티칭(amovel)을 채우면 abort 로 루프는 빠져나와도
  컨트롤러의 하강은 계속됨 + finally 가 그 와중에 순응을 풀어 고강성
  하강이 됨. → 티칭 채우기 **전에** abort 경로에 `stop(DR_SSTOP)` 구조부터
  확정.
- **`session_check.py:243` — capture CSV 의 변위 원점이 접촉점이 아니라 수집
  시작 위치.** 이 CSV 를 replay 하면 break-loose 창(0~2mm)이 자유 이동
  구간에 걸려 지표가 물리적으로 어긋남. → 힘이 CONTACT_N 을 처음 넘는
  샘플의 z 로 원점 재계산(또는 meta 에 origin 기록 + replay 쪽 시프트 옵션).

### 2.4 프론트엔드 (app.js)

- **`:225` — 리뷰 → 실시간 복귀 시 관리한계·판정 패널이 복원 안 됨.**
  과거 검사의 한계 밴드·판정이 실시간 화면에 남음. → goLive 에서
  /api/status 로 복원(또는 실시간용 limits 분리).
- **`:243` — 재연결이 onclose 에만 의존 — half-open 소켓 감지 불가.**
  Wi-Fi 단절·경로 변경 시 "연결됨"인 채 화면 동결(과거 사고와 같은 부류).
  → 무수신 워치독(예: 5초 메시지 없으면 ws.close() 로 강제 재연결).
  서버가 0.5초마다 telemetry 를 밀어주므로 신호는 이미 있음.

### 2.5 모션·로거 패키지 (m0609_force_log_test · m0609_picknplace)

- **`force_publisher_logger.py:410` — 하강 감시가 타임스탬프 없는 힘 캐시(ZOH)
  로 판단.** 하강 중 서비스가 죽으면 |ΔFz| 가 얼어붙어 30N 가드가 영영 발화
  안 함 — 목표 깊이까지 그대로 하강. `_have_force` 도 한 번 True 면 계속
  True 라 다음 Run 의 Tare 도 낡은 값으로 통과. → 갱신 시각 저장 + 0.3~0.5초
  이상 오래되면 측정 실패로 보고 move_stop. (§1.8 과 같은 뿌리)
- **`force_publisher_logger.py:455` — 예외·Ctrl+C 경로에서 amovel 을 안 세우고
  순응만 해제.** 조작자가 위험을 보고 Ctrl+C 누르는 그 상황에서 고강성
  하강이 계속됨. → finally 첫 줄에서 무조건 `call_move_stop` 후 순응 해제.
- **`force_publisher_logger.py:294` — CSV 닫기와 100Hz 기록 스레드의 경합.**
  체크와 writerow 사이에 close 가 끼면 스레드가 죽고, 이후 접촉 감지 자체가
  무력화(위 ZOH 와 결합 시). → CSV 쓰기/close 를 같은 락으로, 루프 본문
  try/except 로 스레드 생존 보장, shutdown 은 join 후 close.
- **`picknplace*.py` — main 이 KeyboardInterrupt 만 잡고 로봇 상태 복구 없음.**
  §1.7 처방에 포함.

### 2.6 스크립트 · 인프라

- **`backup_db.sh:50` — push 실패 후 미푸시 커밋이 "변경 없음" 조기 종료에
  가려짐.** DB 가 다시 바뀔 때까지 백업이 원격에 영영 안 올라가는데 로그는
  성공. → 변경 없음 분기에서도 `git rev-list --count origin/..HEAD` 가 0 이
  아니면 push 재시도.
- **`backup_db.sh:48` — pull 실패 전면 무음(`2>/dev/null || true`) + 재시도
  루프에 fetch 없음.** 원격과 분기하면 매일 조용히 실패 반복. → 실패 로그 +
  ff 불가 시 `fetch && reset --hard origin/브랜치` 복구 경로.
- **`rokey-db-backup.service` — 부팅 캐치업(Persistent=true)이 네트워크 준비
  전에 돌아 실패.** push 재시도가 총 ~30초뿐. → 스크립트에서 `git ls-remote`
  성공까지 수 분 대기(user 유닛엔 network-online.target 이 없음).
- **`run_web.sh:17` — backend/.env 의 WS_DSR_SETUP 이 소싱에 반영 안 됨.**
  .env 는 서버 기동 후에야 로드됨 — .env 에만 설정한 사람은 "조용히 합성
  모드" 사고 재현. → run_web.sh 초반에 `set -a; source backend/.env; set +a`.
- **`run_web.sh:27` — venv 가드가 uvicorn 존재만 검사.** requirements 가
  바뀌어도(numpy<2 같은 후행 추가) 기존 venv 에 영영 반영 안 됨. →
  requirements 해시 스탬프 비교 후 재설치, pip 실패 시 venv 정리.

### 2.7 보안 (Tailscale 전제 + 학습 프로젝트 기준의 현실적 위협만)

먼저 좋은 소식: SQL 은 전부 파라미터 바인딩, subprocess 는 리스트 인자 +
`shlex.quote`, 하드코딩 시크릿 없음 — **코드 위생은 양호**합니다. 문제는
접근 통제 계층입니다.

- **`main.py:61` — Origin/Host 검증 부재 + body 없는 POST.** estop·demo·
  practice start 등이 "단순 요청"이라 프리플라이트 없이 나감 — tailnet
  사용자가 악성 페이지를 열기만 해도 그 페이지가 `no-cors` POST 로 실물
  로봇을 움직일 수 있음(CSRF/DNS 리바인딩). → TrustedHostMiddleware +
  상태 변경 라우트에 커스텀 헤더(X-Requested-With) 또는 JSON 본문 필수화,
  /ws/stream 도 Origin 확인.
- **`main.py:396` — 실습(practice) 실기 구동에 서버 측 confirm·조작자 게이트가
  없음.** real 브링업은 서버가 강제하는데 practice 는 modes=() 라 게이트를
  전혀 안 탐 — 안전 체크리스트가 프론트 confirm() 에만 있어 API 로 우회됨.
  → 브링업이 real 인 동안 practice 시작에 동일 게이트 적용.
- **모션 API 전반 무인증** — §1.9 의 바인딩 축소가 1차 방어, 여력이 되면
  `.env` 고정 토큰 헤더 하나로 CSRF 까지 같이 차단됨.

### 2.8 테스트

테스트 품질 자체는 높습니다(49건 전부 통과, 실사고의 회귀화). 문제는
**가장 위험한 경로일수록 테스트가 없다**는 역설입니다.

- **`teleop_math.py:35` — `clamp_target` 이 NaN 을 +80mm 로 변환** (실행으로
  확인: min/max 의 NaN 특성). JSON 의 NaN 리터럴이 `float()` 를 통과하므로
  텔레옵 중이면 로봇이 최대범위로 체이스 — 수평 이동이라 접촉 가드에도 안
  걸림. → `math.isfinite` 검사 + NaN/inf 테스트 추가. **"서버가 자른다"는
  신뢰 경계의 실제 구멍이라 테스트 항목 중 가장 급합니다.**
- `/api/estop`·`_manual_reject`·proc_stop 잠금 — 전부 무테스트. SyntheticSource
  + TestClient + 더미 tmux 프로그램으로 rclpy 없이 검증 가능. → test_api.py 신설.
- `_teleop_abort_reason`(접촉 8N·관절 한계·수신 끊김) — rclpy 에 묶여 무테스트.
  → 판단부를 teleop_math 의 순수 함수로 추출하면 경계값 테스트 가능.
- `test_supervisor.py`·`test_teleop.py` 가 sys.path 를 이웃 파일의 부수효과에
  의존 — 단독 실행 시 ImportError (직접 실행으로 확인). → conftest.py 한 곳으로.
- `test_contact.py` 3건이 스위트 시간의 60% — `_descend` 가 rate_hz 를 무시하고
  30Hz 고정. → descend 도 rate_hz 적용 + module 스코프 fixture 공유.

---

## 3. 🟢 개선하면 좋은 것 (44건, 요약표)

급하지 않습니다. 해당 파일을 손볼 일이 있을 때 같이 처리하면 좋은 것들.

| 파일:줄 | 무엇 | 처방 한 줄 |
| --- | --- | --- |
| `supervisor.py:343` | start() 잠금 부재·subprocess 예외 미처리 → 동시 기동 시 500, 빈 세션 잔류 | Lock 직렬화 + 예외를 (False, 사유)로 |
| `main.py:51` | source.run() 태스크 예외 미관찰 — 죽으면 스트림 무음 정지 | add_done_callback 으로 로그 + ros_error 반영 |
| `main.py:246` | estop 이 실습 세션당 최대 8초 순차 대기 | estop 경로는 grace 단축 또는 백그라운드 정지 |
| `store.py:135` | 음수 limit 무제한 조회 | Query(ge=1, le=1000) 클램프 |
| `ros_bridge.py:246` | 컨트롤러 미기동 시 wait_for_service 가 모션 타임아웃(≤25초)만큼 락 점유 | 서비스 대기는 1~2초로 분리 |
| `ros_bridge.py:118` | 상태 토픽 volatile QoS — 백엔드 재시작 시 BUSY 가드 뚫림 | TRANSIENT_LOCAL 로 맞추거나 기동 시 상태 조회 |
| `ros_bridge.py:457` | dsr_msgs2 미소싱 시 폴러 3개 즉사 (설계 원칙 위반) | `if 클래스 is None: return` 조기 반환 |
| `ros_bridge.py:406` | 타임아웃 future 방치 — pending request 누적 | cancel + remove_pending_request |
| `ros_bridge.py:696` | 그리퍼 DO1/DO2 두 호출이 락 없이 인터리브 가능 | 그리퍼 전용 락 |
| `ros_bridge.py:231` | 관절 필터 실패 시 그리퍼 관절이 한계 가드에 섞임 | 매칭 0개면 발행 생략 → 신선도 검사가 자연 거부 |
| `main.py:347` | 조그 dir 누락·0 이 음(-) 방향으로 암묵 처리 | 없거나 0 이면 422 |
| `main.py:196` | robot_state 폴링 불가 시 위험 가드 무음 소실 | "상태 확인 불가" 를 화면·응답에 병기 |
| `app.js:885` | 그리퍼 연타 방지가 1.2초 고정 타이머 | busy 해제를 응답 시점으로 |
| `app.js:450` | 실습 종료 후 "실행 중" 문구 잔류 | 전이 감지해 갱신 |
| `app.js:1059` | tpRobot 폴백 [0,0] → tpZBar TypeError 가능 | [0,0,0] + `(z ?? 0)` |
| `app.js:198` | 이력 목록 innerHTML 에 label 미이스케이프 삽입 (XSS 위생) | createElement + textContent |
| `app.js:1085` | select 에 max 대입 — jog_step_max 미반영 죽은 코드 | option 제한으로 교체 또는 삭제 |
| `style.css:152` | 존재하지 않는 #tp-grip 셀렉터 (죽은 규칙) | `.grip.closed/.open` 으로 수정 |
| `app.js:254` | 샘플마다 pts 전체 재순회 | 새 점만 bounds 비교 |
| `app.js:99` | 상시 60fps rAF + 프레임당 getComputedStyle | dirty 플래그 + 색 캐시 |
| `app.js:290` | HTTPException 의 detail 이 화면에서 유실 | postJSON 에서 detail→message 정규화 |
| `app.js:501` | postJSON 타임아웃 부재 — motionBusy 잠금 미해제 가능 | AbortController 타임아웃 |
| `main.py:492` | WS 재접속 시 진행 중 곡선 앞부분 공백 | accept 직후 buffer 스냅샷 1회 전송 |
| `main.py:145` | baseline·재수립·CSV API 가 화면에 미노출 | 리뷰 화면에 버튼 3개 |
| `inspection_node.py:239` | rt 미수신 시 continue 가 타임아웃 건너뜀 → 무한 루프 | 시간 조건을 continue 앞으로 |
| `inspection_node.py:210` | 탐색 타임아웃에 stopped_by_force=False (계약상 "깊이 도달" 의미) | 계약에 timeout/reason 구분 추가 |
| `inspection_node.py:267` | release_force 쓰면서 USED_CLIENTS 사전 점검에 없음 | 목록에 추가 (또는 호출 제거) |
| `inspection_node.py:336` | setup 실패가 종료코드 0 — 수퍼바이저가 정상 종료로 인식 | 0/1 반환 |
| `inspection_node.py:62` | robot_id 파라미터가 실효 없음 (단일 원천 원칙과 충돌) | 제거 또는 불일치 시 경고 |
| `replay_node.py:156` | replay 가 contact·searching 을 발행 안 해 실검사와 화면 요소가 갈림 | 가짜 contact 1회 발행으로 동일 시퀀스 재현 |
| `test_metrics.py` | CSV 왕복(write/read) 무테스트 — 발표 백업 경로 미검증 | 왕복 회귀 테스트 추가 |
| `test_metrics.py:37` | NG "낮음"(하한) 케이스 무테스트 | 하한 아래 지표 테스트 추가 |
| `test_stream.py:122` | grep 식 트립와이어가 서식 변화에 무음 무력화 | 정규식으로 강화 |
| `test_supervisor.py:111` | 워치독 테스트의 실네트워크 의존·메타 기록 경합 | 프로브 주입 + wait_for |
| `test_supervisor.py` | 강제종료·로그 재시작·재기동 마커 경로 무테스트 | 케이스 3개 추가 |
| `test_poses.py:47` | 티칭 좌표 Z·자세 성분 무검증 (XY 만) | 물리 불변식 단언 (Z 대역, ry≈±180) |
| `force_plotter.py:65` | CSV 행 파싱 실패 시 열 길이 불일치·TypeError | 전 필드 변환 성공 시에만 append |
| `force_publisher_logger.py:527` | 시작 직후 확인 없이 로봇 이동 (STANDBY 정렬) | 이동 전 확인 게이트 |
| `force_publisher_logger.py:514` | CSV 저장이 cwd 의존 | 절대 경로 기본값 공유 |
| `force_visualizer.py:269` | 광범위 예외 삼킴 | 종료 계열만 pass, 나머지는 로그 |
| `backup_db.sh:20` | GIT_SSH_COMMAND 키 경로 인용 누락 | 경로를 따옴표로 |
| `backup_db.sh:45` | 동시 실행 잠금 부재 | flock 가드 |

---

## 4. 제안 — 버그가 아니라 "이러면 더 편해진다" (6건)

리뷰 에이전트의 제안 + 제 의견입니다. 전부 반나절 이하 작업량으로 골랐고,
전제가 코드와 맞는지는 교차 확인했습니다.

### 4.1 GitHub Actions CI — 이미 있는 테스트를 PR 마다 자동 실행 (강력 추천)

지금 테스트가 세 곳(backend/tests, syringe_inspection/test,
m0609_picknplace/test)에 잘 갖춰져 있고 전부 "ROS 없이 돈다"로 설계돼
있는데, **아무도 자동으로 돌리지 않습니다.** 무료 플랜이라 브랜치 보호를 못
쓰는 이 레포에서 PR 의 CI 체크 표시는 사실상 유일한 자동 안전장치입니다.
특히 `test_stream.py` 의 상수 드리프트 감시(rt_topic 타입, ROBOT_ID
하드코딩)는 PR 마다 돌아야 가치가 있습니다 — §1.1 이 바로 그 테스트의
사각지대에서 난 사고입니다.

→ ① 루트에 `scripts/test.sh` (세 묶음 한 번에), ② `.github/workflows/ci.yml`
30줄 (ubuntu-latest, pip install, test.sh). ROS 설치 없이 1~2분에 끝납니다.

### 4.2 마스터 PC 상시 서버를 --reload 개발 모드에서 분리

팀 전원이 쓰는 운영 서버가 `uvicorn --reload` 로 뜹니다. 서버가 떠 있는 채
누가 `git pull` 만 해도 reload 가 발동해 **검사·시연 도중 백엔드가
재시작**될 수 있고(WS·estop 순간 단절), 재부팅 후엔 사람이 tmux 를 다시
만들어야 합니다. → run_web.sh 에 `RELOAD=0` 분기 + `rokey-web.service`
systemd user 유닛(기존 rokey-db-backup 패턴 재활용). README 절차가
`systemctl --user restart rokey-web` 한 줄로 줄어듭니다.

### 4.3 접촉 임계치를 contract.py 로 통합 + 하강 노드도 /inspection/contact 발행

임계치가 세 벌입니다 — contract 1.5N / force_publisher_logger 30N(계약 밖) /
source.py 합성 30N("같은 수를 쓴다"는 손 복사 주석). 로거는 contact 를 발행
안 해 웹이 임계치를 모르고, 그 결과 app.js 에 "눈금을 추측으로 키우는"
로직이 20줄 있습니다. → contract 에 `SEARCH_CONTACT_N` 추가, 로거가
`pack_contact` 발행 — app.js 추측 로직 삭제 가능, 튜닝하면 노드·웹·리허설이
같이 따라옵니다.

### 4.4 패키지 간 DSR 헬퍼 중복 제거

`wait_for_controller`(유령 서비스 판별)가 dsr_task.py 와 dsr_helper.py 에 두
벌, USED_CLIENTS 패턴은 세 벌, `ROBOT_ID = "dsr01"` 하드코딩이 두 곳
(드리프트 회귀 테스트의 사각지대). 08/21 같은 개선이 한쪽에만 반영되면
조용히 갈라지는 구조입니다. → 공용 모듈로 일원화 + test_stream.py 검사
목록에 두 파일 추가.

### 4.5 실측 곡선 CSV 를 레포에 커밋하는 표준 위치

문서 세 곳이 "CSV 를 레포에 넣으라"고 하는데 정작 커밋된 CSV 는 0개고 넣을
위치 규약도 없습니다(capture 기본 저장이 /tmp 라 세션 끝나면 유실). 발표
백업(리플레이 시연)의 원본이 버전 관리 밖에 있는 셈입니다. →
`data/curves/` 규약 + 다음 로봇 세션에서 capture의 `-p out:=` 기본값을 그리로.
정상 2~3 + 불량 1~2 가 모이면 실측 기준 회귀 테스트도 가능해집니다.

### 4.6 app.js 를 ES 모듈 4~5개로 분할 (빌드 도구 없이)

1,089줄 단일 파일이라 이원호님 님의 UI 작업과 충돌 나기 쉬운 구조입니다.
`<script type="module">` 이면 번들러 없이 나눌 수 있습니다 — plot / ops /
teleop / telemetry / api 정도. TDZ 순서 문제(파일 상단 주석의 그것)도 같이
사라집니다.

---

## 5. 문서-코드 불일치 (※ 이 영역은 교차 검증 미완 — 발견 에이전트가 직접 실행·대조한 근거 위주)

가장 큰 1건(inspection_node Float32 — 문서는 "정정 완료"라고 주장)은 §1.1
로 승격했고 손으로 재검증했습니다. 나머지:

| | 어디 | 무엇 |
| --- | --- | --- |
| 🟡 | `docs/web-hmi.md:202` | 링크 워치독 "3회 연속(≈6초)" ↔ 코드 기본값은 5회(≈10초). 안전 반응 시간을 실제보다 짧게 안내 |
| 🟡 | `docs/README.md:8` | 목록 표에 `task-inspection-node.md`·`task-ui-design.md` 누락 (스스로 정한 규칙 위반) |
| 🟡 | `ws_cobot1/src/m0609_picknplace/README.md` | **0바이트 빈 파일**인데 문서 4곳이 특정 절까지 지정해 링크 |
| 🟡 | `ws_cobot1/src/syringe_inspection/README.md:48` | rt_topic 경로가 contract 가 "틀렸다"고 정정한 옛 네임스페이스 경로 그대로 |
| 🟡 | `docs/to-박성은.md:71` | 안내된 pytest 명령이 그대로 실행하면 ModuleNotFoundError (실행으로 확인). 온보딩 첫 명령이 실패하는 문서 |
| 🟡 | `frontend/README.md:24` | 말미의 `npm install / npm run dev` — package.json 이 없어 실패, 서두("빌드 도구 없음")와 자기모순 |
| 🟡 | `docs/requirements.md:262` | 상태 표 광범위 불일치 — SW-07/08 "미정"(실제 FastAPI 확정), COM-03·SYS-06·IF-05·DB-02 "미착수"(실제 구현) |
| 🟡 | `docs/requirements.md:594` | §6.1 결론("테스트가 하나도 없다", "비상정지 전부 비어 있다")이 같은 문서의 TC 표·실제 코드와 정면 모순 |
| 🟢 | `docs/requirements.md:203` | 특이점 회피 서비스 설명이 실제 메커니즘과 다름 (서비스는 하나뿐) |
| 🟢 | `ws_cobot1/doc/README.md:33` | "이 줄이 안 나오면 브링업 문제"로 인용한 로그 문구가 실제 출력과 다름 (문자열 검색 판정용이라 정확해야 함) |
| 🟢 | `backend/README.md:25` | API 표에 `/api/config`·`/api/proc/logs` 누락, WS kind 목록에 contact·force·joints·telemetry 누락 |
| 🟢 | `ws_cobot1/src/syringe_inspection/README.md:9` | 모듈 표에 본체 inspection_node 누락, 인터페이스 표에 contact·tool_force 누락 |

📎 requirements.md 두 건은 "요구사항 ID 를 보고 시작하라"는 팀 워크플로의
입구 문서라, 낡은 채 두면 문서 체계 전체의 신뢰를 깎습니다. 표만 갱신하는
30분짜리 작업입니다.

---

## 6. 📎 잘 하고 있는 것 — 계속 이렇게

리뷰가 지적만 하고 끝나면 반쪽입니다. 11개 영역 리뷰가 **공통으로** 높게
평가한 것들이고, 앞으로도 지킬 가치가 있는 팀의 자산입니다:

- **contract.py 단일 진실 원천** — 토픽 이름·타입·필드·임계치를 한 곳에서.
  rt_topic 사고의 원인 분석과 정정 근거(두산 소스 행 번호까지)가 주석으로
  남아 있어, 같은 실수를 반복할 수 없는 구조.
- **사고의 회귀화** — 08/21 실기 사고(명령 큐 끼어듦, 하트비트 유실 동결)가
  주석·가드·테스트 세 층위에 모두 반영됨. "겪은 일을 코드로 남긴다"는
  습관은 어느 현업 팀에 가도 통합니다.
- **ROS 없이 도는 계층 분리** — metrics/curves/contract 순수 파이썬,
  SyntheticSource, replay_node. 웹 담당이 로봇 없이 일할 수 있는 구조 +
  발표 백업까지 겸함.
- **latest-wins 텔레옵 설계** — 마우스 이벤트를 큐로 만들지 않는 결정과 그
  이유(컨트롤러 async 큐 사고)가 문서화됨. 서버가 상한을 자르는 원칙도 일관됨.
- **테스트가 행동을 검증** — 모킹 대신 실제 tmux·sqlite·asyncio. 상수
  드리프트를 잡는 트립와이어 테스트라는 아이디어 자체가 좋음 (사각지대만
  §1.1 처럼 메우면 됨).
- **셸 스크립트 위생** — set -euo pipefail, mktemp+trap, sqlite3 .backup
  스냅샷, 작업 트리와 분리된 백업 클론·전용 키.
- **문서 밀도** — to-<이름>.md 관례, 근거·확인 경로를 남기는 규칙. 이번
  리뷰 문서도 그 규칙을 따랐습니다.

---

## 7. 이 리뷰를 어떻게 소화하나 (제안)

1. **§1 (🔴 10건)** 은 이슈로 만들지 말고 바로 잡는 걸 추천합니다 — 대부분
   국소 수정입니다 (1.1/1.10 은 몇 줄, 1.5 는 스크립트 두 줄씩). 티칭 전에
   1.1+1.2 가 먼저입니다. 원하시면 제(Claude)가 수정 PR 을 나눠서 올릴 수
   있습니다 — 이 문서 항목 번호로 지시만 주세요.
2. **§2 (🟡)** 는 담당 영역별로 나눠 보세요 — 2.3 은 검사 노드 통합하는
   한현준님 님 작업(to-한현준.md)과 겹치므로 그쪽 브랜치에 반영하는 게 이중
   작업을 줄입니다. 2.4 는 UI 작업(이원호님 님)과, 2.8 은 테스트 익히기 좋은
   입문 작업(박성은님 님 문서의 "손대기 좋은 곳")과 궁합이 맞습니다.
3. **§4.1 (CI)** 만은 다른 무엇보다 먼저 넣는 걸 권합니다 — 이후의 모든
   수정이 자동으로 검증받기 시작합니다.
4. 각 항목에 대한 반론·질문은 이 문서에 인용 블록으로. 왕복이 길어질 것
   같으면 GitHub Issue 를 파고 여기엔 번호만.

---

## 부록 — 검증에서 반박된 발견 (1건)

교차 검증이 실제로 일하고 있다는 증거로 남깁니다. 리뷰 단계에서 "WebSocket
송신 전용 핸들러가 uvicorn 의 ClientDisconnected 를 잡지 않아 단절마다
스택트레이스가 난다"는 주장이 나왔으나, 검증 단계에서 고정된 uvicorn
0.34.0 소스를 직접 확인한 결과 `run_asgi` 가 해당 예외를 별도 분기로 잡아
조용히 정리함이 확인되어 **기각**했습니다. 나머지 100건은 이 검증을 통과한
것들입니다 (문서 영역 12건 제외 — §5 참조).
