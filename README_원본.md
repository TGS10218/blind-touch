# ROKEY_P1_B2 — BLIND TOUCH

두산로키 부트캠프 프로젝트 1 - B2 조 협동로봇 프로젝트입니다.

현재 구현·열린 위험·시연 체크리스트는 [docs/current-status.md](docs/current-status.md)를 먼저 보세요.

## BLIND TOUCH

**카메라를 쓰지 않습니다.** 로봇이 하나씩 눌러보고, 밀리는 힘의 모양만으로
불량을 가려냅니다.

겉으로 멀쩡해 보이는 개체도 눌러보면 다릅니다 — 처음 움직이기 시작할 때의
저항(break-loose), 밀리는 동안의 평균 저항(glide), 그 저항이 떨리는
폭(ripple). 사람이 손으로 만져 "이건 뻑뻑하다" 를 아는 것과 같은 판단을,
힘–변위 곡선과 세 개의 숫자로 남깁니다.

눈을 감고 만져서 찾아낸다 — 그래서 BLIND TOUCH 입니다.

강사님의 `ws_cobot_pjt` 구조를 기준으로 잡았습니다. 이 레포는 **프로젝트 폴더**이고,
두산 설치 패키지가 들어가는 `ros2_ws`는 각자 로컬에 따로 둡니다(레포에 포함하지 않습니다).

## 디렉토리 구조

```
ROKEY_P1_B2/                  <- 프로젝트 루트 (강사님의 ws_cobot_pjt)
├── docs/                     <- 프로젝트 문서 (설정, 회의, 조사 내용)
├── ws_cobot1/                <- ROS 2 프로젝트 워크스페이스
│   ├── doc/                  <- 실행 방법, 설정 정리
│   └── src/                  <- 우리가 만드는 ROS 2 패키지
│       ├── m0609_syringe_inspection/ <- **현재 BLIND TOUCH 검사 원본**
│       ├── m0609_force_log_test/      <- 실기 곡선 수집·시각화
│       ├── m0609_picknplace/          <- 교육/실습용 pick and place
│       └── syringe_inspection/        <- 레거시·리플레이 보조
├── ws_dsr/                   <- RG2 그리퍼 연동 로봇 실행환경
│   └── src/                  <- 외부 패키지 클론 위치 (git 무시)
├── backend/                  <- FastAPI 백엔드·ROS 브리지·SQLite
│   └── app/
├── frontend/                 <- 웹 프론트엔드
│   ├── public/
│   └── src/
├── docker/                   <- Dockerfile, compose
├── DartPlatform/             <- DART Platform 설치 폴더 (git 무시)
├── inbox/                    <- 밖에서 받아온 것 임시 보관 (git 무시)
└── .github/                  <- PR 템플릿·CI
```

## inbox — 자료 올리고 Claude와 같이 보는 곳

[`inbox/`](inbox/)는 **각 팀원이 자기 의견·문서·파일을 자유롭게 올려서 Claude와
상호작용하는 폴더**입니다. 회의 메모, 조사한 내용, 강사님이 준 PDF, 설계 아이디어,
"이거 어떻게 생각해?" 싶은 초안 — 뭐든 올리면 됩니다. 형식도 자유입니다.

```
inbox/
├── 개인/<이름>/      각자 자유롭게. 초안, 메모, 받은 자료
└── 주제/<안건>/      안건 하나에 여러 명의 의견을 모을 때
```

올려두면 팀원끼리 공유되고, 필요할 때 Claude에게 경로를 주고 읽히면 됩니다.

```
inbox/주제/hmi-화면구성/ 읽고 의견 정리해줘
inbox/개인/임재범/스펙.pdf 3~5페이지만 요약해줘
```

**올려두는 것만으로 Claude가 알아서 읽지는 않습니다.** 세션마다 레포를 새로 받기
때문에 파일이 있다는 것 자체를 모릅니다. 읽어야 할 때 말해주세요.

올릴 수 있는 형식은 `.md` `.txt` `.pdf` `.csv` 와 이미지입니다. 한글·PPT 같은 오피스
파일과 압축파일, 실수로 클론한 레포는 자동으로 걸러지니 **PDF로 내보내서 올려주세요.**
자세한 내용은 [`docs/inbox.md`](docs/inbox.md)를 보세요.

워크스페이스가 `ws_cobot1`과 `ws_dsr` 둘로 나뉩니다. `ws_dsr`은 두산 패키지와 RG2
그리퍼를 클론해서 로봇을 띄우는 실행환경이고, `ws_cobot1`은 우리가 작성하는 코드입니다.
빌드도 각각 그 폴더 안에서 합니다.

## 웹 관제 (HMI) — 브라우저로 로봇·검사 제어

마스터 PC에서 서버 하나만 떠 있으면, **팀원 누구나 브라우저로** 검사 곡선·판정을
보고 로봇을 제어할 수 있습니다. SSH 필요 없습니다.

**접속** (Tailscale 켜진 노트북에서):

```
http://100.86.182.106:8000
```

**할 수 있는 것**: 실시간 힘–변위 곡선 · OK/NG 판정 · 검사 이력 조회 ·
브링업/검사 노드 기동·정지 · 홈 이동·조그·데모 모션 · 로봇 자세/힘 실시간 표시 ·
긴급 정지. 로봇 없이 화면만 볼 때는 본인 노트북에서 `USE_ROS=0 ./scripts/run_web.sh`.

**마스터 PC에서 서버 올리기** (안 떠 있을 때만 — `Address already in use` 면 이미 떠 있는 것):

```bash
tailscale ssh rokey@100.86.182.106
tmux attach -t demo || tmux new -s demo   # 세션에서 돌려야 SSH 끊겨도 유지됩니다
cd ~/ROKEY_P1_B2 && git pull origin main
./scripts/run_web.sh                       # ROS·ws_dsr 자동 소싱. Ctrl+B, D 로 빠져나오기
```

> **안전**: 실기(real) 기동은 슬랙 공지 + 현장에 E-Stop 누를 사람이 있을 때만.
> 웹의 긴급 정지는 소프트웨어 정지라 물리 E-Stop을 대체하지 않습니다.
> 실습 1·2·3 버튼은 재티칭 전까지 **virtual 전용**입니다.

자세한 사용법·데이터 저장 위치·백업은 [`docs/web-hmi.md`](docs/web-hmi.md),
API 는 [`backend/README.md`](backend/README.md) 를 보세요.

## 환경

- Ubuntu 24.04
- ROS 2 Jazzy
- colcon

## 시작하기

### 1. 클론

```bash
git clone https://github.com/jaebeom/ROKEY_P1_B2.git
cd ROKEY_P1_B2
```

### 2. 로봇 실행환경 (`ws_dsr`)

외부 패키지라 레포에 포함되어 있지 않습니다. 각자 클론해야 합니다.
자세한 내용은 [`ws_dsr/README.md`](ws_dsr/README.md)를 보세요.

### 3. 프로젝트 워크스페이스 (`ws_cobot1`) 빌드

```bash
source /opt/ros/jazzy/setup.bash
cd ws_cobot1
rosdep install --from-paths src --ignore-src -r -y
colcon build --symlink-install
source install/setup.bash
```

각 워크스페이스의 `build/`, `install/`, `log/`는 `.gitignore`에 있어 커밋되지 않습니다.
각자 로컬에서 생성됩니다.

빌드가 꼬이면 지우고 다시 빌드하세요.

```bash
rm -rf build install log
colcon build --symlink-install
```

### 새 패키지 만들기

```bash
cd ws_cobot1/src

# Python 패키지
ros2 pkg create --build-type ament_python <패키지명>

# C++ 패키지
ros2 pkg create --build-type ament_cmake <패키지명>
```

특정 패키지만 빌드할 때:

```bash
colcon build --symlink-install --packages-select <패키지명>
```

## 문서

곁가지 내용은 [`docs/`](docs/)에 모읍니다. 목록은 [`docs/README.md`](docs/README.md) 참고.

프로젝트 요구사항·설계·테스트는 [`docs/requirements.md`](docs/requirements.md)에 있습니다.
요구사항 ID(FR·NFR·SAF 등)와 그것을 구현한 함수, 테스트 케이스가 표로 연결되어 있으니
새 기능을 만들기 전에 해당 ID가 있는지 먼저 보고, 없으면 추가하고 시작하세요.

## 협업 방식

이 레포는 private 레포이고, 팀원은 콜라보레이터로 초대되어 있습니다
(`Settings → Collaborators → Add people`에서 GitHub 아이디 또는 가입 이메일로 초대,
초대를 수락해야 활성화됩니다).

**작업은 항상 브랜치를 파고 PR로 머지합니다. `main`에 직접 push하지 않습니다.**

```bash
git switch main && git pull origin main
git switch -c feature/내작업
# 작업 후
git add <변경한 파일>
git commit -m "feat: 작업 내용"
git push -u origin feature/내작업
# GitHub에서 PR 생성 → 리뷰 → merge
```

브랜치 이름 규칙, 커밋 메시지 형식, 충돌 해결, 커밋하면 안 되는 파일 등
자세한 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 읽어주세요.

> 무료 플랜 private 레포에서는 브랜치 보호(Branch protection)와 Ruleset을 쓸 수 없어서
> GitHub이 `main` 직접 push나 force push를 막아주지 못합니다. 규칙으로 지켜야 합니다.
> GitHub Education 학생 인증을 받으면 Pro가 무료로 붙어 브랜치 보호를 켤 수 있습니다.

## 조원

| 이름 | 반·번호 | GitHub | 초대 이메일 | 역할 | 담당 |
| --- | --- | --- | --- | --- | --- |
| 이원호 | 5반 09180 | @TGS10218 | nitrouriah92@gmail.com | **팀장** | 미정 |
| 임재범 | 2반 09025 | @jaebeom | l.jaebeom@gmail.com | 레포 관리 | 미정 |
| 박성은 | 3반 09089 | @pcpcsm2 | pcpcsm2@gmail.com | | 미정 |
| 한현준 | 2반 09037 | @barlide | alqp201@gmail.com | | 미정 |

<!-- 담당이 정해지면 위 표의 '담당' 칸을 채워주세요. -->

### 콜라보레이터 현황

**조원 4명 전원 등록 완료** (소유자 1명 + 콜라보레이터 3명).
`@barlide`, `@pcpcsm2`, `@TGS10218` 모두 초대를 수락했습니다.

조원이 추가되면 `Settings → Collaborators → Add people`에서 GitHub 아이디 또는
가입 이메일로 초대하고, 본인이 수락하면 접근 권한이 생깁니다.
`Pending Invite` 상태가 오래 남아 있으면 그 이메일이 해당 GitHub 계정에
등록된 주소가 맞는지 확인해보세요.
