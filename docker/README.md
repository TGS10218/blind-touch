# docker — 로봇 없이 빌드를 확인하는 곳

**실기 순번을 기다리지 않고 `colcon build` 가 되는지 보기 위한 것입니다.**

실기 검증은 마스터 PC 제어권이 한 번에 한 명이라 순번을 기다려야 합니다.
그런데 그 순번을 써서 발견하는 것 중 상당수는 로봇이 전혀 필요 없는
것들이었습니다 — import 오타, `package.xml` 에 빠진 의존, `setup.py`
`entry_points` 오타(`ros2 run` 이 노드를 못 찾음), `config` 가 share 에 안
실려서 launch 가 죽는 것.

여기 있는 것으로 그걸 **PR 단계에서** 잡습니다.

| 파일 | 무엇 |
| --- | --- |
| `setup-dsr-deps.sh` | 두산 패키지 중 **우리가 쓰는 두 개만** 받아서 빌드 (`dsr_msgs2` `dsr_common2`) |
| `build-check.sh` | `colcon build` + import + 실행파일 등록 + launch 파일 확인 |
| `Dockerfile` | 위 둘이 들어간 이미지. 노트북에서 쓸 때 |

`.github/workflows/ci.yml` 의 `ros-build` 잡이 PR 마다 같은 스크립트를
돌립니다. **CI 와 컨테이너가 같은 스크립트를 부릅니다** — 두 벌로 적으면
한쪽만 고쳐져서 "CI 는 되는데 내 컨테이너는 안 된다" 가 됩니다.

---

## 노트북에서 쓰기

**여기서 "노트북" 은 각자 개인 PC 입니다. 마스터 PC 가 아닙니다** —
마스터 PC 에는 실기용 `ws_dsr` 로 ROS 가 이미 전부 깔려 있어서 컨테이너가
필요 없고, 애초에 마스터 PC 에서는 feature 브랜치를 체크아웃하지 않습니다
(`CLAUDE.md` §2). 이 컨테이너는 **실기 순번을 기다리는 동안 내 자리에서**
빌드를 확인하려고 만든 것입니다.

레포 루트에서 (`docker/` 안이 아닙니다):

```bash
docker build -f docker/Dockerfile -t rokey-ros .   # 처음 한 번. 두산 의존을 받느라 좀 걸립니다
docker run --rm -it -v "$PWD":/work rokey-ros
```

`-f docker/Dockerfile .` 의 마지막 `.` 이 빌드 컨텍스트입니다. `cd docker`
후에 빌드하면 이미지가 `scripts/ros_source.sh` 를 못 가져와서 실패합니다 —
COPY 는 컨텍스트 바깥을 못 봅니다. 컨텍스트가 커지지 않게 루트의
`.dockerignore` 가 그 두 파일만 남깁니다.

컨테이너 안에서:

```bash
bash docker/build-check.sh           # 빌드되는지 확인
cd ws_cobot1 && colcon build --symlink-install    # 직접 빌드
```

`-v "$PWD":/work` 로 레포를 그대로 물리므로, **호스트에서 파일을 고치면
컨테이너 안에 바로 반영됩니다.** 컨테이너 안에서 편집할 필요 없습니다.

`build/` `install/` `log/` 는 `.gitignore` 에 걸려 있어 커밋되지 않습니다.

---

## 이걸로 못 하는 것

**실기 브링업은 여기서 못 돌립니다.** `dsr_msgs2` `dsr_common2` 만 빌드하고
컨트롤러·gazebo·moveit 은 뺐기 때문입니다. 전체를 넣으면 빌드가 몇 배로
길어지는데, 빌드 검증에는 필요 없는 부분입니다.

- 실기: 마스터 PC 의 `ws_dsr` 를 그대로 씁니다 ([`ws_dsr/README.md`](../ws_dsr/README.md))
- 모션·외력 수신·컨트롤러 통신: 실기에서만 확인됩니다

로봇 없이 **판정 로직**만 보려면 컨테이너도 필요 없습니다:

```bash
cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q
```

`judgment.py` 는 `rclpy` 를 import 하지 않아서 그냥 돕니다.

---

## 왜 두 패키지만 받나

`package.xml` 기준으로 우리 패키지가 실제로 의존하는 것이 그 둘입니다.

```bash
grep -h "<depend>" ws_cobot1/src/*/package.xml | sort -u
```

늘려야 하면 `setup-dsr-deps.sh` 의 `DSR_PKGS` 를 고치면 됩니다. 다만
**늘리기 전에 `package.xml` 을 먼저 보세요** — 거기 없는 것을 여기에 넣으면
빌드는 되는데 실기에서 rosdep 이 못 잡습니다.
