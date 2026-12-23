# .bashrc 설정

터미널을 열 때마다 ROS 환경을 매번 손으로 치지 않도록 `~/.bashrc`에 넣어둡니다.
**조별 `ROS_DOMAIN_ID`를 여기서 정합니다.** 이걸 안 맞추면 옆 조 토픽이 섞입니다.

도메인 ID 할당과 동시 사용 규칙은 [`network-setup.md`](network-setup.md)에 있습니다.

## 0. 지금 상태 확인

먼저 뭐가 이미 설정돼 있는지 봅니다.

```bash
echo $ROS_DISTRO          # jazzy 가 나와야 정상. 비어 있으면 ROS를 source 안 한 것
echo $ROS_DOMAIN_ID       # 비어 있으면 0 (기본값)으로 동작 중
grep -n 'ROS_DOMAIN_ID\|/opt/ros' ~/.bashrc    # 이미 들어간 줄이 있는지
```

`grep`에 이미 뭔가 나오면 **중복으로 또 넣지 마세요.** 아래 3번 대신 그 줄을 고칩니다.

## 1. 백업

```bash
cp ~/.bashrc ~/.bashrc.bak
```

`.bashrc`가 깨지면 새 터미널이 정상적으로 안 뜹니다. 한 줄이니 그냥 하세요.

## 2. 내 도메인 ID 확인

| 조 | 조별 ID | 개인 분리 |
| --- | --- | --- |
| A-1 | 10 | 11, 12, 13, 14 |
| A-2 | 20 | 21, 22, 23, 24 |
| A-3 | 30 | 31, 32, 33, 34 |
| A-4 | 40 | 41, 42, 43, 44 |
| B-1 | 50 | 51, 52, 53, 54 |
| **B-2 (우리)** | **60** | **61, 62, 63, 64** |
| B-3 | 70 | 71, 72, 73, 74 |
| B-4 | 80 | 81, 82, 83, 84 |

우리 조는 **60**입니다. 조원 각자 번호는 [`network-setup.md`](network-setup.md#ros_domain_id)를 보세요.

- 혼자 시뮬레이터 돌릴 때 → 개인 번호 (61~64)
- 조끼리 토픽을 주고받아야 할 때 → 다 같이 **60**

## 3. .bashrc 열어서 추가

편집기로 열거나,

```bash
gnome-text-editor ~/.bashrc
```

붙여넣기가 귀찮으면 한 번에 덧붙여도 됩니다. (`ROS_DOMAIN_ID` 값만 자기 번호로 바꾸세요)

```bash
cat >> ~/.bashrc <<'EOF'

# ---- ROKEY P1 B2 ----
source /opt/ros/jazzy/setup.bash
export PYTHONPATH=$PYTHONPATH:$HOME/ws_cobot_pjt/ws_dsr/install/dsr_common2/lib/dsr_common2/imp
export ROS_DOMAIN_ID=62
alias sod='source ~/ws_cobot_pjt/ws_dsr/install/setup.bash'
EOF
```

> **`sudo`로 열지 마세요.** `~/.bashrc`는 내 파일이라 `sudo`가 필요 없습니다.
> `sudo`로 편집기를 띄우면 홈 디렉토리에 root 소유 설정 파일이 생겨서 나중에
> 권한 오류가 납니다. 이미 그렇게 했다면 `sudo chown -R $USER:$USER ~/.bashrc ~/.config`.

### 경로 주의

위 경로는 **강사님 마스터 PC 기준(`~/ws_cobot_pjt/`)** 입니다.
본인 노트북에 이 레포를 `~/ROKEY_P1_B2`로 클론했다면 그쪽으로 바꾸세요.

```bash
export PYTHONPATH=$PYTHONPATH:$HOME/ROKEY_P1_B2/ws_dsr/install/dsr_common2/lib/dsr_common2/imp
alias sod='source ~/ROKEY_P1_B2/ws_dsr/install/setup.bash'
```

`PYTHONPATH`와 `sod`는 **`ws_dsr` 빌드가 끝나서 `install/`이 생긴 뒤에**
의미가 있습니다. 빌드 전에 넣어도 에러는 안 나지만 없는 경로를 가리킵니다.
빌드는 [`../ws_dsr/README.md`](../ws_dsr/README.md) 참고.

## 4. 적용

```bash
source ~/.bashrc
```

## 5. 확인

```bash
echo $ROS_DOMAIN_ID       # 자기 번호가 나와야 함
which ros2                # /opt/ros/jazzy/bin/ros2
alias sod                 # alias 등록 확인
```

`ws_dsr` 빌드까지 끝났다면:

```bash
sod
python3 -c "import DSR_ROBOT2; print('ok')"
```

## 자주 나오는 문제

### 새 터미널에서 값이 안 바뀐다

이미 열려 있던 터미널에는 적용되지 않습니다. `source ~/.bashrc`를 하거나 새 터미널을 여세요.

### `ros2 node list`에 남의 노드가 보인다

`ROS_DOMAIN_ID`가 겹친 것입니다. 서로 `echo $ROS_DOMAIN_ID`로 확인하세요.

### `.bashrc` 고친 뒤 터미널이 이상하다

백업으로 되돌립니다.

```bash
cp ~/.bashrc.bak ~/.bashrc && source ~/.bashrc
```

### 값을 잠깐만 다르게 쓰고 싶다

`.bashrc`를 고치지 말고 그 터미널에서만 바꿉니다.

```bash
export ROS_DOMAIN_ID=60      # 이 터미널에서만 유효
```
