# 문서

프로젝트 진행에 필요한 곁가지 내용을 여기에 모읍니다.
코드와 직접 관련된 실행 방법은 각 워크스페이스의 `doc/` 또는 패키지 README에 둡니다.

## 목록

| 문서 | 내용 |
| --- | --- |
| [requirements-blind-touch.md](requirements-blind-touch.md) | **현재 BLIND TOUCH 요구사항 원본** — 기능·안전·비기능·시연 승인 기준 |
| [requirements.md](requirements.md) | 초기 기어 조립 과제와 검사 셀이 섞인 역사 요구사항 문서 |
| [current-status.md](current-status.md) | **지금 상태 한 장 요약** — 구성요소, 열린 PR, 남은 위험, 시연 체크리스트 |
| [code-review-2026-08-27.md](code-review-2026-08-27.md) | 전체 코드 재검토 — 최신 실측 정정, P0~P2 이슈, 권장 순서 |
| [2026-08-28-codex-review.md](2026-08-28-codex-review.md) | **리팩터링 검토 지도** — 안전 정지 lifecycle 분리 의도, 불변 조건, Claude Code 집중 검토 사항 |
| [2026-08-28-refactoring-lessons-learned.md](2026-08-28-refactoring-lessons-learned.md) | **리팩터링 레슨런** — main과의 차이, 안전 불변 조건, 다음 프로젝트 적용 기준 |
| [refactoring-architecture-comparison.md](refactoring-architecture-comparison.md) | **리팩토링 전·후 아키텍처 비교서** — inspection_node 모듈 분리(discharge/replenish), 전체 시퀀스 및 다이어그램 |
| [8.26 아키텍쳐 피드백용 상황공유.md](8.26%20%EC%95%84%ED%82%A4%ED%85%8D%EC%B3%90%20%ED%94%BC%EB%93%9C%EB%B0%B1%EC%9A%A9%20%EC%83%81%ED%99%A9%EA%B3%B5%EC%9C%A0.md) | 2026-08-26 강사 피드백용 — 웹 현황, 구조 설명, 꼭 물어볼 아키텍처 질문 정리 |
| [발표용_수치_요약표.md](%EB%B0%9C%ED%91%9C%EC%9A%A9_%EC%88%98%EC%B9%98_%EC%9A%94%EC%95%BD%ED%91%9C.md) | 발표 슬라이드용 숫자 한 장 — 총 커밋, 코드 규모, 테스트 수, 예외 처리 항목 요약 |
| [결과보고서_BLIND_TOUCH.html](%EA%B2%B0%EA%B3%BC%EB%B3%B4%EA%B3%A0%EC%84%9C_BLIND_TOUCH.html) | **최종 발표용 결과보고서** — 인터랙티브 슬라이드 덱(19장). 양식 5개 항목(개요·팀·절차·경과·자체평가) + 실제 판정 로직을 이식한 촉진 시뮬레이터 |
| [inbox.md](inbox.md) | `inbox/` 사용법 — 자료 올리는 위치, 주제 폴더 운영, 정식 문서로 옮기는 기준 |
| [worktree-setup.md](worktree-setup.md) | **한 레포를 여러 세션이 쓸 때** — 워크트리 옮기는 법, 함정, 마스터 PC 반대 처방 |
| [team-workflow.md](team-workflow.md) | **동시 작업** — 로봇·웹·코드를 같이 쓸 때 물리는 것 (마스터 PC 배포, 브링업, ROS_DOMAIN_ID, 사본 금지) |
| [devops.md](devops.md) | **자동으로 도는 것, 빨간불이 떴을 때** — CI 두 잡이 잡는 것과 못 잡는 것, 컨테이너를 어디서 돌리나, 협업 흐름, 실제로 났던 사고 |
| [master-deploy.md](master-deploy.md) | **마스터 PC 자동 배포** — systemd 타이머 설치·확인, 안전 게이트 6개, 자주 물리는 것(localhost:8000 이 안 열리는 이유) |
| [project-log.md](project-log.md) | **지금까지 한 것** — 무엇을 만들었나, 날짜별 흐름, 설계에서 고른 것과 그 이유, 아직 확인 안 된 것 |
| [lessons-learned.md](lessons-learned.md) | **레슨런** — 실제로 난 사고에서 배운 것("조용한 오답"), 지금 고쳐야 할 것, 한 일에 붙는 업계 용어, 집중해서 볼 순서 |
| [../docker/README.md](../docker/README.md) | **로봇 없이 빌드 확인** — ROS 컨테이너, PR 마다 도는 colcon build |
| [remote-access.md](remote-access.md) | 마스터 PC 원격 접속 (Tailscale, SSH, tmux), 문제 해결, 안전 수칙 |
| [network-setup.md](network-setup.md) | 네트워크 구성 요약, ROS_DOMAIN_ID 할당, 동시 사용 규칙 |
| [web-hmi.md](web-hmi.md) | 웹 관제(HMI) 현황 — 화면 넷(`/` 검사 · `/control` 로봇 조작 · `/history` · `/settings`), 운전 패널, **데이터 저장 위치와 백업**, 발표 체크리스트 |
| [db-backup.md](db-backup.md) | 검사 이력 DB 자동 백업 — 하루 1회 git `db-backup` 브랜치로, 설치와 복원 |
| [hmi-feedback.md](hmi-feedback.md) | 화면 피드백 — 반영한 것, 반영하지 않은 것과 그 이유, 사실과 달랐던 것 |
| [codex-proposals.md](codex-proposals.md) | 교차 검토 기록 — Codex 의 제안·확인 근거, 반영 결과, 그리고 그대로 따르지 않은 것에 대한 반론 |
| [to-한현준.md](to-한현준.md) | @barlide — 통합하면서 알려드릴 것 (rt_topic, 가압 루프, 하강 방향, 08/22 코드 리뷰 후속, A\* 경로 생성 검토) |
| [to-이원호.md](to-이원호.md) | @TGS10218 — 화면 현황과 UI 작업 시 제약 |
| [to-박성은.md](to-박성은.md) | @pcpcsm2 — 최신화 방법, 손대기 좋은 곳 |
| [tuning.md](tuning.md) | 실기 튜닝값 지도 — 강성·힘 임계치·속도가 어느 파일에 있는지 |
| [bashrc-setup.md](bashrc-setup.md) | `~/.bashrc` 설정 (ROS source, ROS_DOMAIN_ID, `sod` alias) |
| [task-inspection-node.md](task-inspection-node.md) | 검사 시퀀스 노드 과제 — 크리티컬 패스 |
| [task-exception-handling.md](task-exception-handling.md) | 오류·예외 처리 과제 — 예외 6건(EXC-01~06), 지금 코드가 실제로 어떻게 되는지와 처방 |
| [task-ui-design.md](task-ui-design.md) | 검사 화면 UI 과제 |
| [code-review-2026-08-22.md](code-review-2026-08-22.md) | 전체 코드 리뷰 — 🔴10 · 🟡34 · 🟢44 + 제안 6. **🔴 10건은 08/25 처리 완료**(항목마다 `[해결]` 과 확인 경로) |

로봇에 처음 붙는 사람은 [remote-access.md](remote-access.md)부터 보세요.
프로젝트 전체가 궁금하면 [project-log.md](project-log.md) 한 편이면 됩니다.

## 슬래시 명령

| 명령 | 무엇 |
| --- | --- |
| `/master-deploy` | **마스터 PC 에서만.** 사람이 지금 한 번 배포 상태를 확인할 때 사용합니다. 평상시 반복 배포는 systemd 타이머가 담당합니다. 원본은 [`.claude/commands/master-deploy.md`](../.claude/commands/master-deploy.md) |

**AI 에이전트를 쓴다면** 레포 루트의 [`CLAUDE.md`](../CLAUDE.md)(Claude)와
[`AGENTS.md`](../AGENTS.md)(Codex)가 세션마다 자동으로 읽힙니다. 규칙 원본은
`CLAUDE.md` 하나이고, `AGENTS.md` 에는 Codex 에게만 해당하는 것(검토 역할,
문서는 main·코드는 PR)이 들어 있습니다.

## 어디에 무엇을 쓰나

| 위치 | 내용 |
| --- | --- |
| `docs/` | 환경 설정, 조사 내용, 회의 기록, 트러블슈팅 |
| `ws_cobot1/doc/` | 우리 패키지 실행 방법, 노드 구성, 파라미터 |
| `ws_cobot1/src/<패키지>/README.md` | 그 패키지 하나에만 해당하는 내용 |

## 쓰는 법

- 파일명은 영문 소문자 + 하이픈 (`network-setup.md`, `gripper-calibration.md`)
- 새 문서를 추가하면 위 목록 표에 한 줄 넣어주세요
- 스크린샷은 `docs/images/`에 넣고 상대 경로로 참조합니다
- 사진은 용량을 확인하세요. 원본 그대로 올리면 레포가 금방 커집니다


## `to-<이름>.md` 는 무엇인가

브랜치를 `main` 에 통합할 때, **그 사람이 알아야 하는데 모를 수 있는 것**을
모아두는 문서입니다. 통합하는 사람(레포 관리자)이 씁니다.

여기 들어가는 것

- 받는 사람의 브랜치가 갈라진 뒤 `main` 에서 바뀐 것 중 **그 작업에 영향 있는 것**
- 통합하면서 발견한 문제와 **근거** (어디서 어떻게 확인했는지)
- 내가 답해야 하는 질문

여기 안 들어가는 것

- 과제 설명 → `task-<작업명>.md`
- 값·설정 → `tuning.md`
- 기능 명세 → `requirements.md`

**결론만 적지 않습니다.** "이게 틀렸다" 가 아니라 "어느 파일 몇 번째 줄이,
어떤 근거로 틀렸고, 어떻게 확인할 수 있다" 까지 씁니다 — 통합한 사람이
아는 걸 상대는 모릅니다. 틀렸을 수도 있으니 확인 경로를 남깁니다.

### 받은 사람은 어떻게 답하나 — 파일이 곧 스레드입니다

md 에는 댓글이 없으니, **해당 항목 바로 아래에 인용 블록으로 답을 답니다.**
이름과 날짜를 앞에 붙이는 것이 규칙의 전부입니다:

```markdown
> 💬 **한현준님 08/22**: rt_topic 파라미터 켜서 확인했습니다. 타입은
> Float64 로 고쳤고, 실기 검증은 아직입니다.
```

- 답을 단 파일은 **본인 브랜치에 커밋해 PR 로** 올립니다. 커밋 이력이
  서명을 대신합니다
- **모든 항목에 답할 필요는 없습니다.** 쓰는 사람이 급한 것은 🔴, 확인
  요청은 🟡, **참고용(답변 불필요)은 📎** 로 표시합니다. 답이 꼭 필요한
  것은 문서 끝에 표로 모읍니다
- 해결된 항목은 제목에 `[해결]` 을 붙이고 **지우지 않습니다** — 왜 그렇게
  결론 났는지가 기록으로 남아야 합니다
- **왕복이 두 번 이상 필요해 보이면 md 로 계속하지 말고 GitHub Issue 를
  파세요.** 이슈에는 댓글·알림·@멘션이 있습니다. 문서에는 이슈 번호만
  남깁니다 (`→ 논의는 #12`)
- **Claude 에게 물을 것**이 있으면: 질문을 문서(또는 `inbox/개인/<이름>/`)에
  같은 인용 블록으로 적고, Claude 세션에서 경로를 주며 "이 파일의 질문에
  답해줘" 하면 됩니다. Claude 도 같은 형식으로 답을 달아 커밋합니다
