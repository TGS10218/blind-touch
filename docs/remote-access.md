# 마스터 PC 원격 접속 가이드

두산 협동로봇(M0609) 관제용 마스터 PC에 원격으로 접속해서 ROS2 노드를 실행하는 방법입니다.

---

## 1. 이게 뭔가요?

실습실에 있는 **마스터 PC(MS-05)** 가 로봇 컨트롤러와 직접 연결되어 있습니다.
Tailscale이라는 VPN을 통해 **어디서든 이 PC에 접속해서 로봇을 조작**할 수 있습니다.

```
[팀원 노트북] --- Tailscale 터널 --- [마스터 PC] --- 유선 --- [로봇 컨트롤러]
   (집/카페)                        (실습실)              (M0609)
```

마스터 PC는 로봇망(192.168.1.x)에 물려 있고, 우리가 그 PC를 거쳐 로봇에 접근하는 구조입니다.

---

## 2. 최초 1회 설정

### 2-1. Tailscale 초대 수락

관리자(임재범님)가 보낸 초대 메일의 링크를 클릭하고, **본인 Gmail 계정**으로 로그인합니다.

> 초대 수락 후 관리자 승인이 필요합니다. 승인이 안 되면 접속되지 않으니 슬랙으로 알려주세요.

### 2-2. Tailscale 설치

**Ubuntu / Linux**
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

브라우저가 열리면 **초대 수락한 그 계정**으로 로그인합니다.

**macOS / Windows**
[tailscale.com/download](https://tailscale.com/download) 에서 앱 설치 후 로그인.

### 2-3. 라우트 수신 켜기 (Linux만)

Linux는 기본값이 꺼져 있어서 이 설정을 해야 로봇 웹 UI에 접근할 수 있습니다.

```bash
sudo tailscale set --accept-routes
```

> macOS / Windows / 모바일은 기본으로 켜져 있어 별도 설정이 필요 없습니다.

### 2-4. 확인

```bash
tailscale status | grep doosan
```

아래처럼 나와야 정상입니다.

```
100.86.182.106   doosan-master.taild9c18b.ts.net   tag:robot-master   linux
```

**IP가 `100.86.182.106`이 아니면** [5. 문제 해결](#5-문제-해결) 을 참고하세요.

---

## 3. 접속하기

### 3-1. 마스터 PC에 SSH 접속

```bash
tailscale ssh rokey@100.86.182.106
```

> **주의:** 일반 `ssh` 명령이 아니라 **`tailscale ssh`** 입니다.
> 일반 `ssh`로 접속하면 `tailnet policy does not permit you to SSH to this node` 에러가 납니다.
> `-v` 같은 옵션은 붙이지 마세요. (지원하지 않는 플래그입니다)

접속에 성공하면 프롬프트가 이렇게 바뀝니다.

```
rokey@MS-05:~$
```

### 3-2. 로봇 웹 UI 접속

브라우저 주소창에 직접 입력합니다. (Tailscale 켜져 있어야 함)

| 주소 | 장비 |
|---|---|
| `http://192.168.1.100` | 두산 컨트롤러 (DART-Platform) |
| `http://192.168.1.1` | OnRobot Compute Box (그리퍼) |

---

## 4. 로봇 실행하기

### 4-1. 기본 실행

마스터 PC에 SSH로 접속한 상태에서, **창 두 개**가 필요합니다.
브링업이 먼저 떠 있어야 노드가 붙습니다.

```bash
# 창 1 - 브링업. 여기서 Ctrl+C 를 누르면 안 됩니다
source ~/ws_cobot_pjt/ws_dsr/install/setup.bash
ros2 launch m0609_rg2_bringup bringup.launch.py mode:=real host:=192.168.1.100 model:=m0609
```

아래가 나와야 성공입니다. 이게 안 나오면 노드를 띄워도 소용없습니다.

```
[dsr_hw_interface2]: Connected to DRCF
[dsr_hw_interface2]: INITIAL AUTHORITY GRANTED !!!
[spawner]: Configured and activated dsr_controller2
```

```bash
# 창 2 - 노드
source ~/ws_cobot_pjt/ws_dsr/install/setup.bash
source ~/ROKEY_P1_B2/ws_cobot1/install/setup.bash
ros2 node list | grep dsr_controller2      # 보여야 다음으로
ros2 run m0609_picknplace picknplace_round
```

노드가 움직이기 직전에 **실행 속도를 묻습니다.** 처음 돌릴 때는 낮은 값(10~20)을
넣으세요. 자세한 내용은
[`../ws_cobot1/src/m0609_picknplace/README.md`](../ws_cobot1/src/m0609_picknplace/README.md) 참고.

### 4-2. tmux 사용 (권장)

SSH 세션이 끊기면 실행 중인 노드가 **함께 종료됩니다.** 로봇이 동작 중간에 멈출 수 있어요.
Wi-Fi 순단, 노트북 덮기, 터미널 닫기 모두 해당됩니다.

tmux를 쓰면 세션이 끊겨도 노드가 살아 있습니다.

```bash
# 세션 시작
tmux new -s robot

# 그 안에서 평소처럼 실행
source ~/ws_cobot_pjt/ws_dsr/install/setup.bash
ros2 run rokey simple_move

# 세션 유지한 채 빠져나오기
Ctrl+B 누른 뒤 D

# 나중에 다시 붙기
tmux attach -t robot
```

**팀 작업 팁:** 한 명이 `tmux new -s robot`으로 실행하면, 다른 사람이 `tmux attach -t robot`으로 같은 화면을 실시간으로 볼 수 있습니다. 디버깅할 때 유용합니다.

---

## 5. 문제 해결

### `tailnet policy does not permit you to SSH to this node`

일반 `ssh` 명령을 쓴 경우입니다. `tailscale ssh`로 다시 시도하세요.

그래도 안 되면 본인 계정이 접근 그룹에 없는 경우입니다. 슬랙으로 문의하세요.

### `flag provided but not defined: -v`

`tailscale ssh`는 `-v` 옵션을 지원하지 않습니다. 옵션 없이 실행하세요.

### `tailscale status`의 IP가 `100.86.182.106`이 아님

초대 수락 전 캐시가 남아 있는 경우입니다. 로그아웃 후 재로그인하세요.

```bash
sudo tailscale logout
sudo tailscale up
# 브라우저에서 본인 계정으로 로그인
sudo tailscale set --accept-routes
tailscale status | grep doosan
```

### 브라우저에서 `192.168.1.100`이 안 열림

Linux에서 `--accept-routes`를 안 켠 경우입니다.

```bash
sudo tailscale set --accept-routes
ip route | grep 192.168.1
```

`dev tailscale0`이 포함된 경로가 보여야 정상입니다.

### 아무것도 안 될 때 진단 정보

아래 3개 결과를 슬랙에 올려주세요.

```bash
tailscale status | head -3
tailscale status | grep doosan
ip route | grep 192.168.1
```

---

## 6. 안전 수칙

원격 접속으로 **실제 로봇이 물리적으로 움직입니다.** 조작자는 로봇 주변 상황을 볼 수 없습니다.

- **원격 실행 전 반드시 슬랙에 알리고**, 현장에 사람이 있는지 확인합니다.
- 웹 관제의 제어 버튼은 **운영자 토큰**이 있어야 눌립니다. 토큰은 슬랙 DM 으로
  받고, 개인 브라우저에만 넣습니다 — 공용 PC 브라우저에 남기지 않습니다
  (`localStorage` 에 저장됩니다). 자세한 것은
  [backend/README.md](../backend/README.md) "제어 API 인증".
- E-Stop을 누를 수 있는 사람이 현장에 있을 때만 실제 구동합니다.
- 현장에 아무도 없으면 **시뮬레이션(RViz/Gazebo)만** 사용합니다.
- 로봇 동작 반경 안에 사람·물체가 없는지 확인 후 실행합니다.

---

## 7. Git 사용 규칙

### 저장소 구성

**마스터 PC의 `~/ws_cobot_pjt` 는 git 저장소가 아닙니다.** 그냥 워크스페이스를
모아둔 폴더입니다. 여기서 `git pull` 하면 `fatal: not a git repository` 가 납니다.

| 경로 | 정체 | 우리 권한 |
|---|---|---|
| `~/ws_cobot_pjt/` | git 아님. 워크스페이스 모음 | — |
| `~/ws_cobot_pjt/ws_dsr/src/` | **강사님 레포** | **pull만** |
| `~/ROKEY_P1_B2/` | 팀 저장소 (ROKEY_P1_B2) | pull만 (아래 참고) |

우리가 작성하는 코드는 팀 저장소의 `ws_cobot1/src/` 아래에 있고, 마스터 PC에서는
`~/ROKEY_P1_B2/` 에 클론해서 씁니다. 두 워크스페이스가 서로 다른 경로에 있어도
ROS 2 오버레이는 정상 동작합니다.

```bash
# 강사님 업데이트 받기
cd ~/ws_cobot_pjt/ws_dsr/src
git pull                              # pull 전용

# 팀 코드 받고 빌드하기
cd ~/ROKEY_P1_B2 && git pull
cd ws_cobot1
colcon build --symlink-install --packages-select m0609_picknplace
```

#### 마스터 PC에 팀 저장소 클론하기 (최초 1회)

팀 저장소는 **private** 이라 인증이 필요합니다. 그런데 마스터 PC는 `rokey` 계정을
여러 명이 공유하므로, **개인 토큰을 저장하면 접속 가능한 모두가 그 계정으로
push할 수 있게 됩니다.** 그래서 **읽기 전용 배포 키**를 씁니다. 이 키로는 GitHub이
push 자체를 막습니다.

```bash
# 1) 마스터 PC에서 키 생성
ssh-keygen -t ed25519 -C "doosan-master read-only" -f ~/.ssh/rokey_p1_b2_ro -N ""
cat ~/.ssh/rokey_p1_b2_ro.pub
```

출력된 공개키를 GitHub 레포 **Settings → Deploy keys → Add deploy key** 에 등록합니다.
**"Allow write access" 는 체크하지 않습니다.**

```bash
# 2) SSH 설정
cat >> ~/.ssh/config <<'EOF'
Host github-rokey-p1-b2
  HostName github.com
  User git
  IdentityFile ~/.ssh/rokey_p1_b2_ro
  IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config

# 3) 클론 — ws_cobot_pjt 안에는 넣지 않습니다
cd ~
git clone --filter=blob:none --sparse github-rokey-p1-b2:jaebeom/ROKEY_P1_B2.git
cd ROKEY_P1_B2
git sparse-checkout set ws_cobot1 ws_dsr docs
```

`--filter=blob:none --sparse` 로 받으면 `inbox/` 의 강의자료 PDF(약 58MB)를 받지
않습니다. 로봇 돌리는 PC에는 필요 없는 자료입니다. 실제로 **54MB 대신 772KB** 만
받습니다. 자세한 내용은 [`inbox.md`](inbox.md) 의 "용량" 절을 보세요.

### 노드 실행 시 두 워크스페이스를 모두 소싱

`ws_dsr` 만 소싱하면 `DSR_ROBOT2` 모듈은 잡히지만 우리 패키지는 안 잡혀서
`Package 'm0609_picknplace' not found` 가 납니다.

```bash
source ~/ws_cobot_pjt/ws_dsr/install/setup.bash      # DSR_ROBOT2 모듈
source ~/ROKEY_P1_B2/ws_cobot1/install/setup.bash    # 우리 패키지
ros2 run m0609_picknplace picknplace_round
```

> 팀 저장소는 `main` 직접 push를 하지 않습니다. 브랜치를 파고 PR로 머지합니다.
> 자세한 규칙은 [CONTRIBUTING.md](../CONTRIBUTING.md) 참고.

### 마스터 PC에서는 push 금지

마스터 PC는 `rokey` 계정을 여러 명이 공유합니다.
여기에 GitHub 토큰을 저장하면 **접속 가능한 모든 사람이 그 계정으로 push할 수 있습니다.**

- 코드 작성·커밋·push → **본인 노트북에서**
- 마스터 PC → `git pull` → `colcon build` → `ros2 run` 만

배포 키는 읽기 전용이라 push 자체가 막혀 있지만, 개인 토큰을 따로 심지 마세요.

```bash
# 마스터 PC에서 실행 흐름
cd ~/ROKEY_P1_B2 && git pull          # 팀 레포, 배포 키로 pull 전용
cd ws_cobot1
colcon build --symlink-install --packages-select m0609_picknplace
source ~/ws_cobot_pjt/ws_dsr/install/setup.bash
source ~/ROKEY_P1_B2/ws_cobot1/install/setup.bash
ros2 run m0609_picknplace picknplace_round
```

---

## 8. 참고 정보

### 네트워크 구성

| 장비 | 로봇망 IP | Tailscale IP |
|---|---|---|
| 마스터 PC (MS-05) | 192.168.1.10 | 100.86.182.106 |
| 두산 컨트롤러 | 192.168.1.100 | (마스터 PC 경유) |
| OnRobot Compute Box | 192.168.1.1 | (마스터 PC 경유) |

로봇 컨트롤러와 그리퍼는 Tailscale을 설치할 수 없어, 마스터 PC가 **서브넷 라우터** 역할을 해서 중계합니다.

### 명령어 요약

```bash
# 접속
tailscale ssh rokey@100.86.182.106

# 상태 확인
tailscale status | grep doosan

# 라우트 수신 켜기 (Linux)
sudo tailscale set --accept-routes

# 재로그인
sudo tailscale logout && sudo tailscale up

# 로봇망 확인 (마스터 PC에서)
ip -br addr show enp4s0      # 192.168.1.10 이 UP 이어야 한다
ping -c2 192.168.1.100       # 로봇 컨트롤러

# 브링업이 떴는지
ros2 node list | grep dsr_controller2
```

> `enp4s0` 이 `NO-CARRIER` 면 랜선이 빠졌거나 로봇 컨트롤러 전원이 꺼진 것입니다.
> 소프트웨어로는 못 살리고 현장에서 확인해야 합니다.

---

문의: 슬랙 `#9기_실습1_b그룹_2조`
