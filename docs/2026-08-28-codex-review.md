# 2026-08-28 Codex 리팩터링 검토 메모

## 검토 대상

- 브랜치: `refactor/runtime-state-lifecycle`
- 기준: `main` `2717c72145c929632f6a644dc936797def8c55c2`
- 1차 범위: `POST /api/stop` 검사 정지 오케스트레이션을 FastAPI에서 분리
- 제외: `submission/rokey-evaluation`, `ws_cobot1/`, 판정 임계값, 프론트 UI

이 문서는 Claude Code가 변경 의도와 안전 불변 조건을 먼저 확인하고 diff를
효율적으로 검토할 수 있도록 작성했습니다. 구현이 맞다는 결론이 아니라,
틀리면 가장 위험한 지점을 먼저 보여주는 검토 지도입니다.

## 왜 이 경계부터 분리했나

`backend/app/main.py`는 HTTP 응답 조립뿐 아니라 QSTOP, tmux 검사 노드 종료,
수동 조작 잠금 해제 순서까지 직접 소유했습니다. 이 경로는 최근
"정지했는데 inspecting 유지" 문제를 해결한 안전 로직이므로, 라우트 분리나
상태 모델 도입 전에 행동을 독립 테스트로 고정할 필요가 있습니다.

새 `InspectionLifecycle`은 FastAPI와 ROS를 import하지 않습니다. 라우트는
명령 결과를 `JSONResponse`로 바꾸는 어댑터만 담당하고, 안전 순서는 서비스와
단위 테스트가 소유합니다.

## 반드시 유지되어야 하는 불변 조건

| 번호 | 불변 조건 | 실패 시 위험 |
| --- | --- | --- |
| S1 | ROS 검사 중에는 QSTOP이 검사 노드 종료보다 먼저다 | 로봇 모션을 둔 채 제어 프로세스를 끊을 수 있음 |
| S2 | 웹 관리 tmux 노드임을 확인한 뒤에만 자동 종료한다 | 외부에서 띄운 실제 노드를 화면 상태만 덮을 수 있음 |
| S3 | QSTOP 또는 노드 종료가 실패하면 `idle`을 발행하지 않는다 | 실제 검사는 남았는데 수동 조작 잠금만 풀리는 fail-open |
| S4 | 노드 종료 성공 뒤에만 `idle`과 잠금 해제를 알린다 | 상태와 실제 프로세스가 불일치 |
| S5 | 합성 모드는 기존 `source.stop()` 경로를 유지한다 | ROS 없는 CI·시연 모드 회귀 |
| S6 | 슬롯 `index`는 안전 정지 뒤에도 보존한다 | 어느 슬롯에서 멈췄는지 사라짐 |

## Claude Code 집중 검토 요청

1. `source_getter`와 `mode_getter`가 FastAPI lifespan에서 교체된 최신 객체를
   실제 호출 시점에 읽는지 확인해 주세요. import 시점 객체를 잡으면 ROS
   연결 뒤에도 합성 source를 계속 사용할 수 있습니다.
2. `asyncio.Lock`이 uvicorn reload와 테스트별 event loop에서 문제가 없는지
   확인해 주세요. 현재 구조는 기존 모듈 전역 lock과 동일한 수명 모델입니다.
3. `Supervisor._alive()`라는 private 메서드 의존을 이번에 그대로 보존했습니다.
   공개 `is_managed_running(name)` API로 올릴지는 별도 변경이 낫다고 판단했는데,
   이 경계 판단이 적절한지 의견을 부탁합니다.
4. 기존 `backend/tests/test_stop.py`가 HTTP 어댑터 회귀를, 새
   `test_inspection_lifecycle.py`가 프레임워크 없는 안전 순서를 각각 검증하는
   이중 테스트가 과한지 확인해 주세요. 현재는 위험 경로라 둘 다 유지했습니다.
5. `/api/proc/reset`에 유사한 안전 정지 코드가 남아 있습니다. 이번 PR에 같이
   옮기면 diff가 커지므로 제외했습니다. 다음 단계에서 동일 서비스의
   `reset()`으로 통합하는 순서가 맞는지 확인해 주세요.

## 의도적으로 하지 않은 것

- ROS 검사 노드의 동기 시퀀스와 stop 콜백 문제는 수정하지 않았습니다.
  `CLAUDE.md` 레인 규칙상 `ws_cobot1/`은 노드 담당과 합의해 별도 PR로
  진행해야 합니다.
- `main.py` 전체 라우터 분리는 하지 않았습니다. 안전 경로를 먼저 고정한 뒤
  inspection, robot, process, history 순으로 나눠야 회귀 원인을 좁힐 수 있습니다.
- React/Vue, PostgreSQL, Redis, 마이크로서비스는 도입하지 않습니다.
- 기존 응답 JSON, 상태 코드, 메시지, QSTOP/tmux 실행 순서는 바꾸지 않습니다.

## 확인 명령

```bash
cd backend
python -m pytest tests/test_inspection_lifecycle.py tests/test_stop.py tests/test_safety.py -q
python -m pytest -q
cd ..
python -m ruff check backend/app/inspection_lifecycle.py backend/tests/test_inspection_lifecycle.py
```

전체 테스트 실패가 있으면 이 브랜치 회귀인지 `main` 기준 실패인지 먼저
비교해야 합니다. 직전 검토에서 합성 Code 1 기대값과 현재 판정 파라미터가
어긋난 기존 실패가 확인됐으므로, 이 변경과 섞어 원인을 판단하지 않습니다.

## PR #79 CI 확인

GitHub Actions CI #185에서 다음 결과를 확인했습니다.

| 검사 | 결과 |
| --- | --- |
| Ruff | 성공 |
| 웹 백엔드 | **337 passed, 1 failed** |
| ROS build | 성공 |
| 검사 노드 판정·ROS 문법 단계 | 웹 백엔드 실패로 skip |

실패는 `tests/test_node_contract.py::test_합성_5코드가_각자_다른_판정을_낸다`입니다.
합성 Code 1이 `recycle_coating` 대신 `discard_foreign`으로 판정되어 Code 3과
겹칩니다. 이번 diff는 `node_contract.py`, 합성 곡선, 판정 설정을 변경하지
않았고, 브랜치 생성 전 점검에서도 확인된 기존 불일치와 같은 증상입니다.

따라서 lifecycle 관련 337개 테스트와 Ruff, ROS build는 통과했지만, PR 전체
CI는 빨간 상태입니다. 기존 실패를 별도 수정할지, 기준 판정 변경을 승인할지
결정하기 전에는 이 PR도 병합하지 않습니다.

## 다음 리팩터링 순서 제안

1. `/api/proc/reset`을 같은 lifecycle 서비스로 통합
2. `CellSnapshot` 도입 후 검사 상태·프로세스·로봇 링크 상태를 한 곳에서 투영
3. `main.py`를 app factory와 router 등록만 남기고 라우터별 분리
4. `ros_bridge.py`에서 telemetry, teleop, demo 책임 분리
5. 노드 담당과 검사 worker/cancellation token 구조 합의

이번 브랜치는 1단계의 작은 시작이며, Claude Code 검토 전에는 `main`에
병합하지 않습니다.


## 최종 검토 및 병합 판단

PR #79의 전체 diff와 CI #186 로그를 다시 확인했다.

- 신규 lifecycle은 기존 QSTOP → 관리 노드 확인 → 노드 종료 → `idle` 발행 순서를 보존한다.
- 실패 시 `idle`을 발행하지 않는 fail-closed 정책과 슬롯 index 보존을 서비스 단위 테스트와 HTTP 테스트가 함께 확인한다.
- getter 주입은 FastAPI lifespan 이후 교체된 최신 `source`와 `mode`를 명령 실행 시점에 읽는다.
- Ruff와 ROS build는 성공했다.
- 웹 백엔드 1건 실패는 이번 변경 밖의 기존 합성 판정 불일치이며, 내용과 후속 조치는 `2026-08-28-refactoring-lessons-learned.md`에 분리 기록했다.

별도 Claude Code 리뷰는 PR에 등록되지 않았으나, 저장소 소유자의 명시적인 재검토·병합 지시에 따라 이번 검토를 병합 게이트로 사용한다. 실기 QSTOP/tmux 경합을 재현하지 못한 점과 빨간 CI 기준선은 잔여 위험으로 공개한다.

**결론: 이번 diff에서 병합을 막을 신규 회귀는 발견하지 못했으며, 위 잔여 위험을 기록한 상태로 `main` 병합 가능하다.**
