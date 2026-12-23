#!/usr/bin/env python3
"""이 서버가 어느 브랜치에서 도는지 화면이 말하는가.

    cd backend && python3 -m pytest tests/test_repo_state.py

2026-08-27 에 마스터 PC 가 `main` 이 아닌 브랜치를 반나절 물고 있었습니다.
웹은 멀쩡히 떴고 **고쳐서 머지한 것만 화면에 안 나타났습니다.** 에러가 아니라
"조용히 예전 것" 이라 아무도 몰랐습니다. 그래서 화면이 말하게 했고, 여기서
그 말이 계속 나오는지를 지킵니다.
"""

import asyncio

from app import repo_state
import app.main as main


def test_main_이면_경고하지_않는다(monkeypatch):
    monkeypatch.setattr(repo_state, "branch", lambda force=False: "main")
    st = repo_state.state()
    assert st["ok"] is True
    assert st["branch"] == "main"


def test_다른_브랜치면_경고한다(monkeypatch):
    monkeypatch.setattr(repo_state, "branch", lambda force=False: "docs/foo")
    st = repo_state.state()
    assert st["ok"] is False
    assert st["branch"] == "docs/foo"
    assert st["expected"] == "main"


def test_브랜치를_모르면_조용하다(monkeypatch):
    """git 이 없거나 `.git` 이 없는 배포(도커·CI)가 정상이다.

    모른다는 이유로 경고를 띄우면 거기서는 늘 빨간 줄이 뜬다.
    **늘 뜨는 경고는 진짜일 때 무시된다.**
    """
    monkeypatch.setattr(repo_state, "branch", lambda force=False: None)
    assert repo_state.state()["ok"] is True


def test_git_이_없어도_웹이_뜬다(monkeypatch):
    """`_git` 이 무엇을 만나든 예외가 밖으로 나가면 안 된다."""
    def boom(*a, **k):
        raise OSError("git 이 없습니다")
    monkeypatch.setattr(repo_state.subprocess, "run", boom)
    repo_state._cache["branch"] = None          # 캐시를 비운다
    assert repo_state.branch(force=True) is None


def test_status_가_브랜치를_실어_보낸다(monkeypatch):
    """화면이 판단을 복사하지 않으려면 서버가 `expected`·`ok` 를 줘야 한다."""
    dummy = type("S", (), {"latest_state": None, "latest_result": None,
                           "latest_contact": None, "latest_force": None,
                           "limits": None, "ros_error": None})()
    monkeypatch.setattr(main, "source", dummy)
    monkeypatch.setattr(main, "store", None)
    body = asyncio.run(main.status())
    assert "repo" in body
    for key in ("branch", "expected", "ok"):
        assert key in body["repo"], key
