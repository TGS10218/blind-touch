# ws_cobot1 실행 문서

이 워크스페이스의 패키지를 어떻게 띄우고 어떤 설정이 필요한지 정리하는 곳입니다.

패키지 하나에만 해당하는 내용은 그 패키지의 README에 쓰고
(예: [`../src/m0609_picknplace/README.md`](../src/m0609_picknplace/README.md)),
여러 노드를 엮어 돌리는 방법이나 워크스페이스 전체 설정을 여기에 씁니다.

## 빌드

```bash
source /opt/ros/jazzy/setup.bash
cd ws_cobot1
colcon build --symlink-install
source install/setup.bash
```

## 실행 순서

로봇 실행환경(`ws_dsr`)이 먼저 떠 있어야 합니다.
[`../../ws_dsr/README.md`](../../ws_dsr/README.md) 참고.

| 패키지 | 실행 | 설명 |
| --- | --- | --- |
| `m0609_picknplace` | `ros2 run m0609_picknplace picknplace` | 기어 4개 pick and place (실습1 - 절대좌표) |
| `m0609_picknplace` | `ros2 run m0609_picknplace picknplace_rel` | 같은 작업, 기준 자세 + 상대 오프셋 (실습2) |
| `m0609_picknplace` | `ros2 run m0609_picknplace picknplace_round` | 갈 때 절대, 올 때 상대로 왕복 (실습3) |

노드를 띄우면 먼저 컨트롤러 서비스를 기다립니다. 이 줄이 안 나오면 브링업이 안 떠 있거나
`ROS_DOMAIN_ID` 가 다른 것입니다.

```
[INFO] /dsr01/dsr_controller2/ 서비스 대기 중 (최대 30초)...
[INFO] 컨트롤러 서비스 145개 확인
```

## 요구사항 추적

각 노드가 어떤 요구사항을 구현한 것인지는 [`../../docs/requirements.md`](../../docs/requirements.md)의
Traceability Matrix에 정리되어 있습니다. 노드를 추가하거나 함수를 바꾸면 그 표도 같이 갱신해주세요.
