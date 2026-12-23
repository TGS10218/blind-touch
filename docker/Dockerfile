# 로봇 없이 ws_cobot1 을 빌드·검증하는 이미지.
#
# 무엇에 쓰나
#   - 실기 순번을 기다리지 않고 `colcon build` 가 되는지 본다
#   - CI 가 PR 마다 같은 검사를 돌린다 (.github/workflows/ci.yml)
#   - 노트북에서 노드를 dry 로 띄워볼 수 있다 (모션은 안 나간다)
#
# 무엇에 못 쓰나
#   **실기 브링업은 여기서 못 돌린다.** dsr_msgs2·dsr_common2 만 빌드하고
#   컨트롤러·gazebo·moveit 은 빼기 때문이다. 실기는 마스터 PC 의 ws_dsr 를
#   그대로 쓴다 (ws_dsr/README.md).
FROM ros:jazzy-ros-base

SHELL ["/bin/bash", "-c"]

# git: 두산 레포를 받는다. python3-* : 우리 패키지 exec_depend.
# rosdep 은 베이스 이미지에 이미 초기화되어 있다.
RUN apt-get update && apt-get install -y --no-install-recommends \
      git \
      python3-colcon-common-extensions \
      python3-numpy \
      python3-yaml \
      python3-pytest \
    && rm -rf /var/lib/apt/lists/*

# **빌드 컨텍스트는 레포 루트입니다** (`docker build -f docker/Dockerfile .`).
# docker/ 안에서 빌드하면 아래 scripts/ 를 못 가져옵니다 — COPY 는 컨텍스트
# 바깥을 못 봅니다. 컨텍스트가 커지지 않게 `.dockerignore` 가 두 파일만 남깁니다.
#
# ros_source.sh 를 굳이 이미지에 넣는 이유: ROS 의 setup.bash 는 미정의 변수를
# 참조해서 `set -u` 아래에서 즉사합니다. 그걸 감싸는 헬퍼가 레포에 이미 있는데,
# 컨테이너 **빌드 중**에는 레포가 아직 안 물려 있어 그 경로가 없습니다.
# 사본을 만드는 게 아니라 같은 파일을 복사해 둡니다 (원본은 scripts/ 하나).
COPY scripts/ros_source.sh /opt/ros_source.sh

# 의존 빌드는 레이어로 굳혀둔다 — 우리 코드가 바뀌어도 다시 안 받는다.
# 이 한 줄이 컨테이너를 매번 20분씩 기다리지 않게 하는 부분이다.
COPY docker/setup-dsr-deps.sh /opt/setup-dsr-deps.sh
RUN chmod +x /opt/setup-dsr-deps.sh && /opt/setup-dsr-deps.sh

# 들어오면 ROS 와 dsr 의존이 이미 잡혀 있게 한다. 이걸 안 해두면
# "colcon build 를 돌렸는데 패키지를 하나도 못 찾는다" 를 겪는다
# (ws_dsr/README.md 의 제일 흔한 사고).
RUN echo 'source /opt/ros/jazzy/setup.bash' >> /root/.bashrc \
 && echo 'source /opt/dsr_ws/install/setup.bash' >> /root/.bashrc \
 && echo '[ -f /work/ws_cobot1/install/setup.bash ] && source /work/ws_cobot1/install/setup.bash' >> /root/.bashrc

WORKDIR /work
CMD ["bash"]
