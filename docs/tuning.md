# 실기 튜닝값 지도

**기준:** `main` `e31eec9` · 2026-08-27

현재 운영 원본은
`ws_cobot1/src/m0609_syringe_inspection/`입니다.
`ws_cobot1/src/syringe_inspection/`은 레거시·리플레이 보조이므로 새 튜닝의
원본으로 사용하지 않습니다.

## 단일 원본

| 항목 | 원본 |
| --- | --- |
| 공정·판정·삽입·경로 파라미터 | `config/inspection_params.yaml` |
| 티칭 좌표·트레이 규격·배출 관절 경로 | `config/poses.yaml` |
| 판정 기본값 | `judgment.py::DEFAULT_LIMITS` — YAML과 테스트로 일치 |
| 접촉 원점·지표 창 | `judgment.py::DEFAULT_WINDOWS` ↔ `config/inspection_params.yaml` |
| 웹 수동조작 상한 | `backend/app/teleop_math.py`, `ros_bridge.py` |
| 그리퍼 DO 극성 | `backend/.env::GRIPPER_DO_CLOSED` |

## 가압과 이동

| 값 | 현재 | 의미 |
| --- | ---: | --- |
| `press_speed` | 20 mm/s | 1단계 가압 |
| `grip_descend_speed` | 80 mm/s | 배출·보충 파지 하강 |
| `approach_speed` | 150 mm/s | 슬롯 상공 접근 |
| `transfer_speed` | 80 mm/s | 회피 이송 |
| `lift_speed` | 80 mm/s | 수직 인출·복귀 |
| `posj_speed` | 100 deg/s | 박스 관절 경로 |
| `force_limit_z` | 30 N | tare 기준 `|ΔFz|` 제동 |
| `force_stale_s` | 0.5 s | 외력 수신 중단 허용 시간 |

`force_limit_z`와 아래 `force_damage_limit`는 같은 수치축이 아닙니다.
전자는 tare 기준 변화량, 후자는 기록 곡선의 절대 최대힘입니다.

## 판정 관리한계

| 값 | 현재 |
| --- | ---: |
| `z_bottom_threshold` | -96.0 mm |
| `break_loose_min / max` | 3.0 / **30.0** N — 상한은 `force_limit_z` 와 **같은 값** |
| `glide_mean_min / max` | 3.0 / 11.5 N |
| `ripple_pp_max` | 5.0 N |
| `bump_prominence_max` | 7.0 N — 활강 중 일시적 융기 (배럴 파손) |
| `force_damage_limit` | **55.0** N — 제품 기준이 아니라 이상값 그물 |

근거는 2026-08-26 실측 5종입니다. 상태당 1개라 산포가 반영되지 않았습니다.
추가 실측 전에는 생산 규격이 아니라 시연용 잠정 경계로 봅니다.

> **`break_loose_max` 를 `force_limit_z` 에 못박은 이유** — 하강 루프가 30N 에서
> 제동하므로, 조립 불량 개체의 `break_loose` 는 **30N + 제동 오버슈트**로
> 찍힙니다(실측 30.176N). 판정식 `break_loose > 상한` 이 "30N 으로 눌러도 안
> 밀린다" 와 같은 뜻이 되려면 상한이 제동 임계와 같아야 합니다. **이 값을
> `force_limit_z` 보다 높이면 제동이 걸린 개체가 Code 2 에 안 걸리고 다음 규칙인
> `stop_z` 로 새어 Code 3(폐기)이 됩니다 — 에러 없이 박스만 갈립니다.**
> `test_params_wiring.py` 가 막고 있습니다.
>
> **Code 4 를 내는 것은 `bump_prominence` 입니다.** `force_damage_limit`(55.0)은
> 그 뒤에 서는 이상값 그물이라, 실측 Code 4 곡선의 최대힘 45.52N 은 여기에
> 닿지 않습니다. `force_limit_z`(tare 기준 변화량)와 `force_damage_limit`(절대
> 최대힘)은 **같은 수치축이 아닙니다** — 직접 비교하면 안 됩니다.

## 접촉과 지표 창

| 값 | 현재 | 위치 |
| --- | ---: | --- |
| 접촉 상승폭 | 3.0 N | `contact_rise_n` |
| 연속 유지 | 5 samples | `contact_hold_samples` |
| break-loose 창 | 접촉 후 0.2~4.0 mm | `break_loose_disp_min/max` |
| glide 창 | 접촉 후 4.0~40.0 mm | `glide_disp_min/max` |
| 융기 구간 시작 | 접촉 후 4.0 mm | `bump_region_start_mm` |

**창은 접촉 지점이 원점입니다. 절대 변위가 아닙니다.** 기본값은
`judgment.py::DEFAULT_WINDOWS`, 실기 값은 `config/inspection_params.yaml`
(114~120줄)입니다 — PR #47 로 코드 기본 인자에서 YAML 로 나왔습니다.

관리한계(`DEFAULT_LIMITS`)와 섞지 않는 이유는 웹이 `DEFAULT_LIMITS` 를 읽어
화면의 관리한계 패널을 그리기 때문입니다(`backend/app/node_contract.py`).
mm 단위 구간창을 거기 넣으면 N 단위 기준과 같은 표에 섞여 뜹니다.

## 순응 제어 강성 `[X, Y, Z, RX, RY, RZ]`

단위는 병진 N/m, 회전 Nm/rad. **낮을수록 무릅니다.**

| 쓰는 곳 | 파일 | 상수 | Z 강성 |
| --- | --- | --- | --- |
| 검사 (탐색·가압 공용) | `m0609_syringe_inspection/inspection_node.py:45` | `STIFFNESS` | 500 |
| 하강 접촉 탐색 | `m0609_force_log_test/force_publisher_logger.py` | `STIFFNESS` | 500 |
| 기어 압입 (실습) | `m0609_picknplace/dsr_task.py:48` | `STIFFNESS` | 3000 |
| 기어 분리·탈거 (실습) | `m0609_picknplace/dsr_task.py:63` | `DETACH_STIFFNESS` | 3000 |

> **기울어져 낀 채 안 내려갈 때** — `DETACH_STIFFNESS` 를 낮추세요.
> `[500, 500, 3000, 20, 20, 20]` 정도가 출발점입니다. XY 와 회전이 물러야
> 부품이 스스로 자리를 찾습니다. Z 는 눌러 넣어야 하니 유지합니다.
> **비트는 횟수(`TWIST_REPEAT`)를 늘리면 더 심해집니다** — 이미 낀 것을
> 더 비틀어 박는 셈입니다. 08/21 에 기어가 기울어 낀 원인이 이것이었습니다.

## 웹이 자르는 상한

화면 값을 믿지 않고 서버가 자릅니다. `backend/app/main.py:343-345`.

| 상수 | 값 |
| --- | --- |
| `_JOG_STEP_MAX` | 20 mm |
| `_PRESS_DEPTH_MAX` | 5 mm |
| `_PRESS_SPEED_MAX` | 5 mm/s |
| `node_contract.CONTACT_N` | 1.5 N — **웹 게이지의 눈금 끝** |
| `ros_bridge.TELEOP_CONTACT_N` | 8 N — 넘으면 텔레옵 자동 정지 |
| `teleop_math.RANGE_MM` | 80 mm (XY) |
| `teleop_math.RANGE_Z_MM` | **20 mm** — Z 아래는 지그다 |
| `teleop_math.STEP_MM` | 8 mm |
| `teleop_math.STEP_DOWN_MM` | **3 mm** — 내려갈 때만 |
| `teleop_math.WATCHDOG_S` | 0.6 s — 데드맨 |

`CONTACT_N` 이 `backend/app/node_contract.py:92` 한 곳에만 있는 것은
**웹 게이지가 같은 값을 눈금 끝으로 그려야 하기 때문**입니다 — 두 벌로 두면
화면 눈금이 실제 정지 기준과 달라집니다.

> 텔레옵 값(8N)이 검사 접촉(1.5N)보다 큰 것은 의도된 것입니다. 손으로 모는
> 조작이라 가감속만으로 몇 N 이 흔들려서, 정밀 감지가 아니라 "박기 전에 서기"
> 가 목적입니다. `TELEOP_CONTACT_N` 은 환경변수로 덮을 수 있습니다.
>
> 이 값들은 모두 **실측 잡음보다 충분히 커야** 합니다.
> `./scripts/session_check.sh resolution` 으로 정지 상태 3σ 를 재고 그 위에서
> 고르세요. 지금 값은 눈대중입니다.

이 값들은 `GET /api/config` 로 프론트에 내려갑니다 — 손으로 베껴 쓰지 마세요.

## rt_topic — 이름과 타입을 짐작하지 마세요

여기서 두 번 틀렸습니다. **틀리면 구독이 조용히 아무것도 못 받고**, 증상은
"rt_topic 이 꺼져 있나 보다" 로 보입니다.

| | 두산 소스 기준 (`dsr_controller2.cpp`) |
| --- | --- |
| 이름 | `/rt_topic/external_tcp_force` — 앞이 `/` 라 **절대 이름**. 노드 네임스페이스가 안 붙습니다 |
| 타입 | `std_msgs/msg/Float64MultiArray` |
| 켜는 법 | `use_rt_topic_pub: true`, `rt_timer_ms: 10`, `rt_topic_keys: ['external_tcp_force', 'actual_tcp_position']` |

설치된 버전이 다를 수 있으니 **짐작하지 말고 확인하세요.**

```bash
./scripts/session_check.sh check
```

그래프에서 실제 이름과 타입을 **찾아서** 알려주고, 계약과 다르면 맞추는
명령까지 출력합니다. 다르면 그대로 붙여넣으면 됩니다.

```bash
export RT_TOPIC_PREFIX=/dsr01/dsr_controller2/rt_topic   # 예시
```

`virtual` 브링업으로도 됩니다 — 컨트롤러가 같은 코드를 돌리므로
**실기가 필요 없습니다.**

## 삽입 탐색

| 값 | 현재 |
| --- | ---: |
| 축 | `rz` |
| 진폭 | ±5.0 deg |
| 주기 / 반복 | 0.6 s / 2 |
| 하강력 | 8.0 N |
| 진입 오프셋 | 57.7 mm |
| 제한 시간 | 25.0 s |
| 착좌 허용오차 | 3.0 mm |
| 직선 하강 속도 | 20.0 mm/s |
| 걸림 힘 / 후퇴 | 10.0 N / 10.0 mm |

## 경로 계획

| 값 | 현재 |
| --- | --- |
| `path_bounds` | `[321.25, 580.0, -218.0, 245.0]` |
| 축소 마진 | 1.0 mm 추가 |

축소 마진 경로는 전 마진 경로가 없을 때만 사용합니다. 격자 테스트 통과가 실제
로봇의 도달 가능성과 충돌 여유를 보장하지는 않습니다.

## 그리퍼 DO

브링업 상태에서 그리퍼를 눈으로 닫고 DO1·DO2 되읽기 값을 확인한 뒤:

```dotenv
GRIPPER_DO_CLOSED=1,0
```

위 값은 예시입니다. 실제로 읽힌 닫힘 쌍을 적습니다. 웹의 “닫기” 버튼이 실제로
닫는지도 같이 확인합니다.

## 값을 바꾼 뒤

```bash
python -m ruff check .                                   # 린트 — 버그만
cd backend && python -m pytest                           # 웹 248건
cd ../ws_cobot1/src/m0609_syringe_inspection
python -m pytest test                                    # 판정 99건
cd ../../..; python scripts/audit_paths.py               # 경로 전수 검증
```

> `-q` 를 붙이지 마세요. `pytest.ini` 에 이미 `addopts = -q` 가 있어서
> `-qq` 가 되고, **"248 passed" 요약 줄이 통째로 사라집니다.**

판정값을 바꾸면 실측 5종 회귀 테스트가 먼저 깨져야 합니다. 티칭·경로·DO
극성은 자동 테스트만으로 끝내지 말고 실기 저속 확인을 붙입니다.
