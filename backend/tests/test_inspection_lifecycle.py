#!/usr/bin/env python3
"""Framework-independent inspection lifecycle tests."""

import asyncio

from app.inspection_lifecycle import InspectionLifecycle


class FakeSource:
    def __init__(self, order, *, estop_ok=True, stop_ok=True):
        self.order = order
        self.estop_ok = estop_ok
        self.stop_ok = stop_ok
        self.latest_state = {"state": "inspecting", "index": 7}

    def estop(self):
        self.order.append("estop")
        return self.estop_ok, "QSTOP" if self.estop_ok else "QSTOP 실패"

    def stop(self):
        self.order.append("stop")
        return self.stop_ok, "정지" if self.stop_ok else "정지 실패"

    async def publish(self, kind, payload):
        self.order.append(f"publish:{kind}:{payload['state']}")
        self.latest_state = payload


class FakeSupervisor:
    def __init__(self, order, *, alive=True, stop_ok=True):
        self.order = order
        self.alive = alive
        self.stop_ok = stop_ok

    def _alive(self, name):
        self.order.append(f"alive:{name}")
        return self.alive

    def stop(self, name):
        self.order.append(f"node-stop:{name}")
        return self.stop_ok, "노드 종료" if self.stop_ok else "노드 종료 실패"


def _lifecycle(source, supervisor, *, mode="ros", busy=True):
    return InspectionLifecycle(
        source_getter=lambda: source,
        mode_getter=lambda: mode,
        supervisor=supervisor,
        busy_check=lambda: busy,
    )


def test_ros_stop_keeps_the_safety_order():
    order = []
    source = FakeSource(order)
    lifecycle = _lifecycle(source, FakeSupervisor(order))

    outcome = asyncio.run(lifecycle.stop())

    assert outcome.status_code == 200
    assert outcome.payload["node_stopped"] is True
    assert order == [
        "estop",
        "alive:node",
        "node-stop:node",
        "publish:state:idle",
    ]
    assert source.latest_state == {
        "state": "idle",
        "index": 7,
        "message": "검사 안전 정지",
    }


def test_unmanaged_node_does_not_release_the_manual_lock():
    order = []
    source = FakeSource(order)
    lifecycle = _lifecycle(source, FakeSupervisor(order, alive=False))

    outcome = asyncio.run(lifecycle.stop())

    assert outcome.status_code == 409
    assert outcome.payload["node_stopped"] is False
    assert order == ["estop", "alive:node"]
    assert source.latest_state["state"] == "inspecting"


def test_node_stop_failure_does_not_publish_idle():
    order = []
    source = FakeSource(order)
    lifecycle = _lifecycle(source, FakeSupervisor(order, stop_ok=False))

    outcome = asyncio.run(lifecycle.stop())

    assert outcome.status_code == 503
    assert order == ["estop", "alive:node", "node-stop:node"]
    assert source.latest_state["state"] == "inspecting"


def test_synthetic_stop_uses_the_regular_source_command():
    order = []
    source = FakeSource(order)
    lifecycle = _lifecycle(
        source,
        FakeSupervisor(order),
        mode="synthetic",
        busy=True,
    )

    outcome = asyncio.run(lifecycle.stop())

    assert outcome.status_code == 200
    assert outcome.payload["node_stopped"] is False
    assert order == ["stop", "publish:state:idle"]


def test_source_is_resolved_when_the_command_runs():
    order = []
    first = FakeSource(order)
    current = {"source": first}
    lifecycle = InspectionLifecycle(
        source_getter=lambda: current["source"],
        mode_getter=lambda: "synthetic",
        supervisor=FakeSupervisor(order),
        busy_check=lambda: False,
    )
    second = FakeSource(order)
    current["source"] = second

    outcome = asyncio.run(lifecycle.stop())

    assert outcome.status_code == 200
    assert first.latest_state["state"] == "inspecting"
    assert second.latest_state["state"] == "idle"
