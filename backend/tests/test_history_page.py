#!/usr/bin/env python3
"""움직임 이력 화면 (/history) 과 그 화면이 쓰는 거르기.

    cd backend && python3 -m pytest tests/test_history_page.py -q

화면이 붙는 자리를 실제로 부르는 테스트다. 라우트를 부르지 않는 테스트만
있으면 "테스트는 통과하는데 서버는 500" 이 된다 (AGENTS.md §3).
"""

import asyncio
import pathlib

import pytest

import app.main as main
from app.store import LIST_LIMIT_MAX, Store

FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "public"

EV = {"ts": 1000.0, "ended_ts": 1002.0, "duration_s": 2.0, "source": "web",
      "label": "조그 X+ 5mm", "path_mm": 12.0, "dist_mm": 5.0, "rot_deg": 0.0,
      "peak_mm_s": 30.0,
      "from": [1.0, 2.0, 3.0, 0.0, 0.0, 0.0],
      "to": [6.0, 2.0, 3.0, 0.0, 0.0, 0.0]}


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "t.sqlite3")
    st.save_motion({**EV, "ts": 1000.0, "source": "web"})
    st.save_motion({**EV, "ts": 2000.0, "source": "node"})
    st.save_motion({**EV, "ts": 3000.0, "source": "external"})
    yield st
    st.close()


# ── 화면 ────────────────────────────────────────────────────────────

def test_history_라우트가_페이지를_돌려준다():
    # 라우트가 statics 를 거치므로 scope 가 필요하다 (캐시 재검증 때문 —
    # tests/test_cache_headers.py). 최소 HTTP scope 만 있으면 된다.
    req = type("R", (), {"scope": {"type": "http", "method": "GET",
                                   "path": "/history", "headers": []}})()
    r = asyncio.run(main.history_page(req))
    assert pathlib.Path(r.path).name == "history.html"
    assert pathlib.Path(r.path).exists()


def test_페이지가_자기_스크립트를_가리킨다():
    """html 과 js 파일 이름이 갈리면 화면이 빈 채로 뜬다."""
    html = (FRONTEND / "history.html").read_text(encoding="utf-8")
    assert "/history.js" in html
    assert (FRONTEND / "history.js").exists()


def test_검사_화면에서_이력으로_갈_수_있다():
    """링크가 없으면 주소를 아는 사람만 쓰는 화면이 된다."""
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert 'href="/history"' in html


# ── 거르기 ──────────────────────────────────────────────────────────

def test_출처로_거른다(store, monkeypatch):
    monkeypatch.setattr(main, "store", store)
    r = asyncio.run(main.robot_events(source_filter="external"))
    assert [e["source"] for e in r["events"]] == ["external"]
    assert r["persisted"] is True


def test_시각으로_거른다(store, monkeypatch):
    monkeypatch.setattr(main, "store", store)
    r = asyncio.run(main.robot_events(since=2500.0))
    assert [e["ts"] for e in r["events"]] == [3000.0]


def test_거르지_않으면_전부(store, monkeypatch):
    monkeypatch.setattr(main, "store", store)
    r = asyncio.run(main.robot_events())
    assert len(r["events"]) == 3
    assert [e["ts"] for e in r["events"]] == [3000.0, 2000.0, 1000.0]  # 최신 먼저


def test_거르기에도_상한이_걸린다(tmp_path, monkeypatch):
    """?limit=1000000&source=web 로 상한을 우회할 수 있으면 의미가 없다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        for i in range(LIST_LIMIT_MAX + 5):
            st.save_motion({**EV, "ts": 1000.0 + i, "source": "web"})
        monkeypatch.setattr(main, "store", st)
        r = asyncio.run(main.robot_events(limit=10 ** 9, source_filter="web"))
        assert len(r["events"]) == LIST_LIMIT_MAX
    finally:
        st.close()


def test_source_파라미터가_전역_source_를_가리지_않는다(store, monkeypatch):
    """`source` 는 모션 소스 객체를 담은 전역 이름이기도 하다.

    쿼리 파라미터를 그냥 `source` 로 두면 함수 안에서 전역이 문자열로
    가려져, `getattr(source, "motion")` 이 조용히 None 이 되고 moving 이
    영원히 False 가 된다. 에러가 안 나서 눈으로는 안 보인다.
    """
    class 소스:
        class motion:
            @staticmethod
            def moving():
                return True

    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "source", 소스)
    r = asyncio.run(main.robot_events(source_filter="web"))
    assert r["moving"] is True, "전역 source 가 파라미터에 가려졌습니다"


def test_밖으로_나가는_이름은_source_그대로다():
    """프론트는 ?source= 로 부른다. alias 를 지우면 거르기가 통째로 무시된다."""
    from fastapi.routing import APIRoute
    route = next(r for r in main.app.routes
                 if isinstance(r, APIRoute) and r.path == "/api/robot/events")
    names = {p.alias for p in route.dependant.query_params}
    assert {"limit", "source", "since"} <= names, names


# ── DB 가 꺼져 있을 때 ──────────────────────────────────────────────

def test_DB_없이도_거르기가_먹는다(monkeypatch):
    """DB_PATH 가 비면 메모리 링만 남는다. 그때 거르기가 조용히 무시되면
    화면은 "외부 조작만" 을 골라놓고 전부를 보게 된다."""
    class 로그:
        @staticmethod
        def moving():
            return False

        @staticmethod
        def recent(limit):
            return [{**EV, "id": 1, "source": "web"},
                    {**EV, "id": 2, "source": "external"}]

    class 소스:
        motion = 로그

    monkeypatch.setattr(main, "store", None)
    monkeypatch.setattr(main, "source", 소스)
    r = asyncio.run(main.robot_events(source_filter="external"))
    assert [e["id"] for e in r["events"]] == [2]
    assert r["persisted"] is False


# ── 빈 목록의 이유를 가려주는 값 ────────────────────────────────────

def test_전체_건수를_같이_준다(store, monkeypatch):
    """거르기 결과가 0 건일 때, 화면이 "거르기 탓" 과 "아예 없음" 을 갈라야 한다."""
    monkeypatch.setattr(main, "store", store)
    r = asyncio.run(main.robot_events(source_filter="external"))
    assert len(r["events"]) == 1
    assert r["total"] == 3                       # 거르기와 무관한 전체


def test_위치를_못_받으면_그렇다고_알린다(store, monkeypatch):
    """움직임이 0 건인 진짜 원인이 여기였다 — 위치가 안 들어오면 영원히 0 건이다."""
    class 소스:
        telemetry = {}                           # 아무것도 안 들어온 상태
        class motion:
            @staticmethod
            def moving():
                return False

    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "source", 소스)
    assert asyncio.run(main.robot_events())["pose_source"] is None


def test_위치가_들어오면_어느_채널인지_알린다(store, monkeypatch):
    import time as t

    class 소스:
        telemetry = {"posx": [1.0, 2.0, 3.0], "t_posx": t.time()}
        class motion:
            @staticmethod
            def moving():
                return False

    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "source", 소스)
    assert asyncio.run(main.robot_events())["pose_source"] == "posx"


def test_관절값이_이벤트에_실려_나간다(tmp_path, monkeypatch):
    """히스토리의 자세 개략도가 이 값으로 그려진다. 여기서 빠지면 화면은
    TCP 로 역산한 근사만 그리게 된다 — 조용히 정확도만 떨어진다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion({**EV, "from_joints": [0.0, 10.0, 20.0, 0.0, 30.0, 0.0],
                        "to_joints": [0.0, 11.0, 22.0, 0.0, 33.0, 0.0]})
        monkeypatch.setattr(main, "store", st)
        ev = asyncio.run(main.robot_events())["events"][0]
        assert ev["from_joints"][1] == 10.0
        assert ev["to_joints"][4] == 33.0
    finally:
        st.close()


def test_관절값을_받고_있는지_알린다(store, monkeypatch):
    """자세가 안 남는 이유가 "안 움직였다" 인지 "관절을 못 받는다" 인지를
    화면이 스스로 말해야 한다 (pose_source 와 같은 이유)."""
    import time as t

    class 소스:
        telemetry = {"posx": [1.0, 2.0, 3.0], "t_posx": t.time(),
                     "joints": [0.0] * 6, "t_joints": t.time()}
        class motion:
            @staticmethod
            def moving():
                return False

    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "source", 소스)
    assert asyncio.run(main.robot_events())["joints_live"] is True

    소스.telemetry = {"posx": [1.0, 2.0, 3.0], "t_posx": t.time()}   # 관절만 없다
    assert asyncio.run(main.robot_events())["joints_live"] is False


def test_합성_모드에서는_pose_source_를_넣지_않는다(store, monkeypatch):
    """None 으로 넣으면 화면이 "위치를 못 받고 있다" 로 잘못 읽는다.

    합성 소스에는 telemetry 가 아예 없다 (source.Source 는 만들지 않는다).
    """
    class 소스:
        class motion:
            @staticmethod
            def moving():
                return False

    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "source", 소스)
    assert "pose_source" not in asyncio.run(main.robot_events())
