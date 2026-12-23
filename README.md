# BLIND TOUCH

ROS2와 협동로봇 M0609을 활용한 실린지 상태 검사 자동화 공정 시스템 구현 프로젝트입니다.

현재 구현·열린 위험·시연 체크리스트는 [docs/current-status.md](docs/current-status.md)를 먼저 보세요.

## BLIND TOUCH 소개

**카메라를 쓰지 않습니다.** 로봇이 하나씩 눌러보고, 밀리는 힘의 모양만으로
불량을 가려냅니다.

겉으로 멀쩡해 보이는 개체도 눌러보면 다릅니다 — 처음 움직이기 시작할 때의
저항(break-loose), 밀리는 동안의 평균 저항(glide), 그 저항이 떨리는
폭(ripple). 사람이 손으로 만져 "이건 뻑뻑하다" 를 아는 것과 같은 판단을,
힘–변위 곡선과 세 개의 숫자로 남깁니다.

눈을 감고 만져서 찾아낸다 — 그래서 BLIND TOUCH 입니다.

이 레포는 **프로젝트 폴더**이고,
패키지가 들어가는 `ros2_ws`는 로컬에 따로 둡니다(레포 X).

## 디렉토리 구조

```
ROKEY_P1_B2/                  <- 프로젝트 루트 (ws_cobot_pjt)
├── docs/                     <- 프로젝트 문서 (설정, 회의, 조사 내용)
├── ws_cobot1/                <- ROS 2 프로젝트 워크스페이스
│   ├── doc/                  <- 실행 방법, 설정 정리
│   └── src/                  <- 커스텀 ROS 2 패키지
│       ├── m0609_syringe_inspection/ <- 현재 BLIND TOUCH 검사 원본
│       ├── m0609_force_log_test/      <- 실기 곡선 수집·시각화
│       ├── m0609_picknplace/          <- pick and place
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

## 웹 관제 (HMI) — 브라우저로 로봇·검사 제어

마스터 PC에서 서버 하나만 떠 있으면, **누구나 브라우저로** 검사 곡선·판정을
보고 로봇을 제어할 수 있습니다. SSH 필요 없습니다.

**접속** (With Tailscale):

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