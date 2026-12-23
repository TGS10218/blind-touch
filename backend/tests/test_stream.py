#!/usr/bin/env python3
"""스트림·설정 회귀 테스트.

    cd backend && python3 -m pytest tests/ -q

여기 있는 것들은 전부 **조용히 깨지는** 종류다. 화면은 멀쩡해 보이는데
데이터만 안 오거나, 상수가 갈라졌는데 아무도 모르는 상황.
"""

import asyncio
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.source import Source, _offer, contract  # noqa: E402


def test_큐가_가득_차도_구독자를_자르지_않는다():
    """예전 버그: 큐가 차면 구독자를 잘라냈는데 WebSocket 은 열려 있었다.

    stream() 은 `await q.get()` 에서 영영 깨지 않고 브라우저의 onclose 도
    안 떠서, 화면이 "연결됨" 인 채로 얼어붙고 재연결도 돌지 않았다.
    """
    async def go():
        src = Source()
        q = src.subscribe()
        for _ in range(q.maxsize):
            q.put_nowait("낡은 것")

        await src.publish("sample", {"t_s": 0.0, "disp_mm": 0.0, "force_n": 0.0})
        assert len(src.subscribers) == 1, "구독자가 잘렸다"

        # 소비자가 큐를 비운 뒤에도 새 메시지가 도착해야 한다
        while not q.empty():
            q.get_nowait()
        await src.publish("result", {"verdict": "ok"})
        got = json.loads(await asyncio.wait_for(q.get(), timeout=1.0))
        assert got["kind"] == "result"

    asyncio.run(go())


def test_가득_찬_큐는_가장_오래된_것을_버린다():
    """버릴 것은 구독자가 아니라 오래된 점이다 — 곡선은 실시간이 중요하다."""
    async def go():
        q = asyncio.Queue(maxsize=3)
        for v in ("1", "2", "3"):
            q.put_nowait(v)
        _offer(q, "4")
        assert q.qsize() == 3
        assert [q.get_nowait() for _ in range(3)] == ["2", "3", "4"]

    asyncio.run(go())


def test_구독_해지된_큐에_밀어도_터지지_않는다():
    """정리 순서 때문에 실제로 일어난다 — publish 가 죽으면 검사가 멈춘다."""
    async def go():
        src = Source()
        q = src.subscribe()
        src.unsubscribe(q)
        await src.publish("state", {"state": "idle", "index": None, "message": ""})

    asyncio.run(go())


def test_텔레메트리_스냅샷은_ROS_가_아니면_없다():
    """합성 모드에서 화면이 로봇 값을 지어내면 안 된다."""
    assert Source().telemetry_snapshot() is None


_REPO = pathlib.Path(__file__).resolve().parents[2]


def test_로봇ID를_다시_하드코딩하지_않는다():
    """네임스페이스를 바꿨을 때 웹은 따라가고 노드는 안 따라가는 일을 막는다.

    rclpy 없이 확인해야 하므로 모듈을 import 하지 않고 소스를 읽는다.
    """
    assert contract.ROBOT_ID, "contract 에 ROBOT_ID 가 없다"
    offenders = []
    for rel in ("backend/app/ros_bridge.py",
                "ws_cobot1/src/syringe_inspection/syringe_inspection/inspection_node.py",
                "ws_cobot1/src/syringe_inspection/syringe_inspection/session_check.py"):
        for line in (_REPO / rel).read_text().splitlines():
            if line.startswith("ROBOT_ID") and "contract.ROBOT_ID" not in line:
                offenders.append(f"{rel}: {line.strip()}")
    assert not offenders, "contract.ROBOT_ID 를 쓰지 않는 곳: " + "; ".join(offenders)


def test_접촉_임계치가_계약에_있다():
    """웹 게이지가 눈금 끝으로 그리는 값이다 — 노드와 두 벌이면 눈금이 틀린다."""
    assert contract.CONTACT_N > 0


def test_rt_topic_이름과_타입이_한_곳에서만_정해진다():
    """예전에 이름도 타입도 틀려 있었고, 파일마다 달랐다.

    타입이 틀리면 구독이 **조용히** 아무것도 못 받는다. 그래서 rt_topic 이
    켜져 있어도 "꺼져 있나 보다" 로 오진했다. rclpy 없이 확인해야 하므로
    모듈을 import 하지 않고 소스를 읽는다.
    """
    assert contract.RT_MSG_TYPE == "std_msgs/msg/Float64MultiArray", (
        "dsr_controller2.cpp 는 Float64MultiArray 로 발행한다")
    # 계약이 만드는 이름에 노드 네임스페이스가 끼지 않아야 한다
    # (컨트롤러가 "/rt_topic/" + key 로 절대 이름을 만든다)
    assert contract.rt_topic(contract.RT_FORCE).startswith("/rt_topic/")
    # 예전 형식으로 불러도 같은 곳을 가리켜야 한다
    assert (contract.rt_topic("rt_topic/external_tcp_force")
            == contract.rt_topic(contract.RT_FORCE))

    src = (_REPO / "backend" / "app" / "ros_bridge.py").read_text()
    assert "Float32MultiArray, contract.rt_topic" not in src, \
        "ros_bridge 가 rt_topic 을 Float32 로 구독한다"
    for bad in ('rt_topic("external_tcp_force"', 'rt_topic("actual_tcp_position"'):
        assert bad not in src, f"ros_bridge 가 키를 직접 박았다: {bad}"

    chk = (_REPO / "ws_cobot1" / "src" / "syringe_inspection"
           / "syringe_inspection" / "session_check.py").read_text()
    assert "_resolve" in chk, "session_check 가 실제 이름·타입을 찾지 않는다"

    # 이 목록에서 빠져 있던 탓에 inspection_node 만 Float32 로 남아 있었다.
    # 커밋 4b4f32b 가 ros_bridge 와 session_check 만 고치고 지나갔다.
    node = (_REPO / "ws_cobot1" / "src" / "syringe_inspection"
            / "syringe_inspection" / "inspection_node.py").read_text()
    assert "Float32MultiArray, contract.rt_topic" not in node, \
        "inspection_node 가 rt_topic 을 Float32 로 구독한다"
    assert "contract.RT_MSG_TYPE" in node, \
        "inspection_node 가 rt_topic 타입을 계약에서 가져오지 않는다"


def test_프론트가_서버_상수를_받아_쓴다():
    """손으로 베껴 쓴 상수가 다시 생기지 않게."""
    app_js = (_REPO / "frontend" / "public" / "app.js").read_text()
    assert "/api/config" in app_js, "프론트가 서버 상수를 받지 않는다"
    assert "서버 teleop_math.RANGE_MM 과 같은 값" not in app_js, \
        "손으로 맞춘 상수 주석이 되살아났다"
