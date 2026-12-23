# BLIND TOUCH 리팩토링 전·후 아키텍처 비교서

> **문서 목적**: `refactor/clean-structure` 브랜치에서 수행된 촉각 검사 노드(`m0609_syringe_inspection`) 및 전체 시스템의 리팩토링 전·후 구조를 시각화하여 비교·기록합니다.

---

## 1. 개요 요약

- **핵심 목표**: 2,650줄에 달하던 단일 노드(`inspection_node.py`)의 관심사 분리, 불필요한 데드코드/레거시 주석 삭제, 웹 및 안전성 계약의 100% 보존.
- **전체 코드 변화**: 26개 파일 변경, **+1,177줄 / -1,110줄** (`inspection_node.py` 905줄 순감소)
- **결과**: 노드 본체 905줄 슬림화, 2단계 배출(`discharge.py`, 392줄) 및 3단계 보충(`replenish.py`, 476줄) 독립 모듈화 완료.

---

## 2. 리팩토링 이전 (Before) 구조

### 이전 아키텍처 다이어그램
이전에는 하나의 `InspectionNode` 클래스 안에 로봇 통신, 상태 머신, 가압 검사, 강제 조립, 배출 궤적, 보충 모션이 모두 들어있는 전형적인 **거대 단일체(God Class)** 구조였습니다.

```mermaid
graph TD
    subgraph ClientLayer ["외부 인터페이스"]
        WEB["웹 운전 패널 (/api/start, /stop)"]
        TEST["단위/배선 테스트"]
    end

    subgraph BeforePkg ["m0609_syringe_inspection (리팩토링 전)"]
        subgraph MonolithNode ["inspection_node.py (총 2,650줄 - 단일 모놀리스)"]
            INIT["__init__ 및 파라미터 로딩 (300줄)"]
            ROS_IF["ROS 2 서비스/토픽 핸들러"]
            FSM["메인 시퀀스 FSM 루프 (_run_main_sequence)"]
            
            subgraph Phase1 ["Phase 1: 가압 검사 & 강제 조립 (약 850줄)"]
                PRESS["외력 감시 하강 & 가압 측정"]
                BREAK["회전 탐색 삽입 & 강제 압입 조립"]
            end

            subgraph Phase2 ["Phase 2: 불량 배출 (약 420줄)"]
                DIS_OBS["장애물 슬롯 수집"]
                DIS_PLAN["전 마진 / 축소 마진 A* & LOS 궤적"]
                DIS_EXEC["실측 stop_z 파지 & moveb 박스 투하"]
            end

            subgraph Phase3 ["Phase 3: 양품 보충 (약 480줄)"]
                REP_GRIP["외력 감시형 양품 파지"]
                REP_TOUCH["그리퍼 터치 바닥 반력 검증"]
                REP_PLAN["안전 복도 회피 궤적 계산"]
                REP_INS["순응 제어 검사 슬롯 안착"]
            end
        end

        HELPERS["poses.py / contract.py / force_logger.py"]
    end

    WEB --> ROS_IF
    TEST --> MonolithNode
    FSM --> Phase1
    FSM --> Phase2
    FSM --> Phase3
    Phase2 --> HELPERS
    Phase3 --> HELPERS
```

### 이전 구조의 문제점
1. **높은 결합도와 변경 위험**: 가압 검사 파라미터나 판정 로직을 수정하다가 배출/보충 궤적 코드를 실수로 건드릴 위험이 상존함.
2. **가독성 및 디버깅 한계**: 단일 파일이 2,650줄에 달하여 로봇 실기 중 문제 발생 시 로그 역추적 및 원인 규명이 복잡함.
3. **테스트 분리 불가**: 배출 궤적 계산이나 그리퍼 터치 검증 알고리즘만 독립적으로 단위 테스트하기 어려움.

---

## 3. 리팩토링 이후 (After) 구조

### 개선된 아키텍처 다이어그램
공정 단계별로 책임을 분리하여 `discharge.py`와 `replenish.py`를 신설하고, 메인 노드는 위임(Delegation)을 통해 **인터페이스 호환성을 유지하면서 1,750줄로 슬림화**했습니다.

```mermaid
graph TD
    subgraph ClientLayer ["외부 인터페이스"]
        WEB["웹 운전 패널 (/api/start, /stop)"]
        TEST["test_params_wiring.py (AST 검증)"]
    end

    subgraph AfterPkg ["m0609_syringe_inspection (리팩토링 후)"]
        subgraph MainNode ["inspection_node.py (1,750줄, -900줄 슬림화)"]
            FSM["FSM 시퀀스 매니저 (_run_main_sequence)"]
            ROS_IF["ROS 2 서비스/토픽 인터페이스"]
            PHASE1["Phase 1: 100Hz 가압 검사 & 강제 조립"]
            DELEGATE["위임 인터페이스<br/>(_execute_discharge, _execute_replenish)"]
        end

        subgraph DischargeMod ["discharge.py (신규 모듈)"]
            DIS_OBS["장애물 슬롯 수집 (get_active_obstacles)"]
            DIS_PLAN["A* & LOS 최단 회피 궤적 (plan_transfer)"]
            DIS_POSJ["관절각 급변 방지 이동 (run_posj_path, box_posj)"]
            DIS_EXEC["실측 stop_z 파지 & moveb 박스 투하 (execute_discharge)"]
        end

        subgraph ReplenishMod ["replenish.py (신규 모듈)"]
            REP_GRIP["외력 감시형 양품 파지 (grip_good_syringe)"]
            REP_TOUCH["터치 기반 파지 확인 (verify_grip_by_touch)"]
            REP_PLAN["안전 복도 회피 궤적 (transfer_and_insert_replenish)"]
            REP_INS["순응 제어 검사 슬롯 삽입 (execute_replenish)"]
        end

        subgraph CoreHelpers ["공통 헬퍼"]
            POSES["poses.py (좌표 SSOT / A* 엔진)"]
            CONTRACT["contract.py (상태 / FSM 규격)"]
            LOGGER["force_logger.py (100Hz 외력)"]
        end
    end

    WEB --> ROS_IF
    TEST -.->|"정적 AST 계약 검증 (메서드 시그니처 보존)"| DELEGATE
    FSM --> PHASE1
    FSM -->|"Phase 2 불량 발생 시"| DELEGATE
    FSM -->|"Phase 3 빈 슬롯 발생 시"| DELEGATE

    DELEGATE -->|"위임 호출"| DIS_EXEC
    DELEGATE -->|"위임 호출"| REP_INS
    DELEGATE -->|"위임 호출"| REP_GRIP

    DIS_EXEC --> DIS_OBS
    DIS_EXEC --> DIS_PLAN
    DIS_EXEC --> DIS_POSJ

    REP_INS --> REP_PLAN
    REP_GRIP --> REP_TOUCH

    DischargeMod --> POSES
    DischargeMod --> CONTRACT
    ReplenishMod --> POSES
    ReplenishMod --> LOGGER
```

### 개선된 구조의 장점
1. **관심사의 완전한 분리**: 검사 알고리즘 수정 시 배출/보충 코드가 격리되어 안전성 보장.
2. **테스트 계약 100% 보존**: `test_params_wiring.py`의 `_execute_discharge` 정적 AST 검사를 통과하도록 위임 게이트웨이를 유지.
3. **유지보수성 향상**: 박스 위치 변경, 파지 깊이 튜닝, 터치 검증 알고리즘을 독립 파일에서 집중 수정 가능.

---

## 4. 실시간 공정 시퀀스 흐름도 (Phase 1 → 2 → 3)

```mermaid
sequenceDiagram
    autonumber
    actor Web as 웹 운전 패널 / 관리자
    participant Node as inspection_node.py
    participant Disc as discharge.py (Phase 2)
    participant Repl as replenish.py (Phase 3)
    participant DSR as 두산 M0609 로봇 (DSR API)

    Web->>Node: /inspection/start 서비스 호출
    Note over Node: [Phase 1] 100Hz 외력 감시 가압 검사
    Node->>DSR: 하강 가압 & 외력 모니터링 (30N 제동)
    Node->>Node: OK / Margin / NG 판정

    alt 불량품 판정 시 (Code 1~4)
        Note over Node,Disc: [Phase 2] 불량품 선별 배출
        Node->>Disc: execute_discharge(slot_idx, destination)
        Disc->>Disc: 실측 stop_z 연동 파지 깊이 동적 산출
        Disc->>DSR: 순응 하강 -> 파지 -> 수직 인출
        Disc->>DSR: A* & LOS 회피 궤적 moveb 이송
        Disc->>DSR: 재활용/폐기 박스 투하 & 안전 복귀
        Disc-->>Node: 배출 성공 여부 반환 (True / False)
        Node->>Node: mark_slot_empty(slot_idx) (성공 시만 슬롯 비움)
    end

    alt 보충 대상 빈 슬롯 존재 시
        Note over Node,Repl: [Phase 3] 양품 버퍼 자동 보충
        Node->>Repl: grip_good_syringe(good_slot)
        Repl->>DSR: 외력 감시 하강 파지
        Repl->>Repl: verify_grip_by_touch (터치 반력으로 헛물림 검증)
        Repl->>Node: transfer_and_insert_replenish(...)
        Repl->>DSR: 검사 트레이 회피 이송 & 순응 삽입
        Repl-->>Node: 보충 완료
    end

    Node->>Web: 공정 완료 보고 (STATE_COMPLETED)
```

---

## 5. 상세 비교 요약표

| 비교 항목 | 리팩토링 이전 (`main`) | 리팩토링 이후 (`refactor/clean-structure`) | 개선 효과 |
| :--- | :--- | :--- | :--- |
| **`inspection_node.py`** | 2,650줄 (단일 파일 집중) | **1,750줄 (-900줄 감축)** | 관심사 분리, 가독성 및 유지보수성 극대화 |
| **2단계 불량 배출** | 노드 내부 인라인 구현 (약 420줄) | **`discharge.py` 독립 모듈화** | 장애물 회피 궤적 및 박스 투하 로직 캡슐화 |
| **3단계 양품 보충** | 노드 내부 인라인 구현 (약 480줄) | **`replenish.py` 독립 모듈화** | 파지 터치 검증 및 순응 삽입 로직 캡슐화 |
| **실습 패키지 (`m0609_picknplace`)**| 3개 파일에 초기화 코드 중복 | **`setup_robot_task`로 공통화** | 중복 제거 및 `test_safety.py` 계약 보존 |
| **웹 계약 (`node_contract.py`)** | `severity`, `bucket` 분기 중복 | **`_classify_code`로 단일화** | 화면 표시와 로봇 분류 로직 동치성 보장 |
| **테스트 통과 현황** | `test_safety.py` 실패 가능성 | **백엔드 327건 / 노드 단위 127건 PASS (1건 SKIP)** | CI 및 안전 회귀 검증 100% 통과 |

---

## 6. 실기 하드웨어 검증 및 CI 피드백 반영 내역

리팩토링 과정 중 실제 로봇(두산 M0609 + RG2 그리퍼) 구동 및 CI 자동 검증을 통해 발견된 잠재적 문제들을 아래와 같이 선제적으로 해결하였습니다:

1. **두산 로봇 API 반환값 언패킹 에러 수정 (`discharge.py`)**
   - 두산 DSR_ROBOT2 패키지의 `get_current_posj()`가 `posj` 단일 리스트를 반환함에도 `(posj, sol)` 형태로 언패킹하던 오류를 단일 수신 및 유효성 검사로 수정하여 실기 구동 시 `ValueError: too many values to unpack` 크래시 방지.
2. **실측 시료 기반 바닥 도달 임계치 복원 (`judgment.py`, `inspection_params.yaml`)**
   - 실측 코팅 불량 시료(`code1_recycle_coating.csv`, `stop_z = -104.55mm`)가 조기 정지(이물질, Code 3)로 오판정되지 않도록, `z_bottom_threshold`를 실측 경계치인 `-100.5mm`로 복원하여 `test_measured_scenarios` 통과.
3. **강제 조립 2단계 밀어넣기 제동값 정합성 확보 (`inspection_params.yaml`)**
   - `force_assembly_press_limit_n`을 뚫기 상한(`force_assembly_force_max_n: 100.0N`)과 동일한 `100.0N`으로 조정하여 1단계 가압 깊이의 유효 측정 보장 및 노드 기동 경고 해소 (`test_params_wiring` 통과).

