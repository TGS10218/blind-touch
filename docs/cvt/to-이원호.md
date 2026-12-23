# to. 이원호님 (@TGS10218)

웹 UI 설계를 맡으시기로 해서, **화면이 지금 어떤 상태인지**와
**손대실 때 알아야 할 제약**을 정리했음.

- 기준 `main`: `4b4f32b`
- 원호님 브랜치: `feature/lwh` — `main` 에 머지 완료 (미머지 커밋 없음)
- 마지막 갱신: 2026-08-22

> 도구는 생성 도구 쓰셔도 됨. 아래 내용은 도구와 무관하게
> **화면과 파일 구조만** 설명함.

---

## 1. 먼저 볼 것

**[`task-ui-design.md`](task-ui-design.md)** — UI 설계 과제 문서임.
그 한 장이면 어떤 도구로도 시작할 수 있게 썼음.

이 문서는 그 뒤로 **화면에 실제로 뭐가 붙었는지**를 알려드리는 용도임.

---

## 2. 지금 화면에 있는 것

`http://<마스터PC>:8000` 에서 보이는 것들임.
합성 데이터로도 도니까 **로봇 없이 노트북에서 그대로 띄워보실 수 있음.**

```bash
git pull
./scripts/run_web.sh          # ROS 없어도 뜹니다 (합성 곡선)
```

| 영역 | 무엇 | 파일 |
| --- | --- | --- |
| 헤더 | 모드·상태 칩, 시작/정지, 긴급 정지 | `index.html` 상단 |
| 접촉 탐색 게이지 | 하강 중 \|ΔFz\| 막대. 근접(주황)→접촉(초록)→미접촉(빨강) | `app.js` `showForce/showContact` |
| 힘–변위 곡선 | Canvas 2D. 관리한계 밴드, 변위 원점 표시선 | `app.js` `draw()` |
| 판정 패널 | 3지표 + 접촉 Z + 판정 | `app.js` `showResult()` |
| 검사 이력 | 최근 40건, 누르면 저장된 곡선 다시 보기 | `app.js` `loadHistory/review` |
| 운전 패널 | 브링업·검사 노드 tmux 기동/정지, 로그 | `app.js` 운전 패널 절 |
| 로봇 조작 | 조그·홈·누르기·데모, 자세 개략도 | `app.js` `drawRobot()` |
| 마우스 텔레옵 | 좌클릭 추종 + 휠 Z + 나침반, 그리퍼 버튼 | `app.js` 텔레옵 절 |
| 현재 위치 복사 | `posx()`/`posj()` 를 DRL 형식으로, 원클릭 복사 | `app.js` 하단 |

---

## 3. 손대실 때의 제약 — 이유가 있는 것들

**바꾸지 말라는 게 아니라, 바꾸려면 이유를 알고 바꾸시라는 뜻임.**

### 빌드 도구가 없음

`npm`, 번들러, 프레임워크 전부 안 씀. 파일 세 개가 전부임.

```
frontend/public/
  index.html    (199줄)
  style.css     (193줄)
  app.js       (1089줄)
```

**실습실이 오프라인일 수 있고** `node_modules` 를 레포에 안 넣기로 했음.
그래서 CDN 링크도 못 씀 — 폰트든 아이콘이든 외부에서 가져오는 건
현장에서 안 뜸.

React·Tailwind 로 다시 쓰고 싶으시면 **먼저 얘기해바람.** 08/28 데모까지
남은 시간과 오프라인 제약을 같이 봐야 함.

### 색은 토큰으로

`style.css` 맨 위 `:root` 에 색이 다 모여 있고, **명암 테마 둘 다** 정의돼
있음. 컴포넌트에서 색을 직접 쓰지 말고 토큰을 쓰시면 두 테마가 같이
따라옵니다.

```css
:root{ --ground:...; --surface:...; --ink:...; --accent:...; --ok:...; --ng:...; }
@media (prefers-color-scheme:dark){ :root{ /* 같은 이름만 다시 정의 */ } }
```

### 판정 색은 의미가 고정임

`--ok`(초록) / `--warn`(주황) / `--ng`(빨강) 은 **판정 결과 전용**임.
강조색(`--accent`)으로 쓰지 말아 바람 — 조작자가 색만 보고 합격/불량을
판단함.

### 곡선은 Canvas 직접 그리기

차트 라이브러리를 안 씀(오프라인 제약). `app.js` 의 `draw()` 가
격자·눈금·관리한계 밴드·곡선을 직접 그립니다. 여기 손대실 거면
말씀해바람 — 좌표 변환이 얽혀 있음.

---

## 4. 최근에 바뀐 것 (원호님이 마지막으로 보신 뒤)

| 언제 | 무엇 | UI 영향 |
| --- | --- | --- |
| 08/21 | 접촉 탐색 게이지 추가 | 곡선 위에 막대 하나 생김 |
| 08/21 | 운전 패널·로봇 조작·자세 개략도 | 화면 아래쪽이 길어짐 |
| 08/21 | 마우스 텔레옵 + 나침반 + 그리퍼 버튼 | 텔레옵 카드 신설 |
| 08/22 | 텔레메트리를 HTTP 폴링 → WebSocket | 화면은 그대로, 값이 더 부드러움 |
| 08/22 | 상수를 `/api/config` 로 서버에서 받음 | 숫자를 JS 에 박지 말 것 |

**마지막 항목이 중요함.** 화면에 쓰는 수치(작업 범위, 임계치 등)를
`app.js` 에 직접 쓰면 서버 값과 갈라집니다. `/api/config` 에서 받아 쓸 것.

---

## 5. 화면이 지금 못 하는 것 — 설계 여지

디자인하실 때 참고하시라고 적습니다.

- **5코드 판정으로 바뀜.** 지금은 ok/margin/ng 3단계인데, 곧
  양품 / 재활용(코팅·피크) / 폐기(이물·파손) **5가지 + 배출 목적지**로
  넓어집니다. 색과 라벨 체계를 5개로 설계해두시면 좋습니다
- **트레이 화면이 없음.** 4×4 슬롯 중 어디가 검사됐고 어디가 비었는지
  보여주는 게 필요함
- 좁은 화면(태블릿) 레이아웃을 안 봤음
- 알람·오류 이력 화면이 없음

---

## 6. 브랜치

`feature/lwh` 는 이미 `main` 에 다 들어갔음. 새로 시작하실 때:

```bash
git fetch origin
git switch -c feature/lwh-ui origin/main
# ... 작업 ...
git push -u origin feature/lwh-ui
```

`main` 직접 push 는 하지 말아바람 ([CONTRIBUTING.md](../CONTRIBUTING.md)).
PR 올려주시면 제가 봄.

---

## 7. 판정 코드가 하나 늘었습니다 — Code 5 `empty` (2026-08-27)

**빈 슬롯(실린지 없음)** 을 별도 코드로 뺐습니다. 화면 쪽에 **바로 깨지는 것은
없지만, 지금은 빨간 NG 로 보임.**

### 왜 늘렸나

예전에는 빈 슬롯이 **Code 2(조립 불량)** 로 떨어졌습니다. 아무것도 안 닿으니
`break_loose` 가 0 에 가깝고 그게 하한(3.0N)에 걸렸기 때문임. 지표만 보면
그럴듯한데 로봇 동작이 둘 다 위험했음.

1. 배출 대상이 되어 **허공을 집으러 내려갑니다.** 파지 깊이가 1단계 `stop_z` 에
   매여 있는데(`inspection_node.py` 의 `grip_dz = stop_z - 20`), 빈 슬롯은
   가압이 하강 한계(−127.69mm)까지 가므로 −147.69mm 임
2. 강제 조립 대상(`force_assembly_codes: [2]`)이라 **빈 슬롯 바닥을 35→45N 으로
   누릅니다**

### 화면에서 지금 어떻게 보이나

`backend/app/node_contract.py` 는 모르는 코드를 **안전한 쪽으로 떨어뜨립니다** —
그래서 예외는 안 나고, 대신 이렇게 보임.

| 위치 | 지금 동작 | 근거 |
| --- | --- | --- |
| `severity(code=5)` | `"ng"` (빨강) | `node_contract.py` 의 `severity()` — `is_ok`/`is_recycle`/`is_discard` 가 전부 False 라 마지막 `return "ng"` 로 떨어집니다 |
| `bucket(5)` | `discard` | 같은 파일 `bucket()` — "모르는 코드는 안전한 쪽인 discard 로" |
| `/api/config` 판정 라벨 | `"empty"` 가 **자동으로 포함**됨 | `verdict_labels()` 가 `CODE_NAMES.values()` 를 그대로 씀 |

즉 **라벨은 이미 내려가고 있고, 색만 빨강**임.

### 확인하는 법

```bash
cd backend && python -m pytest -q          # 통과해야 정상입니다
python3 -c "
from app import node_contract as nc
print('severity(5) =', nc.severity(code=5))
print('bucket(5)   =', nc.bucket(5))
print('labels      =', nc.verdict_labels())
"
```

### 원호님 판단이 필요한 것

빈 슬롯은 **불량이 아니라 부재**임. 노드 쪽에서는 그렇게 다룸 —
`contract.is_ng(5)` 가 `False` 이고, 배출을 타지 않고 바로 보충 대상이 됨
(`process_manager.record_result` 가 슬롯을 `EMPTY` 로 둠).

화면에서도 NG 로 세지 않으려면 `node_contract.py` 에 `is_empty` 분기를 하나
넣으시면 됨. **그 파일은 웹 레인이라 제가 손대지 않았음**(담당자.md §1).
등급을 새로 만들지, 기존 `ok`/`margin`/`ng` 중 하나에 붙일지는 화면 설계
문제라 원호님 몫으로 남김.

- 노드 쪽 계약: `ws_cobot1/src/m0609_syringe_inspection/m0609_syringe_inspection/contract.py`
  의 `CODE_EMPTY` · `is_empty()` · `DEST_NONE`
- 회귀 테스트: `ws_cobot1/src/m0609_syringe_inspection/test/test_empty_slot.py`
