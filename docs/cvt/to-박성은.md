# to. 박성은님 (@pcpcsm2)

`main` 에 뭐가 들어와 있는지와, **어디에 손대면 되는지**를 정리했음.
화공 전공이시고 ROS 는 새로 배우시는 중이라, 용어는 풀어서 썼음.

- 기준 `main`: `4b4f32b`
- 성은님 브랜치: `feature/pse` — `main` 에 머지 완료 (미머지 커밋 없음)
- 마지막 갱신: 2026-08-22

---

## 1. 지금까지 하신 것

`inbox/` 에 자료를 모아주셨고 PR #5 로 머지됐음.
그 자료들이 지금 프로젝트의 출발점임 — 촉각 품질검사 제안서가
`docs/requirements.md` 의 근거가 됐음.

---

## 2. 최신 상태로 맞추기

```bash
cd ~/ROKEY_P1_B2      # 각자 클론한 경로
git switch main
git pull
```

`feature/pse` 는 이미 머지됐으니 지워도 됨.

```bash
git branch -d feature/pse
```

---

## 3. 로봇 없이 화면 띄워보기

**여기부터 해보시면 프로젝트가 뭘 하는 건지 한눈에 들어옵니다.**
로봇도 ROS 도 필요 없음 — 합성 데이터로 돎.

```bash
./scripts/run_web.sh
```

브라우저에서 `http://localhost:8000` 을 열면:

1. 막대가 차오릅니다 → 로봇이 주사기 플런저를 향해 **내려가는 중**
2. 막대가 초록이 됨 → **닿았습니다.** 이 높이가 측정의 기준점
3. 곡선이 그려집니다 → **누르면서 잰 힘**. 이게 검사 결과임
4. OK / 경계 / NG 판정이 뜸

이 네 단계가 우리 프로젝트 전부임. 나머지는 이걸 로봇으로,
여러 개, 안전하게 하는 이야기임.

---

## 4. 무엇을 재는 것인가 (화공 쪽이 강한 부분)

주사기 플런저를 일정 속도로 밀면서 **힘–변위 곡선**을 얻고, 세 가지를 봄.

| 지표 | 무엇 | 뭘 뜻하나 |
| --- | --- | --- |
| ① Break-loose | 처음 움직이기 시작할 때의 힘 피크 | 정지마찰. 너무 크면 환자가 못 누름 |
| ② Glide | 등속 구간 평균 힘 | 미끄러짐 저항. **실리콘 코팅 상태** |
| ③ 변동폭 p-p | 등속 구간 최대−최소 | 떨림. 이물질·긁힘이 여기 나타남 |

코드는 `ws_cobot1/src/syringe_inspection/syringe_inspection/metrics.py` 한
파일이고, **ROS 없이 그냥 파이썬으로 돌아갑니다.**

```bash
cd backend
python3 -m pytest ../ws_cobot1/src/syringe_inspection/test/test_metrics.py -v
```

여기 관리한계(합격 기준)를 어떻게 잡느냐가 판정을 좌우함 —
정상품 여러 개의 평균 ± 3σ 로 잡습니다. **화공 쪽 감각이 필요한 부분**이라
값이 이상해 보이면 말씀해바람.

---

## 5. 손대기 좋은 곳

지금 비어 있고, ROS 를 몰라도 되는 것들임.

| 무엇 | 어디 | 왜 |
| --- | --- | --- |
| 불량 시나리오 검증 | `test_metrics.py` | 코팅 부족·이물질이 곡선에 어떻게 나타나야 하는지. 지금은 제가 가정으로 만든 합성 곡선뿐임 |
| 관리한계 근거 | `docs/requirements.md` | 왜 3σ 인지, 실제 주사기 규격(ISO 7886 등)과 맞는지 |
| 불량 유형 정의 | `docs/` | 5가지 분류(양품/재활용 2종/폐기 2종)의 **판정 근거**. 지금은 힘 지표만 보는데, 화공 관점에서 더 봐야 할 게 있는지 |

---

## 6. 브랜치 쓰는 법

`main` 에 직접 올리지 말고 브랜치를 파바람.

```bash
git switch main && git pull
git switch -c feature/pse-<무엇>          # 예: feature/pse-metrics-test
# ... 작업 ...
git add -A
git commit -m "test: 코팅 부족 시나리오 추가"
git push -u origin feature/pse-<무엇>
```

그 다음 GitHub 에서 **Pull Request** 를 올리시면 제가 봄.
자세한 건 [CONTRIBUTING.md](../CONTRIBUTING.md).

> **웹에서 파일 업로드로 올리셔도 됨** (지금까지 하신 방식).
> 다만 코드는 브랜치+PR 쪽이 되돌리기 쉬워서 안전함.

---

## 7. 최근 바뀐 것 중 알아두실 것

| 무엇 | 성은님께 미치는 영향 |
| --- | --- |
| `inbox/` 에 오피스 파일 차단 | PDF·이미지는 됨. xlsx·pptx 는 레포가 무거워져서 막았습니다 |
| 검사 이력 DB 자동 백업 | 하루 1회 `db-backup` 브랜치로. 신경 안 쓰셔도 됨 |
| 웹에서 로봇 조작 가능해짐 | **실기 모드는 조심.** 웹 버튼으로 진짜 로봇이 움직임 |

---

## 8. 막히면

- ROS 용어가 안 잡히면 [`ws_cobot1/doc/README.md`](../ws_cobot1/doc/README.md)
- 마스터 PC 접속은 [`remote-access.md`](remote-access.md)
- 그 외엔 그냥 물어볼 것. 모르는 게 당연한 단계임
