"""dsr_msgs2 가 없는 셸에서도 force_publisher_logger 를 import 할 수 있게 한다.

`force_publisher_logger` 는 맨 위에서 `dsr_msgs2.srv` 를 import 한다. 그 패키지는
doosan-robot2 워크스페이스(ws_dsr)를 소싱해야 생기는데, CI 와 판정 회귀 테스트는
그걸 소싱하지 않는다. 여기서 필요한 서비스 타입만 세워두면 **하강 감시 루프의
판정 입력**을 ROS 없이 테스트할 수 있다. 실제로 소싱된 셸에서는 진짜 모듈이
그대로 쓰인다 (아래 import 시도가 성공하므로 스텁을 만들지 않는다).
"""

import sys
import types


def _ensure_dsr_msgs2():
    try:
        import dsr_msgs2.srv  # noqa: F401
        return
    except ImportError:
        pass

    class _Request:
        def __init__(self):
            self.ref = 0
            self.stop_mode = 0

    def _srv(name):
        return type(name, (), {"Request": _Request})

    pkg = types.ModuleType("dsr_msgs2")
    srv = types.ModuleType("dsr_msgs2.srv")
    srv.GetToolForce = _srv("GetToolForce")
    srv.MoveStop = _srv("MoveStop")
    pkg.srv = srv
    sys.modules["dsr_msgs2"] = pkg
    sys.modules["dsr_msgs2.srv"] = srv


_ensure_dsr_msgs2()
