#!/usr/bin/env python3
"""제어 API 운영자 인증.

    cd backend && python3 -m pytest tests/test_auth.py -q

여기서 제일 중요한 건 마지막의 라우트 커버리지 테스트다. 인증 자체는 눈에
보이게 깨지지만, **새 제어 라우트를 추가하면서 dependencies=OPERATOR 를
빠뜨리는 것**은 아무 증상 없이 그 엔드포인트만 조용히 열어놓는다.
"""

import pytest
from fastapi.routing import APIRoute

from app import auth
import app.main as main


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """실제 셸 설정과 이전 테스트의 런타임 토글이 결과를 바꾸지 않도록."""
    monkeypatch.delenv(auth.ENV_KEY, raising=False)
    monkeypatch.delenv(auth.ENABLED_KEY, raising=False)
    auth._enabled_override = None


def test_기본은_인증을_강제하지_않는다():
    assert auth.enabled() is False
    assert auth.check(None) is None


def test_켜면_토큰이_없을_때_닫힌다(monkeypatch):
    monkeypatch.setenv(auth.ENABLED_KEY, "1")
    with pytest.raises(auth.OperatorAuthError) as e:
        auth.check("무엇이든")
    assert e.value.status == 503
    assert e.value.kind == "unconfigured"


def test_토큰이_설정되지_않았으면_열지_않고_닫는다():
    """fail-open 이 아니라 fail-closed. .env 를 빠뜨린 걸 바로 알아채야 한다."""
    auth.set_enabled(True)
    with pytest.raises(auth.OperatorAuthError) as e:
        auth.check("무엇이든")
    assert e.value.status == 503
    assert e.value.kind == "unconfigured"


def test_헤더가_없으면_401(monkeypatch):
    auth.set_enabled(True)
    monkeypatch.setenv(auth.ENV_KEY, "a" * 32)
    for missing in (None, "", "   "):
        with pytest.raises(auth.OperatorAuthError) as e:
            auth.check(missing)
        assert e.value.status == 401
        assert e.value.kind == "required"


def test_틀린_토큰은_401(monkeypatch):
    auth.set_enabled(True)
    monkeypatch.setenv(auth.ENV_KEY, "a" * 32)
    with pytest.raises(auth.OperatorAuthError) as e:
        auth.check("b" * 32)
    assert e.value.status == 401


def test_맞는_토큰은_통과하고_앞뒤_공백은_봐준다(monkeypatch):
    auth.set_enabled(True)
    monkeypatch.setenv(auth.ENV_KEY, "  s3cret-token-value  ")
    assert auth.check("s3cret-token-value") is None
    assert auth.check("  s3cret-token-value\n") is None


def test_토큰은_부를_때마다_읽는다(monkeypatch):
    """--reload 로 도는 개발 중에 .env 만 고치고 확인할 수 있어야 한다."""
    auth.set_enabled(True)
    monkeypatch.setenv(auth.ENV_KEY, "first-token-value-x")
    assert auth.check("first-token-value-x") is None
    monkeypatch.setenv(auth.ENV_KEY, "second-token-value-x")
    with pytest.raises(auth.OperatorAuthError):
        auth.check("first-token-value-x")
    assert auth.check("second-token-value-x") is None


def test_기동_경고(monkeypatch):
    assert "강제가 꺼져" in auth.startup_warning()
    monkeypatch.setenv(auth.ENABLED_KEY, "1")
    assert "미설정" in auth.startup_warning()
    monkeypatch.setenv(auth.ENV_KEY, "1234")
    assert "짧습니다" in auth.startup_warning()
    monkeypatch.setenv(auth.ENV_KEY, "0" * auth.MIN_LEN)
    assert auth.startup_warning() is None


# ── 라우트 커버리지 ────────────────────────────────────────────────────

#: 로봇을 움직이거나 프로세스를 켜고 끄는 경로. 여기 밑의 POST 는 전부 잠긴다.
#:
#: /api/operator-auth 가 여기 들어 있는 이유 — 인증을 끄는 스위치 자신이
#: 잠겨 있지 않으면, 인증을 켜 둔 상태에서 아무나 토큰 없이 꺼버리고 제어
#: API 를 열 수 있다. 잠금 옆에 잠기지 않은 스위치를 두는 꼴이다.
CONTROL_PREFIXES = ("/api/start", "/api/stop", "/api/estop",
                    "/api/robot", "/api/proc", "/api/operator-auth")

#: 잠그지 않기로 한 경로 — 보는 것으로는 로봇이 움직이지 않는다.
#: 이력·관리한계는 DB 만 바꾸므로 별도 판단이다 (docs/codex-proposals.md §1).
READ_ONLY_OK = ("/api/status", "/api/config", "/api/runs", "/api/limits",
                "/api/judge")


def _posts():
    for r in main.app.routes:
        if isinstance(r, APIRoute) and "POST" in r.methods:
            deps = [getattr(d, "dependency", None) for d in (r.dependencies or [])]
            yield r.path, (main.operator in deps)


def test_제어_POST_라우트는_전부_인증을_건다():
    빠진것 = [p for p, locked in _posts()
              if p.startswith(CONTROL_PREFIXES) and not locked]
    assert not 빠진것, (
        f"인증 없이 열려 있는 제어 라우트: {빠진것} — "
        f"@app.post(..., dependencies=OPERATOR) 를 빠뜨렸습니다")


def test_잠긴_라우트가_하나도_없으면_안_된다():
    """위 테스트는 제어 라우트가 0개여도 통과한다. 그 경우를 따로 막는다."""
    assert sum(1 for _, locked in _posts() if locked) >= 10


def test_조회_경로는_잠그지_않았다():
    """실수로 상태·설정까지 잠그면 화면이 붙자마자 빈 채로 뜬다."""
    locked_read = [p for p, locked in _posts()
                   if locked and p.startswith(READ_ONLY_OK)
                   and not p.startswith(CONTROL_PREFIXES)]
    assert not locked_read, locked_read


def test_프론트와_헤더_이름이_같다():
    """app.js 가 싣는 헤더와 서버가 읽는 헤더가 갈리면 전부 401 이 된다."""
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[2]
          / "frontend" / "public" / "app.js").read_text(encoding="utf-8")
    assert f'TOKEN_HEADER = "{auth.HEADER}"' in js


def test_인증을_끄는_스위치도_잠겨_있다(monkeypatch):
    """켜 둔 상태에서 토큰 없이 끌 수 있으면 인증 전체가 우회된다."""
    monkeypatch.setenv(auth.ENV_KEY, "a" * 32)
    auth.set_enabled(True)
    with pytest.raises(auth.OperatorAuthError):
        main.operator(_Req({}))                      # 헤더 없음
    assert main.operator(_Req({auth.HEADER: "a" * 32})) is None


def test_꺼져_있는_동안에는_켜는_것을_막지_않는다(monkeypatch):
    """토글이 꺼져 있으면 check() 가 통과하므로 켜는 쪽은 잠기지 않는다."""
    monkeypatch.setenv(auth.ENV_KEY, "a" * 32)
    auth.set_enabled(False)
    assert main.operator(_Req({})) is None


class _Req:
    """Depends(operator) 가 보는 것은 request.headers 뿐이다."""

    def __init__(self, headers):
        self.headers = headers
