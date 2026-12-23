#!/usr/bin/env python3
"""이력 저장 — 목록 조회 상한.

    cd backend && python3 -m pytest tests/test_store.py -q

`/api/runs?limit=` 는 화면이 40 만 쓰지만 API 는 누구나 부를 수 있다.
상한이 없으면 `?limit=1000000` 한 번이 전체 이력을 SQLite 에서 읽어
tailnet 회선으로 밀어낸다 — 검사 중에 그러면 그대로 체감된다.
"""

import asyncio

import pytest

import app.main as main
from app.store import LIST_LIMIT_DEFAULT, LIST_LIMIT_MAX, Store, clamp_limit


def test_상한과_하한을_자른다():
    assert clamp_limit(10 ** 9) == LIST_LIMIT_MAX
    assert clamp_limit(LIST_LIMIT_MAX + 1) == LIST_LIMIT_MAX
    assert clamp_limit(0) == 1
    assert clamp_limit(-5) == 1          # LIMIT -1 은 SQLite 에서 '전부' 다
    assert clamp_limit(40) == 40         # 화면이 쓰는 값은 그대로


def test_숫자가_아니면_기본값():
    for junk in (None, "", "40개", [], {}):
        assert clamp_limit(junk) == LIST_LIMIT_DEFAULT
    assert clamp_limit("40") == 40       # 문자열 숫자는 받아준다


@pytest.fixture
def store(tmp_path):
    st = Store(tmp_path / "t.sqlite3")
    for i in range(LIST_LIMIT_MAX + 5):
        st.save({"index": i, "label": f"#{i}", "verdict": "ok", "reasons": []},
                [[0.0, 0.0, 0.0]])
    yield st
    st.close()


def test_store_가_스스로_자른다(store):
    """라우트 말고 다른 데서 불러도 상한이 사라지면 안 된다."""
    assert len(store.list(limit=10 ** 9)) == LIST_LIMIT_MAX
    assert len(store.list(limit=-1)) == 1
    assert len(store.list(limit="터무니없는 값")) == LIST_LIMIT_DEFAULT


def test_라우트가_자른_값을_알려준다(store, monkeypatch):
    """조용히 자르면 부른 쪽은 이력이 그것뿐인 줄 안다."""
    monkeypatch.setattr(main, "store", store)
    r = asyncio.run(main.list_runs(limit=10 ** 9))
    assert r["limit"] == LIST_LIMIT_MAX
    assert r["limit_max"] == LIST_LIMIT_MAX
    assert len(r["runs"]) == LIST_LIMIT_MAX

    r = asyncio.run(main.list_runs(limit=40))
    assert r["limit"] == 40 and len(r["runs"]) == 40


def test_라벨은_저장한_그대로_돌아온다(tmp_path):
    """프론트는 이 값을 textContent 로만 붙인다 (app.js loadHistory).
    백엔드에서 escape 하지 않는다 — CSV·리플레이가 원본을 봐야 한다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        raw = '<img src=x onerror=alert(1)>'
        rid = st.save({"index": 1, "label": raw, "verdict": "ng", "reasons": []},
                      [[0.0, 0.0, 0.0]])
        assert st.get(rid)["label"] == raw
        assert st.list(limit=1)[0]["label"] == raw
    finally:
        st.close()


# ── 움직임 기록 ────────────────────────────────────────────────────────
#
# 이 표는 검사 이력과 다른 것을 담는다 — **웹이 시키지 않은 움직임**까지.
# 티칭 펜던트나 남의 SSH 로 움직인 것도 여기 남아야, 나중에 "그때 뭐가
# 움직였지" 를 되돌아볼 수 있다.

EV = {"ts": 1000.0, "ended_ts": 1003.5, "duration_s": 3.5,
      "source": "external", "label": "외부 조작 (펜던트 또는 SSH)",
      "path_mm": 128.0, "dist_mm": 4.7, "rot_deg": 12.0, "peak_mm_s": 20.5,
      "from": [1.0, 2.0, 3.0, 0.0, 0.0, 0.0],
      "to": [1.0, 2.0, 131.0, 0.0, 0.0, 12.0]}


def test_움직임이_저장되고_그대로_돌아온다(tmp_path):
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion(EV)
        got = st.list_motions()[0]
        assert got["source"] == "external"
        assert got["path_mm"] == 128.0
        assert got["dist_mm"] == 4.7          # 순변위와 지나온 거리를 따로 남긴다
        assert got["from"] == EV["from"] and got["to"] == EV["to"]
        assert "펜던트" in got["label"]
    finally:
        st.close()


def test_최신이_먼저_나온다(tmp_path):
    st = Store(tmp_path / "t.sqlite3")
    try:
        for i in range(5):
            st.save_motion({**EV, "ts": 1000.0 + i, "label": f"#{i}"})
        got = st.list_motions()
        assert [g["label"] for g in got] == ["#4", "#3", "#2", "#1", "#0"]
    finally:
        st.close()


def test_출처와_시각으로_거를_수_있다(tmp_path):
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion({**EV, "ts": 1000.0, "source": "web"})
        st.save_motion({**EV, "ts": 2000.0, "source": "external"})
        assert len(st.list_motions(source="external")) == 1
        assert len(st.list_motions(since=1500.0)) == 1
    finally:
        st.close()


def test_움직임_조회에도_상한이_걸린다(tmp_path):
    """검사 이력과 같은 이유다 — ?limit=1000000 한 번에 전부 읽히면 안 된다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        for i in range(LIST_LIMIT_MAX + 5):
            st.save_motion({**EV, "ts": 1000.0 + i})
        assert len(st.list_motions(limit=10 ** 9)) == LIST_LIMIT_MAX
    finally:
        st.close()


def test_관절값도_같이_저장된다(tmp_path):
    """자세 개략도를 되살리는 값이다. TCP 만 남으면 팔 모양은 못 되돌린다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion({**EV,
                        "from_joints": [0.0, 10.0, 20.0, 0.0, 30.0, 0.0],
                        "to_joints": [0.0, 12.0, 25.0, 0.0, 33.0, 0.0]})
        got = st.list_motions()[0]
        assert got["from_joints"] == [0.0, 10.0, 20.0, 0.0, 30.0, 0.0]
        assert got["to_joints"][4] == 33.0
    finally:
        st.close()


def test_관절값이_없던_기록도_그대로_읽힌다(tmp_path):
    """관절값을 남기기 전에 쌓인 행이 있다. 그것 때문에 목록이 죽으면 안 된다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion(EV)                        # from_joints 자체가 없다
        got = st.list_motions()[0]
        assert got["from_joints"] is None and got["to_joints"] is None
    finally:
        st.close()


def test_그리퍼_개폐도_같이_저장된다(tmp_path):
    """히스토리 재생이 집게 개폐를 그리는 값이다 (frontend/public/history.js)."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion({**EV, "from_grip": "open", "to_grip": "closed"})
        got = st.list_motions()[0]
        assert got["from_grip"] == "open" and got["to_grip"] == "closed"
    finally:
        st.close()


def test_그리퍼가_없던_기록도_그대로_읽힌다(tmp_path):
    """대부분의 행이 이렇다 — 웹이 낸 동작에만 남기기 때문이다
    (app/motion_log.py _close). 화면은 그걸 "모름"(점선)으로 그린다."""
    st = Store(tmp_path / "t.sqlite3")
    try:
        st.save_motion(EV)                        # from_grip 자체가 없다
        got = st.list_motions()[0]
        assert got["from_grip"] is None and got["to_grip"] is None
    finally:
        st.close()


def test_예전_DB_에_관절_칸이_붙는다(tmp_path):
    """실습 중 쌓인 DB 를 지우지 않고 칸만 더한다 (store.LATE_COLUMNS).

    ALTER 가 빠지면 INSERT 가 통째로 실패해서 **움직임이 하나도 안 쌓인다.**
    화면에는 빈 목록으로만 보인다.
    """
    import sqlite3

    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(str(path))
    db.executescript("""
        CREATE TABLE motions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
            ended_ts REAL, duration_s REAL, source TEXT NOT NULL, label TEXT,
            path_mm REAL, dist_mm REAL, rot_deg REAL, peak_mm_s REAL,
            from_pose TEXT, to_pose TEXT);
    """)
    db.execute("INSERT INTO motions (ts, source, label) VALUES (900.0,'web','예전 것')")
    db.commit(); db.close()

    st = Store(path)
    try:
        cols = {r["name"] for r in st.db.execute("PRAGMA table_info(motions)")}
        assert {"from_joints", "to_joints", "from_grip", "to_grip"} <= cols
        st.save_motion({**EV, "ts": 1000.0, "to_joints": [1.0] * 6})
        got = st.list_motions()
        assert [g["label"] for g in got] == [EV["label"], "예전 것"]
        assert got[0]["to_joints"] == [1.0] * 6
        assert got[1]["to_joints"] is None        # 예전 행은 비어 있다
    finally:
        st.close()


def test_기존_DB_에도_표가_생긴다(tmp_path):
    """실습 중 쌓인 DB 를 지우게 만들면 안 된다."""
    path = tmp_path / "t.sqlite3"
    st = Store(path); st.close()                 # 예전 스키마로 한 번 만들고
    st = Store(path)                             # 다시 열면 motions 가 있어야
    try:
        st.save_motion(EV)
        assert len(st.list_motions()) == 1
    finally:
        st.close()
