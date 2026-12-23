#!/usr/bin/env python3
"""초기화 — 웹이 띄운 것을 모두 내려 처음 상태로.

    cd backend && python3 -m pytest tests/test_reset.py

순서가 로직입니다. 실습·검사 노드가 브링업(로봇 연결) 위에 얹혀 있으므로
**켠 역순**으로 걷어야 합니다. 브링업을 먼저 끊으면 그 위의 노드들이
컨트롤러를 잃은 채 남습니다.
"""

import asyncio
import json
from types import SimpleNamespace

import app.main as main


def _call(monkeypatch, running, *, busy=False, fail=(),
          inspection_stop_ok=True):
    """`/api/proc/reset` 을 한 번 부르고 (응답, 수행 순서) 를 돌려준다."""
    order = []

    def fake_status():
        return {"tmux": True,
                "programs": {n: {"running": n in running} for n in main._RESET_ORDER}}

    def fake_stop(name, grace=8.0):
        order.append(name)
        if name in fail:
            return False, f"{name} 실패"
        return True, f"{name} 정지"

    def fake_inspection_estop():
        order.append("inspection")
        return inspection_stop_ok, (
            "검사 정지" if inspection_stop_ok else "정지 서비스 응답 없음")

    monkeypatch.setattr(main.sup, "status", fake_status)
    monkeypatch.setattr(main.sup, "stop", fake_stop)
    monkeypatch.setattr(
        main, "source", SimpleNamespace(estop=fake_inspection_estop))
    monkeypatch.setattr(main, "mode", "ros")
    monkeypatch.setattr(main, "_busy", lambda: busy)
    r = asyncio.run(main.proc_reset())
    return json.loads(bytes(r.body).decode()), order


def test_켠_역순으로_내린다(monkeypatch):
    body, order = _call(monkeypatch, {"bringup", "node", "practice1"})
    assert order == ["practice1", "node", "bringup"], (
        "실습 → 검사 노드 → 브링업. 브링업이 먼저 끊기면 위의 노드들이 남는다")
    assert body["ok"] is True


def test_안_떠_있는_것은_건드리지_않는다(monkeypatch):
    body, order = _call(monkeypatch, {"node"})
    assert order == ["node"]
    assert body["ok"] is True


def test_이미_처음_상태면_그렇게_말한다(monkeypatch):
    body, order = _call(monkeypatch, set())
    assert order == []
    assert body["ok"] is True and "이미 처음 상태" in body["message"]


def test_검사_중이면_정지한_뒤_노드와_브링업을_내린다(monkeypatch):
    body, order = _call(monkeypatch, {"bringup", "node"}, busy=True)
    assert order == ["inspection", "node", "bringup"], (
        "검사 정지 → 검사 노드 → 브링업 순서여야 한다")
    assert body["ok"] is True
    assert body["inspection_stopped"] is True


def test_검사_정지_실패면_제어_연결을_끊지_않는다(monkeypatch):
    body, order = _call(
        monkeypatch, {"bringup", "node"}, busy=True,
        inspection_stop_ok=False)
    assert order == ["inspection"], (
        "정지 확인 전에 검사 노드나 브링업을 내리면 안 된다")
    assert body["ok"] is False
    assert body["inspection_stopped"] is False
    assert "초기화를 중단" in body["message"]
    assert "E-Stop" in body["message"]


def test_하나라도_못_내리면_말한다(monkeypatch):
    body, order = _call(monkeypatch, {"bringup", "node"}, fail={"bringup"})
    assert body["ok"] is False
    assert "내리지 못한 것" in body["message"]
    # 실패해도 나머지는 계속 시도한다 — 하나 때문에 멈추면 반쯤 남는다
    assert order == ["node", "bringup"]


def test_인증이_걸려_있다():
    """`/api/proc` 접두사라 tests/test_auth.py 의 커버리지에 자동으로 걸린다.
    여기서도 한 번 더 확인한다 — 빠지면 이 엔드포인트만 조용히 열린다."""
    from fastapi.routing import APIRoute
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.path == "/api/proc/reset":
            deps = [getattr(d, "dependency", None) for d in (r.dependencies or [])]
            assert main.operator in deps
            return
    raise AssertionError("/api/proc/reset 라우트가 없습니다")
