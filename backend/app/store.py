#!/usr/bin/env python3
"""검사 이력 저장. SQLite 파일 하나.

왜 SQLite 인가
    설치할 것이 없다. 파일 하나라 백업이 복사고, 발표 당일 DB 서버가 안 뜨는
    사고가 없다. 하루 수백 건 규모에 서버형 DB 를 쓸 이유가 없다.

곡선은 왜 별도 테이블이 아닌가
    한 번 검사에 2000점쯤 나온다. 곡선 안을 검색할 일이 없고 통째로 다시 그릴
    뿐이라, 압축해서 한 칸에 넣는다. 행으로 풀면 수십만 행이 되고 얻는 게 없다.

관리한계
    정상 샘플들의 지표로 세운다(제안서 §6). 어느 검사를 기준선으로 쓸지는
    사람이 고른다 — 자동으로 정하면 불량이 섞였을 때 기준이 조용히 망가진다.
"""

import json
import os
import pathlib
import sqlite3
import threading
import time
import zlib


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL    NOT NULL,          -- epoch 초
    idx           INTEGER,                   -- 트레이 인덱스
    label         TEXT,                      -- 합성 모드의 곡선 이름 등
    verdict       TEXT    NOT NULL,          -- ok | margin | ng
    break_loose_n REAL,
    glide_mean_n  REAL,
    ripple_pp_n   REAL,
    reasons       TEXT,                      -- JSON 배열
    limits_json   TEXT,                      -- 판정에 쓴 관리한계. 기준이 바뀌어도 재현하려면 필요
    n_samples     INTEGER,
    curve         BLOB,                      -- zlib 압축된 JSON [[t,disp,force], ...]
    is_baseline   INTEGER NOT NULL DEFAULT 0,-- 관리한계 수립에 쓸 것인지
    contact_z_mm  REAL                       -- 이 곡선의 변위 원점이 된 접촉 Z (TCP, 베이스 기준)
);
CREATE INDEX IF NOT EXISTS idx_runs_ts ON runs(ts DESC);
CREATE INDEX IF NOT EXISTS idx_runs_baseline ON runs(is_baseline);

-- 로봇이 실제로 움직인 기록. **웹이 시키지 않은 것도 들어온다** — 티칭
-- 펜던트나 남의 SSH 로 움직인 것까지 (app/motion_log.py). 검사와 무관한
-- 움직임도 남으므로 runs 와 따로 둔다.
CREATE TABLE IF NOT EXISTS motions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,     -- 동작이 시작된 epoch 초
    ended_ts    REAL,
    duration_s  REAL,
    source      TEXT    NOT NULL,     -- web | node | external (추정이다)
    label       TEXT,                 -- "조그 X+ 5mm" · "외부 조작 (펜던트 또는 SSH)"
    path_mm     REAL,                 -- 실제로 지나온 거리
    dist_mm     REAL,                 -- 순변위(시작→끝). 왕복이면 작다
    rot_deg     REAL,
    peak_mm_s   REAL,
    from_pose   TEXT,                 -- JSON [x,y,z,rx,ry,rz]
    to_pose     TEXT,
    -- 그 순간의 관절값 JSON [J1..J6] (deg). 못 받고 있었으면 null 이다.
    -- TCP 만으로는 자세를 되살릴 수 없다 — 같은 자리를 팔꿈치가 선 자세로도
    -- 접힌 자세로도 잡는다 (app/motion_log.py pick_joints).
    from_joints TEXT,
    to_joints   TEXT,
    -- 그 동작의 시작·끝 그리퍼 상태 ("open"·"closed"). **웹이 낸 동작에만**
    -- 들어온다 (app/motion_log.py _close). 나머지는 null 이고, 히스토리
    -- 화면은 그걸 "모름"(점선)으로 그린다.
    from_grip   TEXT,
    to_grip     TEXT
);
CREATE INDEX IF NOT EXISTS idx_motions_ts ON motions(ts DESC);
"""



#: 뒤늦게 생긴 칸 — (테이블, 칸, 타입). _migrate 가 없는 것만 붙인다.
#: 여기에 한 줄 더하는 것이, 실습 중 쌓인 DB 를 지우는 것보다 항상 낫다.
LATE_COLUMNS = (
    ("runs", "contact_z_mm", "REAL"),
    # 히스토리의 자세 개략도가 쓴다 (frontend/public/history.js).
    ("motions", "from_joints", "TEXT"),
    ("motions", "to_joints", "TEXT"),
    # 히스토리 재생이 집게 개폐를 그린다 (frontend/public/history.js).
    ("motions", "from_grip", "TEXT"),
    ("motions", "to_grip", "TEXT"),
)


#: 이력 목록의 기본 개수와 상한. 상한이 없으면 `?limit=1000000` 한 번에
#: 전체 이력을 읽어 SQLite 와 tailnet 회선을 같이 붙든다. 화면은 40 만 쓴다.
LIST_LIMIT_DEFAULT = 100
LIST_LIMIT_MAX = 200


def clamp_limit(limit, default=LIST_LIMIT_DEFAULT):
    """1..LIST_LIMIT_MAX 로 자른다. 숫자가 아니면 기본값."""
    try:
        n = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, LIST_LIMIT_MAX))


class Store:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 백엔드는 스레드가 여럿이다(ROS 브리지 + asyncio). 연결 하나를 잠금으로 보호한다.
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript(SCHEMA)
            self._migrate()
            self.db.commit()

    def _migrate(self):
        """이미 만들어진 DB 에 뒤늦게 생긴 칸을 채운다.

        CREATE TABLE IF NOT EXISTS 는 **기존 테이블을 고치지 않는다.** 실습 중
        쌓인 DB 를 지우게 만들지 않으려면 여기서 따로 붙여야 한다.
        """
        have = {}
        for table, col, decl in LATE_COLUMNS:
            if table not in have:
                have[table] = {r["name"] for r
                               in self.db.execute(f"PRAGMA table_info({table})")}
            if col not in have[table]:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                have[table].add(col)
                print(f"[store] 스키마 이관: {table}.{col} 추가")

    def close(self):
        with self.lock:
            self.db.close()

    # ── 쓰기 ──────────────────────────────────────────────────────────
    def save(self, result, samples):
        """판정 결과 + 곡선을 저장하고 id 를 돌려준다."""
        curve = zlib.compress(
            json.dumps([[round(v, 4) for v in s] for s in samples]).encode())
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO runs (ts, idx, label, verdict, break_loose_n,"
                " glide_mean_n, ripple_pp_n, reasons, limits_json, n_samples, curve,"
                " contact_z_mm)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), result.get("index"), result.get("label"),
                 result["verdict"], result.get("break_loose_n"),
                 result.get("glide_mean_n"), result.get("ripple_pp_n"),
                 json.dumps(result.get("reasons", []), ensure_ascii=False),
                 json.dumps(result.get("limits"), ensure_ascii=False),
                 len(samples), curve, result.get("contact_z_mm")))
            self.db.commit()
            return cur.lastrowid

    # ── 움직임 기록 ───────────────────────────────────────────────────
    def save_motion(self, ev):
        """움직임 이벤트 하나."""
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO motions (ts, ended_ts, duration_s, source, label,"
                " path_mm, dist_mm, rot_deg, peak_mm_s, from_pose, to_pose,"
                " from_joints, to_joints, from_grip, to_grip)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ev.get("ts"), ev.get("ended_ts"), ev.get("duration_s"),
                 ev.get("source", "?"), ev.get("label"),
                 ev.get("path_mm"), ev.get("dist_mm"), ev.get("rot_deg"),
                 ev.get("peak_mm_s"),
                 json.dumps(ev.get("from"), ensure_ascii=False),
                 json.dumps(ev.get("to"), ensure_ascii=False),
                 json.dumps(ev.get("from_joints"), ensure_ascii=False),
                 json.dumps(ev.get("to_joints"), ensure_ascii=False),
                 ev.get("from_grip"), ev.get("to_grip")))
            self.db.commit()
            return cur.lastrowid

    def count_motions(self):
        """거르기와 무관한 전체 건수.

        목록이 비었을 때 "거른 결과가 없다" 와 "애초에 한 건도 안 쌓였다" 는
        전혀 다른 문제인데, 화면에는 둘 다 빈 목록으로 보인다. 실제로 그걸
        구분하지 못해 원인을 찾는 데 시간이 걸렸다.
        """
        with self.lock:
            return self.db.execute("SELECT COUNT(*) n FROM motions").fetchone()["n"]

    def list_motions(self, limit=LIST_LIMIT_DEFAULT, source=None, since=None):
        """최신 것부터. limit 은 여기서도 자른다 (list() 와 같은 이유)."""
        sql = ("SELECT id, ts, ended_ts, duration_s, source, label, path_mm,"
               " dist_mm, rot_deg, peak_mm_s, from_pose, to_pose,"
               " from_joints, to_joints, from_grip, to_grip FROM motions")
        where, args = [], []
        if source:
            where.append("source=?")
            args.append(source)
        if since is not None:
            where.append("ts>=?")
            args.append(float(since))
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY ts DESC LIMIT ?"
        args.append(clamp_limit(limit))
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["from"] = json.loads(d.pop("from_pose") or "null")
            d["to"] = json.loads(d.pop("to_pose") or "null")
            # 관절값을 남기기 전에 쌓인 행은 칸이 NULL 이다 (_migrate 가 칸만
            # 붙인다). 화면은 그때 TCP 로 역산해서 근사로 그린다.
            d["from_joints"] = json.loads(d["from_joints"] or "null")
            d["to_joints"] = json.loads(d["to_joints"] or "null")
            out.append(d)
        return out

    # ── 읽기 ──────────────────────────────────────────────────────────
    @staticmethod
    def _row(r, with_curve=False):
        d = {
            "id": r["id"], "ts": r["ts"], "index": r["idx"], "label": r["label"],
            "verdict": r["verdict"],
            "break_loose_n": r["break_loose_n"],
            "glide_mean_n": r["glide_mean_n"],
            "ripple_pp_n": r["ripple_pp_n"],
            "reasons": json.loads(r["reasons"] or "[]"),
            "n_samples": r["n_samples"],
            "is_baseline": bool(r["is_baseline"]),
            "contact_z_mm": r["contact_z_mm"],
        }
        if with_curve:
            d["limits"] = json.loads(r["limits_json"] or "null")
            d["curve"] = json.loads(zlib.decompress(r["curve"])) if r["curve"] else []
        return d

    #: 목록에 필요한 칸. curve/limits_json 은 뺀다 — SELECT * 로 두면
    #: 곡선 BLOB 까지 디스크에서 읽어놓고 _row() 가 버린다.
    _LIST_COLS = ("id, ts, idx, label, verdict, break_loose_n, glide_mean_n,"
                  " ripple_pp_n, reasons, n_samples, is_baseline, contact_z_mm")

    def list(self, limit=LIST_LIMIT_DEFAULT, verdict=None):
        """곡선은 빼고 목록만. 목록에 2000점씩 실어 보내면 느려진다.

        limit 은 여기서도 자른다. 라우트가 이미 자르지만, 이 메서드는 라우트
        말고도 불릴 수 있고 그때 상한이 사라지면 안 된다.
        """
        sql = f"SELECT {self._LIST_COLS} FROM runs"
        args = []
        if verdict:
            sql += " WHERE verdict=?"
            args.append(verdict)
        sql += " ORDER BY ts DESC LIMIT ?"
        args.append(clamp_limit(limit))
        with self.lock:
            return [self._row(r) for r in self.db.execute(sql, args)]

    def get(self, run_id):
        with self.lock:
            r = self.db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._row(r, with_curve=True) if r else None

    def summary(self):
        with self.lock:
            rows = self.db.execute(
                "SELECT verdict, COUNT(*) n FROM runs GROUP BY verdict").fetchall()
            total = self.db.execute("SELECT COUNT(*) n FROM runs").fetchone()["n"]
            base = self.db.execute(
                "SELECT COUNT(*) n FROM runs WHERE is_baseline=1").fetchone()["n"]
        return {"total": total, "baseline": base,
                "by_verdict": {r["verdict"]: r["n"] for r in rows}}



def make_store():
    """DB_PATH 가 비어 있으면 저장하지 않는다 (None 반환)."""
    path = os.environ.get("DB_PATH", "./data/inspection.sqlite3")
    if not path:
        print("[store] DB_PATH 가 비어 있어 이력을 저장하지 않습니다")
        return None
    try:
        s = Store(path)
        print(f"[store] 이력 저장 → {s.path}")
        return s
    except Exception as exc:
        # 저장이 안 되더라도 검사는 계속되어야 한다.
        print(f"[store] 이력 저장을 켜지 못했습니다 ({exc}). 검사는 계속됩니다.")
        return None
