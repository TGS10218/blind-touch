#!/usr/bin/env python3
"""접촉 감지 흐름 테스트. FastAPI·ROS 없이 돈다 (asyncio + sqlite 만 쓴다).

    cd backend && python3 -m pytest tests/ -q

왜 여기까지 테스트하나
    접촉 Z 는 **곡선 변위축의 원점**이다. 이게 한 군데서라도 끊기면 곡선은
    그려지는데 "어느 높이에서 잰 것인지"만 조용히 사라진다. 화면상으로는
    멀쩡해 보이므로 눈으로 잡히지 않는다.
"""

import asyncio
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.source import SyntheticSource, contract  # noqa: E402


def _collect(source, seconds=25.0):
    """소스를 돌리며 WebSocket 으로 나갈 메시지를 그대로 받아 모은다."""
    async def go():
        q = source.subscribe()
        task = asyncio.create_task(source.run())
        msgs, deadline = [], time.monotonic() + seconds
        try:
            while time.monotonic() < deadline:
                try:
                    msgs.append(json.loads(
                        await asyncio.wait_for(q.get(), timeout=seconds)))
                except asyncio.TimeoutError:
                    break
                if msgs[-1]["kind"] == "result":
                    break
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        return msgs
    return asyncio.run(go())


def test_하강이_가압보다_먼저_온다():
    """접촉 탐색(force)이 곡선(sample)보다 먼저 나와야 화면이 비지 않는다."""
    msgs = _collect(SyntheticSource(rate_hz=400.0, gap_sec=0.0))
    kinds = [m["kind"] for m in msgs]
    assert "force" in kinds, "하강 중 원시 외력이 나오지 않는다"
    assert "contact" in kinds, "접촉 이벤트가 나오지 않는다"
    assert kinds.index("force") < kinds.index("contact") < kinds.index("sample")


def test_게이지가_임계치까지_차오른다():
    """|ΔFz| 가 임계치에 못 미친 채 접촉이 뜨면 게이지가 거짓말을 한다."""
    msgs = _collect(SyntheticSource(rate_hz=400.0, gap_sec=0.0))
    forces = [m["data"] for m in msgs if m["kind"] == "force"]
    contact = next(m["data"] for m in msgs if m["kind"] == "contact")
    assert max(f["delta_fz_n"] for f in forces) >= contact["threshold_n"]
    assert contact["stopped_by_force"] is True
    assert contact["z_mm"] < 400.0, "준비 위치보다 아래에서 닿아야 한다"


def test_접촉_Z가_결과까지_따라간다():
    """result 에 실려야 이력에 저장되고, 곡선을 다시 볼 때 원점을 되찾는다."""
    msgs = _collect(SyntheticSource(rate_hz=400.0, gap_sec=0.0))
    contact = next(m["data"] for m in msgs if m["kind"] == "contact")
    result = next(m["data"] for m in msgs if m["kind"] == "result")
    assert result["contact_z_mm"] == contact["z_mm"]


def test_새_하강이_시작되면_이전_접촉을_지운다():
    """남겨두면 지금 내려가는 개체의 값처럼 보인다."""
    src = SyntheticSource()
    asyncio.run(src.publish("contact", {"z_mm": 111.0}))
    assert src.latest_contact is not None
    asyncio.run(src.publish("state", {"state": "searching", "index": 1}))
    assert src.latest_contact is None


def test_접촉_필드가_빠지면_바로_터진다():
    """계약을 반만 지킨 메시지가 조용히 흐르면 화면에서만 이상해진다."""
    ok = dict(index=0, z_mm=1.0, delta_fz_n=2.0, threshold_n=3.0,
              stopped_by_force=True)
    assert json.loads(contract.pack_contact(**ok))["z_mm"] == 1.0
    for drop in ok:
        try:
            contract.pack_contact(**{k: v for k, v in ok.items() if k != drop})
        except AssertionError:
            continue
        raise AssertionError(f"{drop} 가 빠졌는데 통과했다")


def test_예전_DB에_칸을_붙이고_기록을_보존한다():
    """실습 중 쌓인 이력을 지우게 만들면 안 된다."""
    from app.store import Store

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "old.sqlite3")
        db = sqlite3.connect(path)
        db.executescript(
            "CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " ts REAL NOT NULL, idx INTEGER, label TEXT, verdict TEXT NOT NULL,"
            " break_loose_n REAL, glide_mean_n REAL, ripple_pp_n REAL,"
            " reasons TEXT, limits_json TEXT, n_samples INTEGER, curve BLOB,"
            " is_baseline INTEGER NOT NULL DEFAULT 0);")
        db.execute(
            "INSERT INTO runs (ts, idx, label, verdict, n_samples, curve, reasons)"
            " VALUES (?,?,?,?,?,?,?)",
            (time.time(), 0, "예전기록", "ok", 2,
             zlib.compress(json.dumps([[0, 0, 0], [1, 1, 1]]).encode()), "[]"))
        db.commit()
        db.close()

        store = Store(path)
        rows = store.list()
        assert len(rows) == 1 and rows[0]["label"] == "예전기록"
        assert rows[0]["contact_z_mm"] is None      # 없던 값은 비어 있을 뿐

        rid = store.save({"verdict": "ng", "index": 1, "label": "새기록",
                          "contact_z_mm": 291.5, "reasons": [], "limits": None},
                         [[0, 0, 0], [1, 1, 1]])
        assert store.get(rid)["contact_z_mm"] == 291.5
        store.close()

        Store(path).close()   # 재기동해도 ALTER 를 두 번 하지 않는다
