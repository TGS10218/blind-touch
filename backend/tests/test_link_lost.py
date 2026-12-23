#!/usr/bin/env python3
"""검사가 도는 중인데 로봇이 끊긴 것을 화면이 말하는가.

    cd backend && python3 -m pytest tests/test_link_lost.py

2026-08-27 실기에서 브링업이 스스로 죽었는데(자식 노드가 exit 1) 검사 노드는
그대로 살아서 `inspecting · 슬롯 8/16` 을 계속 발행했습니다. 명령은 나가지만
로봇은 없고 슬롯 번호만 흘러갑니다. **화면만 보면 정상 검사였습니다.**

칩 두 개("검사 중" 과 "로봇 연결 없음")가 나란히 있었지만, 그 둘이 모순이라는
것은 사람이 조합해서 알아내야 했습니다.
"""

import asyncio

import pytest

import app.main as main


def _proc(monkeypatch, *, busy, link_state):
    """`/api/proc` 을 한 번 부른다. busy 와 링크 상태만 바꿔 끼운다."""
    monkeypatch.setattr(main.sup, "status", lambda: {"tmux": True, "programs": {}})
    monkeypatch.setattr(main.sup, "external_real",
                        lambda: {"active": False, "count": 0, "lines": []})
    monkeypatch.setattr(main, "mode", "ros")
    monkeypatch.setattr(main, "_busy", lambda: busy)
    monkeypatch.setattr(main, "_robot_link", lambda st: {"state": link_state})
    return asyncio.run(main.proc_status())


@pytest.mark.parametrize("busy,link,expected", [
    (True,  "down",     True),   # 바로 그 사고
    (True,  "ours",     False),  # 정상 — 우리가 띄운 브링업이 살아 있다
    (True,  "external", False),  # 다른 PC·SSH 가 띄웠어도 로봇은 물려 있다
    (True,  "starting", False),  # 접속 중 — 3초 여유(LINK_FRESH_S) 안이다
    (False, "down",     False),  # 검사를 안 하는 중이면 로봇이 없어도 정상
])
def test_모순일_때만_말한다(monkeypatch, busy, link, expected):
    assert _proc(monkeypatch, busy=busy, link_state=link)["link_lost"] is expected


def test_합성_모드에서는_뜨지_않는다(monkeypatch):
    """`USE_ROS=0` 은 로봇이 없는 것이 정상이다. 거기서 늘 빨간 줄이 뜨면
    **진짜일 때 무시된다.** `inspection_busy` 가 mode 를 이미 보고 있다."""
    monkeypatch.setattr(main.sup, "status", lambda: {"tmux": True, "programs": {}})
    monkeypatch.setattr(main.sup, "external_real",
                        lambda: {"active": False, "count": 0, "lines": []})
    monkeypatch.setattr(main, "mode", "synthetic")
    monkeypatch.setattr(main, "_busy", lambda: True)
    monkeypatch.setattr(main, "_robot_link", lambda st: {"state": "down"})
    st = asyncio.run(main.proc_status())
    assert st["inspection_busy"] is False
    assert st["link_lost"] is False
