#!/usr/bin/env python3
"""화면 파일이 캐시 재검증 헤더를 달고 나가는지.

    cd backend && python3 -m pytest tests/test_cache_headers.py -q

`Cache-Control` 이 없으면 브라우저가 스스로 만료 시각을 추정해 **묻지도 않고**
옛 파일을 쓴다. 배포 직후 어떤 화면은 새것 어떤 화면은 옛것인 상태가 실제로
났다 — 검사 화면엔 새 네비게이션이 있는데 설정 화면엔 없었다. 증상이 CSS
버그처럼 보여서 찾는 데 오래 걸렸다.
"""

import asyncio
import pathlib

import pytest

import app.main as main


class _Req:
    """라우트가 쓰는 건 scope 뿐이다."""

    def __init__(self, path: str, headers=()):
        self.scope = {
            "type": "http",
            "method": "GET",
            "path": path,
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
        }


PAGES = [(main.index, "/", "index.html"),
         (main.settings_page, "/settings", "settings.html"),
         (main.history_page, "/history", "history.html")]


# ── 라우트로 나가는 HTML ────────────────────────────────────────────

@pytest.mark.parametrize("route,url,name", PAGES)
def test_화면_라우트가_재검증을_요구한다(route, url, name):
    r = asyncio.run(route(_Req(url)))
    assert r.status_code == 200
    assert pathlib.Path(r.path).name == name
    assert r.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("route,url,name", PAGES)
def test_안_바뀐_화면은_304_로_끊는다(route, url, name):
    """no-cache 는 "캐시하되 물어봐라" 다 — 물었을 때 304 가 나와야 뜻이 산다.

    FileResponse 를 직접 만들면 ETag 를 붙이기만 하고 If-None-Match 를 읽지
    않아 매번 본문째 다시 나간다. 그래서 라우트가 statics 를 거친다.
    """
    etag = asyncio.run(route(_Req(url))).headers["etag"]
    r = asyncio.run(route(_Req(url, [("if-none-match", etag)])))
    assert r.status_code == 304
    assert r.headers["cache-control"] == "no-cache"


# ── StaticFiles 로 나가는 js·css ────────────────────────────────────

@pytest.mark.parametrize("path", ["style.css", "app.js", "theme.js"])
def test_정적_화면파일이_재검증을_요구한다(path):
    r = asyncio.run(main.statics.get_response(path, _Req("/" + path).scope))
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"


def test_no_store_가_아니다():
    """no-store 면 안 바뀐 파일도 매번 다시 받는다.

    no-cache 는 캐시하되 쓰기 전에 물어보는 것이라, ETag 가 같으면 304 만
    오고 본문은 안 온다. 실습망에서 화면이 느려지지 않는 쪽이다.
    """
    assert main.NO_CACHE == "no-cache"


def test_이미지_폰트까지_끌어들이지_않는다():
    """배포마다 바뀌는 건 html·js·css 뿐이다."""
    assert not "favicon.ico".endswith(main.PAGE_SUFFIXES)
    assert "style.css".endswith(main.PAGE_SUFFIXES)


def test_라우트와_마운트가_같은_것을_쓴다():
    """갈라 두면 한쪽만 헤더가 붙는 일이 난다 — 이번에 그렇게 났다."""
    from starlette.routing import Mount

    mounted = [r.app for r in main.app.routes if isinstance(r, Mount)]
    assert main.statics in mounted
