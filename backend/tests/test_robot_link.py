#!/usr/bin/env python3
"""로봇이 지금 누군가에게 물려 있나 — 그리고 그게 우리인가.

    cd backend && python3 -m pytest tests/test_robot_link.py -q

**"external" 이 이 파일의 존재 이유다.**

슈퍼바이저는 자기가 띄운 tmux 세션만 안다. 다른 사람이 자기 SSH 나 다른
PC 에서 브링업을 띄우면 운전 패널에는 "정지됨" 으로 보이는데 로봇은 실제로
누군가에게 물려 있다. 그 상태로 브링업을 시작하면 **상대 연결이 끊긴다** —
컨트롤러는 제어 연결을 하나만 받는다 (network-setup.md).

로봇이 움직이는 중에 그러면 위험하다. 그래서 막지는 않되 **끊는다는 것을
알고 누르게** 한다.
"""

import asyncio

import pytest

import app.main as main


class FakeSource:
    """컨트롤러에서 값이 오는지만 흉내낸다."""

    def __init__(self, up, age=0.4, pendant=False):
        self._up, self._age, self._pendant = up, age, pendant

    def link_up(self):
        return self._up

    def link_age(self):
        return self._age if self._up else None

    def pendant_held(self):
        return self._pendant


def status(bringup_running):
    return {"programs": {"bringup": {"running": bringup_running}}}


@pytest.fixture(autouse=True)
def _restore():
    keep = main.source
    yield
    main.source = keep


def test_우리가_띄웠고_값도_오면_ours(monkeypatch):
    main.source = FakeSource(up=True)
    assert main._robot_link(status(True))["state"] == "ours"


def test_값은_오는데_우리_세션이_아니면_external():
    """**다른 곳에서 돌고 있다.** 이걸 놓치면 남의 작업을 끊는다."""
    main.source = FakeSource(up=True)
    link = main._robot_link(status(False))
    assert link["state"] == "external"
    assert link["ours"] is False


def test_우리_세션은_떴는데_값이_아직_없으면_starting():
    """브링업이 컨트롤러에 붙는 데 시간이 걸린다. 그 사이를 external 로
    보면 자기 자신을 남으로 오해한다."""
    main.source = FakeSource(up=False)
    assert main._robot_link(status(True))["state"] == "starting"


def test_아무데서도_안_돌면_down():
    main.source = FakeSource(up=False)
    assert main._robot_link(status(False))["state"] == "down"


def test_ROS_소스가_아니어도_안_죽는다():
    """합성 모드에는 link_up 자체가 없다."""
    main.source = object()
    assert main._robot_link(status(False))["state"] == "down"


# ── 인수(takeover) 가드 ────────────────────────────────────────────────

class FakeSup:
    def __init__(self, running):
        self._running = running
        self.started = []
        self.programs = {"bringup": {}, "node": {}}

    def status(self):
        return status(self._running)

    def external_real(self):
        return {"active": False, "count": 0, "lines": []}

    def start(self, name, mode, operator, params):
        self.started.append((name, mode, operator))
        return True, "시작"


def call_start(payload):
    return asyncio.run(main.proc_start("bringup", payload))


def test_다른_곳에서_돌면_그냥은_시작되지_않는다(monkeypatch):
    main.source = FakeSource(up=True)
    sup = FakeSup(running=False)          # 우리 세션은 없다 → external
    monkeypatch.setattr(main, "sup", sup)
    r = call_start({"mode": "virtual"})
    assert r.status_code == 409
    assert sup.started == [], "경고 없이 시작해버렸다"
    body = r.body.decode()
    assert "다른 곳에서" in body and "끊깁" in body


def test_takeover_를_주면_시작된다(monkeypatch):
    """막지는 않는다. 끊는다는 것을 알고 누르면 넘어간다."""
    main.source = FakeSource(up=True)
    sup = FakeSup(running=False)
    monkeypatch.setattr(main, "sup", sup)
    r = call_start({"mode": "virtual", "takeover": True})
    assert r.status_code == 200
    assert sup.started and sup.started[0][0] == "bringup"


def test_우리_브링업이면_묻지_않는다(monkeypatch):
    """이미 우리가 띄운 것이면 끊을 남이 없다."""
    main.source = FakeSource(up=True)
    sup = FakeSup(running=True)           # ours
    monkeypatch.setattr(main, "sup", sup)
    r = call_start({"mode": "virtual"})
    assert r.status_code == 200


def test_아무도_안_쓰면_묻지_않는다(monkeypatch):
    main.source = FakeSource(up=False)
    sup = FakeSup(running=False)
    monkeypatch.setattr(main, "sup", sup)
    assert call_start({"mode": "virtual"}).status_code == 200


def test_다른_PC_인지_이_PC_인지_구분해_적는다():
    """ps 로 잡히면 이 PC 의 SSH, 안 잡히면 다른 PC 쪽이다. 단정하지는 않는다."""
    main.source = FakeSource(up=True)
    st = status(False)

    st["external_real"] = {"active": True}
    assert main._robot_link(st)["where"] == "this_pc"

    st["external_real"] = {"active": False}
    assert main._robot_link(st)["where"] == "unknown"


# ── 티칭 펜던트 ────────────────────────────────────────────────────────

def test_펜던트가_잡고_있으면_그렇게_알린다():
    """컨트롤러가 "직접 교시"(코드 4)를 알려준다. danger 는 아니지만
    **이 상태에서는 웹 명령이 안 먹는다** — 모르면 "버튼이 왜 안 먹지" 다."""
    main.source = FakeSource(up=True, pendant=True)
    assert main._robot_link(status(True))["pendant"] is True


def test_펜던트는_링크와_별개_축이다():
    """우리 브링업이 떠 있어도 사람이 펜던트를 잡을 수 있다."""
    main.source = FakeSource(up=True, pendant=True)
    link = main._robot_link(status(True))
    assert link["state"] == "ours" and link["pendant"] is True


def test_펜던트_정보가_없으면_False():
    main.source = FakeSource(up=True)
    assert main._robot_link(status(True))["pendant"] is False
    main.source = object()
    assert main._robot_link(status(False))["pendant"] is False
