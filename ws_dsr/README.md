# ws_dsr

RG2 그리퍼가 연동된 로봇 실행환경 워크스페이스입니다.
두산 패키지와 OnRobot 그리퍼 패키지를 여기에 클론해서 빌드합니다.

## 왜 레포에 없나

`src/` 아래 내용은 `.gitignore`로 제외되어 있습니다. **강사님 레포와 벤더 패키지가
들어가는 자리**라 우리가 관리할 대상이 아닙니다. 통째로 커밋하면 레포가 수백 MB로
불어나고, 강사님이 업데이트할 때마다 충돌이 납니다. 각자 클론해서 쓰세요.

**여기 있는 코드에는 push하지 않습니다. pull만 받습니다.**
우리가 작성하는 코드는 [`../ws_cobot1/src/`](../ws_cobot1/src/)에 둡니다.

| 위치 | 저장소 | 권한 |
| --- | --- | --- |
| `ws_dsr/src/rokey` | 강사님 레포 | pull만 |
| `ws_dsr/src/` 나머지 | 두산 / OnRobot 공식 | pull만 |
| `ws_cobot1/src/` | 팀 저장소 (이 레포) | pull / push |

## 설치

```bash
cd ws_dsr/src

# 강사님 배포 패키지
git clone <강사님_레포_주소> rokey

# 두산 로봇 패키지
git clone https://github.com/DoosanRobotics/doosan-robot2.git

# OnRobot RG2 그리퍼
git clone https://github.com/rokey-edu/onrobot_rg2.git
```

> **위 URL은 확인이 필요합니다.** 강사님 레포 주소는 아직 비어 있고, 두산·OnRobot도
> 부트캠프용으로 수정된 배포본(`DoosanBootcamInt1`)이 있으면 그것을 써야 합니다.
> 실제 주소를 아는 사람이 이 문서를 고쳐주세요.

브랜치는 **ROS 2 Jazzy**용을 받아야 합니다. Humble 브랜치를 받으면 빌드가 깨집니다.

## 강사님 업데이트 받기

```bash
cd ws_dsr/src/rokey
git pull
cd ../..
colcon build --symlink-install
```

## 빌드

```bash
source /opt/ros/jazzy/setup.bash
cd ws_dsr
rosdep install --from-paths src --ignore-src -r -y
colcon build --symlink-install
source install/setup.bash
```

## 실행

```bash
# 시뮬레이터
ros2 launch m0609_rg2_bringup bringup.launch.py mode:=virtual host:=127.0.0.1 model:=m0609

# 실물
ros2 launch m0609_rg2_bringup bringup.launch.py \
    mode:=real host:=192.168.1.100 model:=m0609
```

네트워크 설정은 [`../docs/network-setup.md`](../docs/network-setup.md)를 보세요.

### virtual 모드 준비 (DRCF 에뮬레이터)

**virtual 모드는 로컬에 DRCF 에뮬레이터가 떠 있어야 합니다.** 런치 파일이 `run_emulator`
프로세스로 알아서 띄워주는데, **docker 권한이 있어야** 성공합니다.

최초 1회 설정입니다.

```bash
# 1. Docker 엔진 설치 (아래 "Emulator installing failure" 절 참고)
# 2. 에뮬레이터 이미지 받기
cd ws_dsr/src/doosan-robot2
chmod +x ./install_emulator.sh
sudo ./install_emulator.sh          # doosanrobot/dsr_emulator:3.0.1 이미지 pull

# 3. docker 그룹 등록 — 이걸 해야 런치가 에뮬레이터를 자동으로 띄운다
sudo usermod -aG docker $USER
```

**3번 후에는 반드시 로그아웃했다 다시 로그인하세요.** `newgrp docker`는 그 셸에서만
적용돼서, 다른 탭에서 런치를 돌리면 또 `permission denied`가 납니다.

여기까지 하면 `ros2 launch` 한 줄로 끝납니다.

#### 수동으로 띄워야 할 때

docker 그룹 적용이 안 되는 상황이면 에뮬레이터를 먼저 직접 띄우면 됩니다.

```bash
cd ws_dsr/src/doosan-robot2/dsr_common2/bin
sudo ./run_drcf.sh 12345 m0609 dsr01
```

인자는 `<포트> <로봇모델> <네임스페이스>` 순서입니다. **인자 없이 실행하면 안 됩니다.**
`-p :12345` 처럼 호스트 포트가 빠진 잘못된 docker 명령이 만들어집니다.

컨테이너 이름은 `<네임스페이스>_emulator` 가 됩니다. 이미 떠 있으면 죽이고 다시 띄웁니다.

```bash
docker ps                    # dsr01_emulator 가 Up 이어야 함
ss -tlnp | grep 12345        # 포트가 열려 있어야 함
```

이 상태에서 런치를 돌리면 런치 쪽 `run_emulator`가 `permission denied`를 찍지만,
이미 떠 있는 컨테이너에 붙으므로 동작에는 문제가 없습니다.

### 정상 동작 확인

로그에 아래가 순서대로 나오면 성공입니다.

```
[dsr_hw_interface2]: Connected to DRCF
[dsr_hw_interface2]: INITIAL AUTHORITY GRANTED !!!
[dsr_hw_interface2]:     Emulator Mode
[controller_manager]: Successful initialization of hardware 'm0609'
[spawner]: Configured and activated joint_state_broadcaster
[spawner]: Configured and activated dsr_controller2
[gripper_virtual_node]: GripperVirtualNode ready — /onrobot/sendCommand
```

```bash
ros2 control list_controllers -c /dsr01/controller_manager   # -c 로 네임스페이스를 줘야 한다
ros2 topic echo /dsr01/joint_states
```

무시해도 되는 경고입니다.

- `Could not enable FIFO RT scheduling policy: Operation not permitted`
  — 실시간 스케줄링 권한. 시뮬레이터에서는 무관합니다.
- `Overrun detected! ... loop took 748 ms` — 컨트롤러 활성화 순간의 일회성 스파이크입니다.
  계속 반복되면 그때 확인하세요.

## ws_cobot1 과의 관계

`ws_dsr`이 로봇을 띄우고, `ws_cobot1`의 노드가 거기에 붙어서 동작합니다.
터미널 두 개를 쓰고, 각각 해당 워크스페이스를 source 해야 합니다.

```bash
# 터미널 1
source ws_dsr/install/setup.bash
ros2 launch m0609_rg2_bringup bringup.launch.py mode:=virtual host:=127.0.0.1 model:=m0609

# 터미널 2
source ws_dsr/install/setup.bash        # DSR_ROBOT2 모듈이 여기 있다
source ws_cobot1/install/setup.bash
ros2 run m0609_picknplace picknplace
```

## 빌드 문제 해결

### source 순서

**이 순서를 지켜야 합니다.** 대부분의 문제가 여기서 나옵니다.

```bash
source /opt/ros/jazzy/setup.bash      # 1. ROS 본체 — ros2 명령이 여기서 나온다
cd ws_dsr
colcon build --symlink-install        # 2. 빌드
source install/setup.bash             # 3. 워크스페이스 오버레이 — 빌드 성공 후에만
```

워크스페이스의 `install/setup.bash`는 **오버레이**라 ROS 본체를 대신하지 못합니다.
그것만 source 해서는 `ros2` 명령조차 없습니다.

### `ros2: command not found`

`/opt/ros/jazzy/setup.bash`를 안 읽은 것입니다.

```bash
source /opt/ros/jazzy/setup.bash
which ros2                            # /opt/ros/jazzy/bin/ros2 나와야 함
```

`ls /opt/ros/`에 `jazzy`가 없으면 ROS 자체가 설치되지 않은 것입니다.

> 문서의 명령 블록을 통째로 터미널에 붙여넣지 마세요. `###`으로 시작하는 줄은 주석으로
> 넘어가지만 그 아래 명령들이 전부 실행됩니다. 필요한 한 줄만 복사하세요.

### 빨간 `--- stderr:` 가 떠도 실패가 아닙니다

`dsr_hardware2`, `dsr_controller2` 빌드 중에 빨간 글씨가 길게 쏟아집니다. 대부분 경고입니다.

- `CMake Deprecation Warning` — `tl_expected` 패키지가 나중에 없어진다는 예고
- `-Wdeprecated-declarations` — 두산 DRFL API 이름 변경 예고 (`GetRobotState()` → `get_robot_state()`)
- boost bind 플레이스홀더 안내, 안 쓰는 변수 경고

colcon은 stderr로 나온 것을 경고든 에러든 빨갛게 찍습니다. **판단 기준은 마지막
`Summary` 줄입니다.**

```
Summary: 35 packages finished [8min 53s]     <- 성공 (failed/aborted 없음)
```

각 패키지도 `Finished <<<` 인지 `Failed <<<` 인지로 봅니다. 빨간 블록 바로 뒤에
`Finished <<< dsr_hardware2` 가 있으면 그 패키지는 정상 빌드된 것입니다.

`dsr_msgs2`가 5분 넘게 걸리는 것도 정상입니다. 메시지 코드를 생성하느라 그렇습니다.

### 빌드 후 확인

```bash
source install/setup.bash
export PYTHONPATH=$PYTHONPATH:~/ws_cobot_pjt/ws_dsr/install/dsr_common2/lib/dsr_common2/imp

ros2 pkg list | grep -E "m0609_rg2_bringup|rokey|dsr_common2"
```

### `import DSR_ROBOT2` 만 하면 AttributeError 가 납니다

```
AttributeError: 'NoneType' object has no attribute 'create_client'
```

**정상입니다. 버그가 아닙니다.** `DSR_ROBOT2`는 임포트되는 시점에 `DR_init.__dsr__node`에
들어 있는 노드로 서비스 클라이언트를 만듭니다. 노드를 먼저 넣지 않으면
`None.create_client()`가 되어 터집니다.

그래서 `python3 -c "import DSR_ROBOT2"` 같은 확인은 성립하지 않습니다. 확인하려면
노드를 먼저 만들어야 합니다.

```bash
python3 -c "
import rclpy, DR_init
DR_init.__dsr__id = 'dsr01'
DR_init.__dsr__model = 'm0609'
rclpy.init()
DR_init.__dsr__node = rclpy.create_node('check', namespace='dsr01')
import DSR_ROBOT2
print('DSR_ROBOT2 OK')
"
```

우리 노드에서도 같은 순서를 지켜야 합니다. `DR_init.__dsr__node = node` 를 먼저 하고
그 다음에 `from DSR_ROBOT2 import ...` 를 합니다.

### `Could not find a package configuration file provided by "control_msgs"` (등 의존 패키지)

의존 패키지가 시스템에 설치되지 않은 것입니다. `ament_cmake`와 달리 source 문제가
아니라 **apt 설치 문제**입니다.

```bash
sudo apt update
sudo apt install ros-jazzy-control-msgs
```

하나씩 잡으면 계속 나오니 `rosdep`으로 한 번에 처리하는 게 낫습니다.

```bash
sudo rosdep init        # 처음 한 번만. 이미 했으면 에러가 나도 무시
rosdep update
cd ws_dsr
rosdep install --from-paths src --ignore-src -r -y
```

### 한 패키지가 실패하면 나머지가 `Aborted` 로 뜬다

```
Failed   <<< dsr_mobile_wbc2 [1.54s, exited with code 1]
Aborted  <<< dsr_common2 [2.45s]
Aborted  <<< dsr_msgs2 [8.72s]
...
```

**`Aborted`는 그 패키지가 잘못된 게 아닙니다.** colcon이 하나 실패하면 나머지 빌드를
중단시키는 기본 동작입니다. 진짜 원인은 `Failed`로 표시된 것 하나뿐입니다.

전부 빌드해보고 어떤 게 진짜 문제인지 한 번에 보려면:

```bash
colcon build --symlink-install --continue-on-error
```

### `dsr_mobile_wbc2` 는 빼도 됩니다

모바일 매니퓰레이터(주행부 + 팔) 전신 제어 패키지라 고정형 M0609 + RG2 조합에는
쓰이지 않습니다. 의존성 때문에 계속 막히면 빼고 빌드하세요.

```bash
colcon build --symlink-install --packages-ignore dsr_mobile_wbc2
```

우리 작업에 필요한 것은 `m0609_rg2_bringup`, `dsr_common2`, `dsr_msgs2` 정도입니다.

### `Could not find a package configuration file provided by "ament_cmake"`

```
CMake Error at CMakeLists.txt:13 (find_package):
  By not providing "Findament_cmake.cmake" in CMAKE_MODULE_PATH this project
  has asked CMake to find a package configuration file provided by
  "ament_cmake", but CMake did not find one.
```

**ROS 2 환경을 source 하지 않고 `colcon build`를 돌린 것입니다.** 패키지가 전부
0.1초 만에 죽고 첫 `find_package`에서 실패하면 이 경우입니다. 코드 문제가 아닙니다.

```bash
echo $ROS_DISTRO                 # 비어 있으면 source 안 된 것
ls /opt/ros/                     # 설치된 배포판 확인

source /opt/ros/jazzy/setup.bash
cd ws_dsr
rm -rf build install log         # 실패한 잔재 정리
colcon build --symlink-install
```

매번 치기 번거로우면 `.bashrc`에 넣으세요.

```bash
echo 'source /opt/ros/jazzy/setup.bash' >> ~/.bashrc
```

### `DSR_ROBOT2` 모듈을 못 찾을 때

`dsr_common2`의 `imp` 폴더가 `PYTHONPATH`에 있어야 합니다.

```bash
export PYTHONPATH=$PYTHONPATH:~/ws_cobot_pjt/ws_dsr/install/dsr_common2/lib/dsr_common2/imp
```

**빌드가 성공한 뒤에 넣으세요.** `install/` 폴더가 생기기 전에 넣으면 없는 경로를
가리킵니다. `.bashrc`에 넣을 때도 마찬가지로 빌드 후에 확인하세요.

### 빌드가 계속 이상할 때

```bash
cd ws_dsr
rm -rf build install log
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install
```

`colcon build`는 `sudo` 없이 실행합니다. `sudo`로 한 번 돌리면 산출물 소유자가
root가 되어 다음 빌드가 권한 오류로 깨집니다.

## 실행 문제 해결

### virtual 모드인데 `Connection refused`

```
[dsr_hw_interface2]: Connecting failure.. retry...
Connect Failed Please check network state : Connection refused
DSRInterface::init() DRCF connecting ERROR!!!
[controller_manager]: Failed to initialize hardware 'm0609'
```

에뮬레이터가 안 떠 있는 것입니다. 위 [virtual 모드 준비](#virtual-모드-준비-drcf-에뮬레이터)를
보세요.

```bash
ss -tlnp | grep 12345        # 아무것도 안 나오면 에뮬레이터가 안 떠 있는 것
docker ps                    # dsr01_emulator 가 없으면 마찬가지
```

흔한 원인 두 가지입니다.

1. **`install_emulator.sh`는 이미지 다운로드만 합니다.** 실행이 아닙니다.
   `docker images`에 `doosanrobot/dsr_emulator`가 있어도 컨테이너는 별개입니다.
2. **docker 권한이 없어 런치가 에뮬레이터를 못 띄웠습니다.**
   런치 로그에 `[run_emulator-N] permission denied ... docker.sock` 이 있으면 이 경우입니다.
   `sudo usermod -aG docker $USER` 후 **로그아웃/재로그인**하세요.

### `Emulator installing failure... Please install docker engine first`

**DRCF 에뮬레이터는 Docker 컨테이너로 돌아갑니다.** Docker 엔진을 먼저 설치해야 합니다.

```bash
# 1. 충돌하는 옛 패키지 제거 (없으면 그냥 넘어감)
for pkg in docker.io docker-doc docker-compose docker-compose-v2 podman-docker containerd runc; do
  sudo apt-get remove -y $pkg
done

# 2. 저장소 등록
sudo apt-get update
sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update

# 3. 설치
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

# 4. 확인
sudo docker run hello-world
```

`hello-world`가 뜨면 에뮬레이터 설치를 다시 돌립니다.

```bash
cd ws_dsr/src/doosan-robot2
sudo ./install_emulator.sh
```

`sudo` 없이 `docker`를 쓰려면 그룹에 추가하세요. 로그아웃 후 다시 로그인해야 적용됩니다.

```bash
sudo usermod -aG docker $USER
newgrp docker        # 또는 로그아웃/재로그인
```

DRCF 이미지를 내려받으므로 인터넷 연결이 필요하고 시간이 걸립니다.
공식 문서: https://docs.docker.com/engine/install/ubuntu/

### RViz에 팔이 보이는데 안 움직인다

**RViz에 로봇이 보이는 것은 연결됐다는 뜻이 아닙니다.** URDF(`robot_description`)를
읽어서 모델만 그린 것이라, 컨트롤러가 하나도 안 올라와도 그림은 나옵니다.

연결 여부는 로그로 판단합니다.

```
[controller_manager]: Failed to initialize hardware 'm0609'          <- 실패
[spawner]: waiting for service .../list_controllers to become available...   <- 실패의 결과
```

하드웨어 초기화가 실패하면 컨트롤러 매니저가 안 올라오고, `spawner`가 그 서비스를
기다리며 무한 대기합니다. 실제로 붙었는지는 이렇게 확인합니다.

```bash
ros2 control list_controllers        # 컨트롤러 목록이 나와야 정상
ros2 topic echo /dsr01/joint_states  # 관절 값이 흘러야 정상
```

### 노드가 로그 한 줄 없이 멈춰 있을 때

`ros2 run` 했는데 아래까지만 나오고 더 진행이 없는 경우입니다.

```
_robot_id =dsr01
_robot_model =m0609
_srv_name_prefix =dsr_controller2/
_topic_name_prefix =dsr_controller2/
```

**여기까지는 정상입니다.** `DSR_ROBOT2` 모듈이 임포트되면서 찍는 초기화 로그이고,
`_robot_id` / `_robot_model` 이 채워져 있으면 모듈은 제대로 붙은 것입니다.

멈추는 이유는 그 다음 줄이 서비스 호출이기 때문입니다. DSR API는 전부 브링업이 올려준
서비스를 부르는데, `spin_until_future_complete` 에 타임아웃이 없어서 **서비스를 못 찾으면
응답을 기다리며 무한 대기**합니다. 로그를 찍기 전에 막히므로 아무것도 안 나옵니다.

> `m0609_picknplace` 의 두 노드는 `RobotOps.wait_for_controller()` 로 이 상황을 막아뒀습니다.
> 첫 API 호출 전에 컨트롤러 서비스를 최대 30초 기다리고, 못 찾으면 원인을 로그로 알리고
> 종료합니다. 즉 **우리 노드에서 완전히 무음으로 멈추면 그건 다른 원인**입니다.
> 정상이라면 아래 중 하나는 반드시 찍힙니다.
>
> ```
> [INFO]  /dsr01/dsr_controller2/ 서비스 대기 중 (최대 30초)...
> [INFO]  컨트롤러 서비스 145개 확인            <- 정상
> [ERROR] ... 서비스가 30초 안에 올라오지 않았습니다   <- 브링업 미기동 / DOMAIN_ID 불일치
> ```
>
> 다른 노드를 새로 만들 때도 같은 방식으로 기다린 뒤 첫 호출을 하세요. 자세한 내용은
> [`../ws_cobot1/src/m0609_picknplace/README.md`](../ws_cobot1/src/m0609_picknplace/README.md)
> 의 "노드를 띄우자마자 첫 API 호출에서 멈춘다" 절에 있습니다.

새 터미널에서 확인하세요.

```bash
ros2 node list        # 비어 있으면 브링업이 죽은 것
echo $ROS_DOMAIN_ID   # 브링업 띄운 탭과 값이 같아야 한다
```

- `ros2 node list` 가 비어 있다 → 브링업을 다시 띄웁니다
- 노드는 보이는데 여전히 멈춘다 → `ROS_DOMAIN_ID` 가 탭마다 다른지 확인합니다

브링업 터미널은 닫거나 Ctrl+C 하지 마세요. 그게 죽으면 로봇도 같이 내려갑니다.
