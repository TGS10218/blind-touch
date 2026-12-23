#!/usr/bin/env python3
"""검사 안전 정지 — 모션뿐 아니라 재개 불가능한 검사 실행까지 끝낸다.

    cd backend && python3 -m pytest tests/test_stop.py -q
"""

import asyncio
import json

import app.main as main


def _body(response):
    return json.loads(bytes(response.body).decode())


class FakeSource:
    def __init__(self, order, *, estop_ok=True, stop_ok=True):
        self.order = order
        self.estop_ok = estop_ok
        self.stop_ok = stop_ok
        self.latest_state = {"state": "inspecting", "index": 5}

    def estop(self):
        self.order.append("estop")
        return self.estop_ok, (
            "모션 정지 · 검사 노드 정지"
            if self.estop_ok else "모션 정지 실패"
        )

    def stop(self):
        self.order.append("stop")
        return self.stop_ok, "정지" if self.stop_ok else "정지 실패"

    async def publish(self, kind, payload):
        self.order.append(f"publish:{kind}:{payload['state']}")
        if kind == "state":
            self.latest_state = payload


def _call(monkeypatch, *, mode="ros", busy=True, estop_ok=True,
          node_running=True, node_stop_ok=True, stop_ok=True):
    order = []
    source = FakeSource(
        order, estop_ok=estop_ok, stop_ok=stop_ok)

    def alive(name):
        order.append(f"alive:{name}")
        return node_running

    def stop_node(name):
        order.append(f"node-stop:{name}")
        return node_stop_ok, "검사 노드 종료" if node_stop_ok else "검사 노드 종료 실패"

    monkeypatch.setattr(main, "source", source)
    monkeypatch.setattr(main, "mode", mode)
    monkeypatch.setattr(main, "_busy", lambda: busy)
    monkeypatch.setattr(main.sup, "_alive", alive)
    monkeypatch.setattr(main.sup, "stop", stop_node)

    response = asyncio.run(main.stop())
    return response, _body(response), order, source


def test_검사중_정지는_qstop_후_노드를_내리고_idle을_발행한다(monkeypatch):
    response, body, order, source = _call(monkeypatch)

    assert response.status_code == 200
    assert body["ok"] is True
    assert body["node_stopped"] is True
    assert order == [
        "estop", "alive:node", "node-stop:node", "publish:state:idle",
    ]
    assert source.latest_state["state"] == "idle"
    assert source.latest_state["index"] == 5
    assert "조작 잠금 해제" in body["message"]


def test_qstop_실패면_노드와_상태를_건드리지_않는다(monkeypatch):
    response, body, order, source = _call(monkeypatch, estop_ok=False)

    assert response.status_code == 503
    assert body["ok"] is False
    assert order == ["estop"]
    assert source.latest_state["state"] == "inspecting"


def test_웹이_띄우지_않은_노드는_idle로_덮지_않는다(monkeypatch):
    response, body, order, source = _call(monkeypatch, node_running=False)

    assert response.status_code == 409
    assert body["ok"] is False
    assert order == ["estop", "alive:node"]
    assert source.latest_state["state"] == "inspecting"


def test_노드_종료_실패면_조작_잠금을_풀지_않는다(monkeypatch):
    response, body, order, source = _call(monkeypatch, node_stop_ok=False)

    assert response.status_code == 503
    assert body["ok"] is False
    assert order == ["estop", "alive:node", "node-stop:node"]
    assert source.latest_state["state"] == "inspecting"


def test_합성_정지도_idle을_발행한다(monkeypatch):
    response, body, order, source = _call(
        monkeypatch, mode="synthetic", busy=True)

    assert response.status_code == 200
    assert body["ok"] is True
    assert body["node_stopped"] is False
    assert order == ["stop", "publish:state:idle"]
    assert source.latest_state["state"] == "idle"


def test_일반_정지_실패면_idle을_발행하지_않는다(monkeypatch):
    response, body, order, source = _call(
        monkeypatch, mode="synthetic", stop_ok=False)

    assert response.status_code == 503
    assert body["ok"] is False
    assert order == ["stop"]
    assert source.latest_state["state"] == "inspecting"
