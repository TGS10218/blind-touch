#!/usr/bin/env python3
"""BLIND TOUCH — 검사 셀 웹 백엔드.

    cd backend && source .venv/bin/activate
    uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

ROS 2 를 소싱하지 않아도 뜬다 (합성 곡선으로 동작).
"""

import asyncio
import contextlib
import math
import pathlib
import time as _time
from typing import Annotated

import dotenv

dotenv.load_dotenv()      # backend/.env — source 소스 선택·DB 경로·소싱 경로가 여기서 온다

from fastapi import (Depends, FastAPI, HTTPException, Query, Request,
                     WebSocket, WebSocketDisconnect)
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app import auth, motion_log, node_contract, repo_state, teleop_math
from app.inspection_lifecycle import InspectionLifecycle


def ros_bridge_const(name, default):
    """ros_bridge 의 상수. rclpy 가 없으면 import 가 안 되므로 기본값으로."""
    try:
        from app import ros_bridge
        return getattr(ros_bridge, name, default)
    except Exception:
        return default
from app.source import contract, make_source
from app.store import LIST_LIMIT_DEFAULT, LIST_LIMIT_MAX, clamp_limit, make_store
from app.supervisor import Supervisor


FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "public"

source, mode, store = None, "?", None
sup = Supervisor()        # tmux 세션은 백엔드와 수명이 분리 — reload 에도 살아남는다


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    global source, mode, store
    source, mode = make_source()
    store = make_store()
    source.store = store
    task = asyncio.create_task(source.run())
    print(f"[main] 소스: {mode}")
    warn = auth.startup_warning()
    if warn:
        print(f"[main] 경고: {warn}")
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    if store:
        store.close()


app = FastAPI(title="BLIND TOUCH", lifespan=lifespan)

_JUDGE_SAMPLE_MIN = 5
_JUDGE_SAMPLE_MAX = 20_000
_JUDGE_METRIC_FIELDS = (
    "break_loose_n", "glide_mean_n", "ripple_pp_n",
    "max_force_n", "final_disp_mm", "sample_count",
)


# ── 제어 API 인증 ──────────────────────────────────────────────────────
#
# 로봇을 움직이는 엔드포인트에만 붙는다. 상태·이력·로그·WebSocket 은 그대로
# 열어둔다 — 화면이 붙자마자 보여야 하고, 보는 것으로는 로봇이 안 움직인다.
# 자세한 이유는 app/auth.py.

def operator(request: Request):
    """제어 라우트의 의존성.  `dependencies=[Depends(operator)]`"""
    auth.check(request.headers.get(auth.HEADER))


#: 제어 라우트에 그대로 붙이는 값. 매번 리스트를 새로 쓰지 않도록.
OPERATOR = [Depends(operator)]


@app.exception_handler(auth.OperatorAuthError)
async def _auth_failed(request, exc):
    """프론트의 postJSON() 이 읽는 모양으로 맞춘다 — 다른 실패와 같은 {ok,message}.

    auth 필드는 프론트가 "토큰을 다시 물어볼지(required) / 서버 설정 문제라
    물어봐야 소용없는지(unconfigured)" 를 가르는 데 쓴다.
    """
    return JSONResponse({"ok": False, "message": exc.message, "auth": exc.kind},
                        status_code=exc.status)


@app.get("/api/status")
async def status():
    return {
        "mode": mode,
        "ros_error": getattr(source, "ros_error", None),
        "state": source.latest_state,
        "result": source.latest_result,
        "contact": source.latest_contact,
        "force": source.latest_force,
        "limits": source.limits,
        "history": bool(store),
        "summary": store.summary() if store else None,
        # 이 서버가 어느 브랜치에서 도는가. 마스터 PC 가 feature 브랜치면
        # 화면과 판정이 조용히 예전 것이 된다 (repo_state 의 설명 참고).
        "repo": repo_state.state(),
    }


@app.get("/api/config")
async def config():
    """프론트가 손으로 베껴 쓰던 상수들. **여기가 유일한 전달 경로다.**

    contract.py 가 단일 진실 원천인데 JS 는 그것을 import 할 수 없다. 예전에는
    app.js 에 `// 서버 teleop_math.RANGE_MM 과 같은 값` 주석을 달아두는 것이
    유일한 안전장치였다 — 값이 갈라져도 아무도 모른다.
    """
    return {
        "teleop": {
            "range_mm": teleop_math.RANGE_MM,
            "range_z_mm": teleop_math.RANGE_Z_MM,
            "step_mm": teleop_math.STEP_MM,
            "step_down_mm": teleop_math.STEP_DOWN_MM,
            "deadband_mm": teleop_math.DEADBAND_MM,
            "watchdog_s": teleop_math.WATCHDOG_S,
            "contact_n": ros_bridge_const("TELEOP_CONTACT_N", 8.0),
        },
        "contact_n": contract.CONTACT_N,
        "jog_step_max": _JOG_STEP_MAX,
        "press_depth_max": _PRESS_DEPTH_MAX,
        "press_speed_max": _PRESS_SPEED_MAX,
        # 두 검사 노드의 어휘 합집합. 한쪽만 내려주면 화면이 다른 쪽 노드의
        # 상태를 모르는 값으로 취급한다 (node_contract).
        "busy_states": list(node_contract.busy_states()),
        "states": list(node_contract.all_states()),
        "verdicts": list(node_contract.verdicts()),
        "severities": list(node_contract.SEVERITIES),
        "verdict_severity": node_contract.verdict_severity(),
        "curve_start_states": sorted(node_contract.CURVE_START_STATES),
        "descent_start_states": sorted(node_contract.DESCENT_START_STATES),
        "node_contract_error": node_contract.load_error,
        "operator_auth": auth.status(),
    }


@app.get("/api/operator-auth")
async def operator_auth_status():
    return auth.status()


def _judge_input(payload):
    """외부 판정 요청을 판정 엔진의 ``[[t, disp, force], ...]``로 정규화한다."""
    if not isinstance(payload, dict):
        raise HTTPException(422, "JSON 객체가 필요합니다")
    raw_samples = payload.get("samples")
    if not isinstance(raw_samples, list):
        raise HTTPException(422, "samples는 배열이어야 합니다")
    if not (_JUDGE_SAMPLE_MIN <= len(raw_samples) <= _JUDGE_SAMPLE_MAX):
        raise HTTPException(
            422,
            f"samples는 {_JUDGE_SAMPLE_MIN}~{_JUDGE_SAMPLE_MAX}개여야 합니다",
        )

    samples = []
    for i, sample in enumerate(raw_samples):
        if not isinstance(sample, (list, tuple)) or len(sample) != 3:
            raise HTTPException(422, f"samples[{i}]는 [t_s, disp_mm, force_n]이어야 합니다")
        if any(isinstance(value, bool) for value in sample):
            raise HTTPException(422, f"samples[{i}]에 숫자가 아닌 값이 있습니다")
        try:
            normalized = [float(value) for value in sample]
        except (TypeError, ValueError):
            raise HTTPException(422, f"samples[{i}]에 숫자가 아닌 값이 있습니다")
        if not all(math.isfinite(value) for value in normalized):
            raise HTTPException(422, f"samples[{i}]에 유한하지 않은 값이 있습니다")
        samples.append(normalized)

    stop_z = payload.get("stop_z")
    if isinstance(stop_z, bool):
        raise HTTPException(422, "stop_z는 유한한 숫자여야 합니다")
    try:
        stop_z = float(stop_z)
    except (TypeError, ValueError):
        raise HTTPException(422, "stop_z는 유한한 숫자여야 합니다")
    if not math.isfinite(stop_z):
        raise HTTPException(422, "stop_z는 유한한 숫자여야 합니다")
    return samples, stop_z


@app.post("/api/judge")
async def judge(payload: dict):
    """측정 곡선을 로봇 노드와 동일한 규칙으로 독립 판정한다.

    로봇 구동이나 DB 저장은 하지 않는 순수 계산 API다. 실측 데이터가 쌓이면
    판정 엔진의 관리한계만 교체하고 이 HTTP 계약은 그대로 유지한다.
    """
    samples, stop_z = _judge_input(payload)
    result = node_contract.evaluate(samples, stop_z)
    if result is None:
        raise HTTPException(
            503,
            "판정 엔진을 사용할 수 없습니다"
            + (f": {node_contract.load_error}" if node_contract.load_error else ""),
        )
    metrics_out = {
        name: result[name] for name in _JUDGE_METRIC_FIELDS if name in result
    }
    return {
        "ok": True,
        "bucket": node_contract.bucket(result.get("code")),
        "code": result.get("code"),
        "verdict": result.get("verdict"),
        "severity": result.get("severity"),
        "stop_z": result.get("stop_z", stop_z),
        "metrics": metrics_out,
        "message": result.get("message", ""),
        "reasons": result.get("reasons", []),
    }


@app.post("/api/operator-auth", dependencies=OPERATOR)
async def operator_auth_set(payload: dict | None = None):
    """인증 강제를 켜고 끈다.

    **이 라우트 자신이 운영자 토큰을 요구한다.** 안 그러면 인증을 켜 둔
    상태에서 아무나 토큰 없이 꺼버리고 제어 API 를 열 수 있다 — 잠금 옆에
    잠기지 않은 스위치를 두는 꼴이다.

    꺼져 있는 동안에는 auth.check() 가 그냥 통과하므로, 이 의존성이
    켜는 것까지 막지는 않는다. 위험한 방향(켜짐→꺼짐)만 잠긴다.
    """
    payload = payload or {}
    enabled = bool(payload.get("enabled"))
    if enabled and not auth.configured_token():
        return JSONResponse(
            {"ok": False,
             "message": "WEB_OPERATOR_TOKEN 이 없어 인증 강제를 켤 수 없습니다",
             "auth": auth.status()},
            status_code=409)
    auth.set_enabled(enabled)
    return {"ok": True, "message": "설정 반영", "auth": auth.status()}


def _need_store():
    if store is None:
        raise HTTPException(503, "이력 저장이 꺼져 있습니다 (.env 의 DB_PATH 확인)")
    return store


@app.get("/api/runs")
async def list_runs(limit: int = LIST_LIMIT_DEFAULT, verdict: str | None = None):
    """이력 목록. 곡선은 빼고 보낸다 — 2000점씩 실으면 느려진다.

    limit 은 1..LIST_LIMIT_MAX 로 자른다. 422 로 되돌리지 않고 자르는 쪽을
    고른 이유는, 이 값이 화면이 아니라 대개 사람이 손으로 친 curl 에서
    오기 때문이다 — 큰 값을 쳤을 때 에러보다 상한만큼 주는 편이 낫다.
    자른 경우 응답의 limit 으로 알린다.
    """
    n = clamp_limit(limit)
    return {"runs": _need_store().list(limit=n, verdict=verdict),
            "limit": n, "limit_max": LIST_LIMIT_MAX}


@app.get("/api/runs/{run_id}")
async def get_run(run_id: int):
    run = _need_store().get(run_id)
    if run is None:
        raise HTTPException(404, f"{run_id} 번 검사가 없습니다")
    return run


@app.get("/api/runs/{run_id}/csv")
async def get_run_csv(run_id: int):
    """곡선을 CSV 로. 리플레이 노드가 그대로 읽는 형식이다."""
    run = _need_store().get(run_id)
    if run is None:
        raise HTTPException(404, f"{run_id} 번 검사가 없습니다")
    lines = [f"# run_id={run_id}", f"# verdict={run['verdict']}",
             f"# ts={run['ts']}"]
    if run.get("contact_z_mm") is not None:
        # 변위 원점. 이게 없으면 나중에 곡선을 봐도 어느 높이에서 잰 건지 모른다.
        lines.append(f"# contact_z_mm={run['contact_z_mm']}")
    lines.append(",".join(contract.CSV_HEADER))
    lines += [f"{t:.4f},{d:.4f},{f:.4f}" for t, d, f in run["curve"]]
    return PlainTextResponse(
        "\n".join(lines) + "\n",
        headers={"Content-Disposition": f'attachment; filename="run_{run_id}.csv"'})




# 다른 로봇 명령과 마찬가지로 스레드로 넘긴다. ROS 모드에서 source.start() 는
# node.call() 로 이어져 wait_for_service(3초) + 폴링 3초가 되는데, async 핸들러
# 안에서 직접 부르면 그동안 **uvicorn 이벤트 루프 전체가 얼어붙는다** — 검사
# 노드가 안 떠 있는 흔한 상황에서 3~6초간 WebSocket 도, /api/estop 요청 자체도
# 디스패치되지 못한다. 로봇이 움직이는 중이면 소프트웨어 비상 정지가 그만큼 막힌다.
@app.post("/api/start", dependencies=OPERATOR)
async def start():
    if not hasattr(source, "start"):
        return JSONResponse({"ok": False, "message": "미지원"}, status_code=503)
    ok, msg = (await asyncio.to_thread(source.start)) or (True, "시작")
    return JSONResponse({"ok": bool(ok), "message": msg},
                        status_code=200 if ok else 503)


@app.post("/api/stop", dependencies=OPERATOR)
async def stop():
    """검사 안전 정지를 lifecycle 서비스에 위임하고 HTTP 응답만 변환한다."""
    outcome = await _inspection_lifecycle.stop()
    return JSONResponse(outcome.payload, status_code=outcome.status_code)


# ── 수동 조작 — 긴급 정지·홈·조그·미세 가압 ──────────────────────────────
#
# 긴급 정지는 언제나 받는다 (확인창도, busy 검사도 없다 — 비상이니까).
# 나머지 수동 조작은 검사가 도는 중에는 거부한다. 스텝·깊이·속도는 서버가
# 상한을 자른다 — 화면 쪽 값을 믿지 않는다.

def _robot_danger():
    """로봇이 비상정지·서보오프 등이면 그 라벨을, 아니면 None. 5초 지난 값은 안 믿는다."""
    t = getattr(source, "telemetry", None) or {}
    rs = t.get("robot_state")
    if rs and rs.get("danger") and _time.time() - t.get("t_rstate", 0) < 5:
        return rs["label"]
    return None


_JOG_STEP_MAX = 20.0      # mm
_PRESS_DEPTH_MAX = 5.0    # mm
_PRESS_SPEED_MAX = 5.0    # mm/s


def _manual_reject(allow_during_demo=False):
    """수동 조작 공통 거부 사유. 없으면 None. (긴급 정지는 이걸 안 탄다.)

    **수동 조작 경로는 전부 이걸 통과해야 한다.** 예전에는 robot_cmd 가 같은
    네 검사를 인라인으로 다시 썼다. 동작은 같았지만 안전 가드가 두 벌이라,
    한쪽에만 가드를 추가하면 다른 경로가 조용히 뚫린다.

    allow_during_demo 는 데모 명령 자신을 위한 것이다 — 중복 실행 거부는
    demo_motion() 이 스스로 한다.
    """
    if mode != "ros":
        return JSONResponse({"ok": False, "message": "ROS 모드가 아닙니다"},
                            status_code=503)
    ext = sup.external_real()
    if ext.get("active"):
        return JSONResponse(
            {"ok": False,
             "message": "웹 밖(SSH 등)에서 실기 연결 흔적이 감지되어 현재 슬롯 조작을 막습니다. "
                        "real 브링업을 웹으로 넘기거나 SSH 쪽을 먼저 정리하세요"},
            status_code=409)
    if _busy():
        return JSONResponse(
            {"ok": False, "message": "검사 진행 중 — 수동 조작은 긴급 정지만 됩니다"},
            status_code=409)
    demo = getattr(source, "demo", None)
    if demo and demo["running"] and not allow_during_demo:
        return JSONResponse(
            {"ok": False, "message": "데모 모션 동작 중 — 끝나거나 긴급 정지 후에"},
            status_code=409)
    danger = _robot_danger()
    if danger:
        return JSONResponse(
            {"ok": False,
             "message": f"로봇이 {danger} 상태입니다 — 펜던트에서 복구 후 시도하세요"},
            status_code=409)
    return None


@app.post("/api/estop", dependencies=OPERATOR)
async def estop():
    if not hasattr(source, "estop"):
        return JSONResponse({"ok": False, "message": "미지원"}, status_code=503)
    ok, msg = await asyncio.to_thread(source.estop)
    # 실습 프로그램도 함께 끊는다. move_stop 은 지금 동작만 세울 뿐이라
    # 프로그램이 살아 있으면 다음 모션이 바로 나간다 (08/21 실기 사고에서 배움).
    stopped = 0
    for pname in list(sup.programs):
        if pname.startswith("practice") and await asyncio.to_thread(sup._alive, pname):
            ok2, _ = await asyncio.to_thread(sup.stop, pname)
            stopped += bool(ok2)
    if stopped:
        msg = f"{msg} · 실습 프로그램 {stopped}개 정지"
    # ok=False 는 "정지 명령이 컨트롤러까지 가지 않았다" 는 뜻이다. 화면이
    # 이걸 성공으로 읽으면 조작자가 물리 E-Stop 을 누를 타이밍을 놓친다.
    return JSONResponse({"ok": bool(ok), "message": msg, "mode": mode},
                        status_code=200 if ok else 503)


def _pose_diag():
    """움직임이 한 건도 안 잡힐 때 원인을 가려주는 값.

    위치가 안 들어오면 움직임은 영원히 0 건이다. 그런데 화면에는 그냥 빈
    목록으로 보여서, 실제로 "기록이 안 남는다" 는 제보의 원인을 찾는 데
    시간이 걸렸다 (브링업의 use_rt_topic_pub 이 꺼져 있었다 — motion_log
    pick_pose 주석). 빈 목록이 "안 움직였다" 인지 "못 보고 있다" 인지를
    화면이 스스로 말할 수 있어야 한다.

    합성 소스에는 telemetry 가 없다. 그때는 pose_source 를 넣지 않는다 —
    None 으로 넣으면 "위치를 못 받고 있다" 로 잘못 읽힌다.
    """
    tel = getattr(source, "telemetry", None)
    if not isinstance(tel, dict):
        return {}
    now = _time.time()
    _, chan = motion_log.pick_pose(tel, now)
    # 관절값은 위치와 다른 채널(joint_states)로 온다. 이게 안 들어오면
    # 앞으로 쌓일 기록에도 자세가 안 남는다 — 히스토리 화면이 "왜 자세
    # 개략도가 근사로만 나오는가" 를 스스로 설명할 수 있어야 한다.
    return {"pose_source": chan,
            "joints_live": motion_log.pick_joints(tel, now) is not None}


@app.get("/api/robot/events")
async def robot_events(
        limit: int = 50,
        # 전역 `source` (모션 소스 객체) 를 가리면 아래 getattr 이 문자열을
        # 보게 된다. 밖으로 나가는 이름은 ?source= 그대로 두고 안에서만 가른다.
        #
        # Annotated 로 쓴다. `= Query(None, alias=...)` 로 두면 **기본값 자체가
        # Query 객체**라, 이 레포처럼 라우트 함수를 직접 부르는 테스트에서
        # source_filter 가 None 이 아니라 Query 가 되어 SQLite 바인딩이 깨진다.
        source_filter: Annotated[str | None, Query(alias="source")] = None,
        since: float | None = None):
    """로봇이 실제로 움직인 기록. **누가 시켰든 남는다.**

    웹이 낸 명령만이 아니라 티칭 펜던트로 움직인 것, 남이 자기 SSH 에서
    움직인 것도 들어온다 — 컨트롤러가 내보내는 실제 위치를 보기 때문이다
    (app/motion_log.py). 출처는 추정이라 "외부" 로만 적고 단정하지 않는다.

    source 는 web·node·external 중 하나, since 는 epoch 초다. 이력 화면
    (/history) 의 거르기가 이걸 쓴다. 거르기를 프론트에서만 하면 "최근
    200건 안의 외부 조작" 밖에 못 본다 — 어제 펜던트로 만진 것을 찾으려는
    사람이 정확히 그걸 못 찾는다.

    조회라 인증을 걸지 않는다. 지켜보는 사람이 봐야 하는 값이다.
    """
    log = getattr(source, "motion", None)
    moving = bool(log and log.moving())
    # DB 에서 읽는다. 메모리 링은 백엔드를 재시작하면 사라지는데,
    # run_web.sh 는 --reload 라 코드를 저장할 때마다 재시작된다.
    if store is not None:
        try:
            return {"events": store.list_motions(limit=limit, source=source_filter,
                                                 since=since),
                    "moving": moving, "persisted": True,
                    "total": store.count_motions(), **_pose_diag()}
        except Exception as exc:
            print(f"[main] 움직임 기록 조회 실패: {exc}")
    if log is None:
        return {"events": [], "moving": False,
                "note": "움직임 기록이 아직 없습니다"}
    # 메모리 폴백. DB 는 거른 뒤에 자르지만 여기는 자른 뒤에 거른다 —
    # 링이 KEEP(200) 개뿐이라 "거르고 나서 limit 개" 를 채울 수가 없다.
    # 거르기의 정본은 DB 쪽이고, 이건 DB 가 꺼졌을 때의 표시용이다.
    events = log.recent(limit)
    total = len(events)
    if source_filter:
        events = [e for e in events if e.get("source") == source_filter]
    if since is not None:
        events = [e for e in events if (e.get("ts") or 0) >= since]
    return {"events": events, "moving": moving, "persisted": False,
            "total": total, **_pose_diag()}


@app.get("/api/robot/telemetry")
async def robot_telemetry():
    """rt_topic 최신 힘·위치. 평소에는 WebSocket 으로 밀지만, 첫 화면과
    WS 가 끊겼을 때의 폴백으로 남겨둔다 — 같은 스냅샷을 쓴다."""
    return source.telemetry_snapshot() or {}


# ── 마우스 텔레옵 + 그리퍼 ──────────────────────────────────────────────
#
# 좌클릭을 누른 동안 프론트가 목표 오프셋을 계속 보내고(하트비트 겸용),
# 서버는 최신 목표 하나만 유지한 채 동기 소스텝으로 쫓아간다 (latest-wins,
# ros_bridge/teleop_math 참고). 입력이 0.6초 끊기면 체이스가 스스로 선다.
# 우클릭 그리퍼 토글은 모션이 아니라 I/O 라 드래그 중에도 받는다.


@app.post("/api/robot/teleop/start", dependencies=OPERATOR)
async def teleop_start():
    rej = _manual_reject()
    if rej is not None:
        return rej
    if not hasattr(source, "teleop_start"):
        return JSONResponse({"ok": False, "message": "미지원"}, status_code=503)
    ok, msg = await asyncio.to_thread(source.teleop_start)
    return JSONResponse({"ok": bool(ok), "message": msg},
                        status_code=200 if ok else 409)


@app.post("/api/robot/teleop/target", dependencies=OPERATOR)
async def teleop_target(payload: dict | None = None):
    """목표 갱신. 가볍다 — 모션은 체이스 스레드가 낸다. 15Hz 로 불린다."""
    payload = payload or {}
    try:
        dx, dy = float(payload["dx"]), float(payload["dy"])
        dz = float(payload.get("dz", 0.0))        # 휠로 오는 Z. 없으면 0
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "dx/dy/dz 가 숫자가 아닙니다")
    if not hasattr(source, "teleop_target"):
        return JSONResponse({"ok": False, "message": "미지원"}, status_code=503)
    ok, msg = source.teleop_target(dx, dy, dz)
    return {"ok": bool(ok), "message": msg,
            "teleop": getattr(source, "teleop", None)}


@app.post("/api/robot/teleop/stop", dependencies=OPERATOR)
async def teleop_stop():
    if not hasattr(source, "teleop_stop"):
        return {"ok": True, "message": ""}
    ok, msg = source.teleop_stop("정지")
    return {"ok": True, "message": msg}


@app.post("/api/robot/gripper", dependencies=OPERATOR)
async def robot_gripper(payload: dict | None = None):
    """그리퍼 열기/닫기/토글 — DO1/DO2 (DRL grasp/release 와 같은 신호)."""
    payload = payload or {}
    rej = _manual_reject()
    if rej is not None:
        return rej
    if not hasattr(source, "gripper"):
        return JSONResponse({"ok": False, "message": "미지원"}, status_code=503)
    action = payload.get("action", "toggle")
    state = getattr(source, "gripper_state", None)
    if action == "toggle":
        # 상태를 모르면 열기부터 — 모르는 채 닫는 쪽이 더 위험하다.
        close = state == "open"
    elif action in ("open", "close"):
        close = action == "close"
    else:
        raise HTTPException(422, "action 은 toggle/open/close 중 하나여야 합니다")
    ok, msg = await asyncio.to_thread(source.gripper, close)
    return JSONResponse(
        {"ok": bool(ok), "message": msg,
         "gripper": getattr(source, "gripper_state", None)},
        status_code=200 if ok else 503)


@app.post("/api/robot/{cmd}", dependencies=OPERATOR)
async def robot_cmd(cmd: str, payload: dict | None = None):
    payload = payload or {}
    if cmd not in ("home", "jog", "press",
                   "demo", "demo_infinity", "demo_bow", "demo_showcase"):
        raise HTTPException(404, f"{cmd}: 모르는 명령입니다")
    rej = _manual_reject(allow_during_demo=cmd.startswith("demo"))
    if rej is not None:
        return rej

    if cmd.startswith("demo"):
        ok, msg = await asyncio.to_thread(source.demo_motion, cmd)
    elif cmd == "home":
        ok, msg = await asyncio.to_thread(source.home)
    elif cmd == "jog":
        axis = payload.get("axis")
        try:
            direction = 1 if float(payload.get("dir", 0)) > 0 else -1
            step = min(max(float(payload.get("step", 5.0)), 0.5), _JOG_STEP_MAX)
        except (TypeError, ValueError):
            raise HTTPException(422, "dir/step 이 숫자가 아닙니다")
        if axis not in ("x", "y", "z"):
            raise HTTPException(422, "axis 는 x/y/z 중 하나여야 합니다")
        ok, msg = await asyncio.to_thread(source.jog, axis, direction, step)
    else:
        try:
            depth = min(max(float(payload.get("depth", 2.0)), 0.5), _PRESS_DEPTH_MAX)
            speed = min(max(float(payload.get("speed", 2.0)), 0.5), _PRESS_SPEED_MAX)
        except (TypeError, ValueError):
            raise HTTPException(422, "depth/speed 가 숫자가 아닙니다")
        ok, msg = await asyncio.to_thread(source.press, depth, speed)
    return JSONResponse({"ok": bool(ok), "message": msg},
                        status_code=200 if ok else 503)


# ── 프로세스 슈퍼바이저 — 브링업·검사 노드를 웹에서 켜고 끈다 ─────────────
#
# 웹 버튼이 생겨도 지키는 것 (remote-access.md §6, network-setup.md):
#   - 인증을 켜 뒀다면 여기 POST 는 전부 운영자 토큰을 먼저 통과한다
#     (app/auth.py). **기본값은 꺼짐이다** — 실습실 강연에서만 쓰는 전제다.
#     confirm 은 클라이언트가 보내는 값이라 그것만으로는 호출자를 가리지 못하고,
#     인증이 꺼져 있는 동안에는 아래 규칙들이 실제 방어선이다.
#   - 실기(real) 기동은 조작자 이름 + confirm 플래그가 있어야 받는다.
#     화면에서 안전 체크리스트에 동의해야 confirm 이 실린다.
#   - 검사가 도는 중에는 브링업 정지를 거부한다 (force 로만 뚫는다).
#   - 실물은 한 번에 한 명 — 이 잠금은 "이 백엔드가 띄운 세션" 만 안다.
#     다른 사람이 자기 SSH 로 띄운 브링업까지는 못 본다. 슬랙 공지는 계속 필요하다.

#: 지금 검사가 도는 중인가. 브링업을 끊으면 위험한 구간이다.
#:
#: **상태 이름이 노드마다 다르다.** 구 syringe_inspection 은 pressing/judging…,
#: 신 m0609_syringe_inspection 은 inspecting/discharging… 이고 두 어휘의
#: 교집합은 공집합이다. 한쪽 목록만 보면 다른 쪽 노드가 도는 동안 이 잠금이
#: 통째로 풀린다. node_contract 가 둘 다 알고, 모르는 상태는 busy 로 답한다.
def _busy():
    return node_contract.is_busy(source.latest_state.get("state"))


# FastAPI lifespan이 source와 mode를 교체하므로 객체가 아니라 getter를 주입한다.
# stop 순서와 직렬화는 HTTP 라우트가 아닌 lifecycle 서비스가 소유한다.
_inspection_lifecycle = InspectionLifecycle(
    source_getter=lambda: source,
    mode_getter=lambda: mode,
    supervisor=sup,
    busy_check=lambda: _busy(),
)


def _no_software_estop():
    """백엔드가 ROS 에 못 붙었으면 그 사유를, 붙었으면 None.

    make_source() 는 rclpy 임포트가 실패하면 **조용히** 합성 소스로 떨어진다.
    그런데 수퍼바이저는 소스 모드와 무관하게 돌아서, 그 상태에서도 웹으로
    실기 브링업과 실습(실제 모션)을 띄울 수 있다. 문제는 그때:

      - /api/estop 이 SyntheticSource.estop() 으로 가서 move_stop 이
        컨트롤러에 **나가지 않는다.** tmux C-c 로 실습을 끊어도 이미 나간
        모션은 끝까지 진행된다.
      - 검사-중 잠금과 _robot_danger() 가드가 전부 mode == "ros" 조건이라
        같이 사라진다.

    소싱 실수 하나로 긴급 정지가 소리 없이 무력화되는 경로다 (08/21 사고의
    사촌). 그래서 **실제로 팔이 움직이는 기동만** 여기서 막는다 — virtual
    브링업과 그 위의 실습은 그대로 둔다.
    """
    if mode == "ros":
        return None
    why = getattr(source, "ros_error", None) or "원인 미상"
    return (f"백엔드가 ROS 에 연결되지 않았습니다 ({why}). "
            "이 상태에서는 웹 긴급 정지가 컨트롤러에 나가지 않아 실기 기동을 "
            "막습니다 — scripts/run_web.sh 로 소싱된 환경에서 다시 띄우세요. "
            "지금 로봇을 세워야 하면 물리 E-Stop 을 누르세요.")


def _robot_link(proc_status):
    """로봇이 지금 **누군가에게** 붙어 있나. 붙어 있다면 우리인가.

    슈퍼바이저는 자기가 띄운 tmux 세션만 안다. 그래서 다른 사람이 자기
    SSH 나 다른 PC 에서 브링업을 띄우면 화면에는 "정지됨" 으로 보이는데
    로봇은 실제로 누군가에게 물려 있다. 그 상태로 브링업을 시작하면
    **상대 연결이 끊긴다** — 로봇이 움직이는 중이면 위험하다.

    컨트롤러에서 오는 값(joint_states·rt_topic)이 신선한지로 판단한다.
    그건 누가 띄웠든 나오기 때문이다.

    신호가 둘이고 서로 못 보는 곳을 메운다.

    link_up()          컨트롤러에서 값이 오는가 (joint_states·rt_topic).
                       **어느 PC 에서 띄웠든** 잡히지만 무엇이 띄웠는지는 모른다.
    sup.external_real() 이 PC 의 프로세스 목록에 ros2 launch 흔적이 있는가.
                       무엇인지는 알지만 **다른 PC 에서 띄운 것은 못 본다.**

    state
        ours      우리가 띄운 브링업이 살아 있고 값도 온다
        external  값은 오는데 우리 세션이 아니다 — **다른 곳에서 돌고 있다**
        starting  우리 세션은 떴는데 아직 값이 안 온다 (컨트롤러 접속 중)
        down      아무 데서도 안 돈다
    """
    link_up = bool(getattr(source, "link_up", lambda: False)())
    age = getattr(source, "link_age", lambda: None)()
    ours = bool(proc_status.get("programs", {}).get("bringup", {}).get("running"))
    if link_up:
        state = "ours" if ours else "external"
    else:
        state = "starting" if ours else "down"
    out = {"state": state, "age_s": age, "ours": ours,
           # 펜던트가 잡고 있으면 웹 명령은 안 먹는다. 링크와 별개 축이다 —
           # 우리 브링업이 떠 있어도 사람이 펜던트를 잡으면 이게 켜진다.
           "pendant": bool(getattr(source, "pendant_held", lambda: False)())}
    if state == "external":
        # ps 로 잡히면 "이 PC 의 SSH", 안 잡히면 "다른 PC" 쪽이다.
        # 단정하지는 않는다 — ps 가 못 보는 경우가 여러 가지다.
        ext = proc_status.get("external_real") or {}
        out["where"] = "this_pc" if ext.get("active") else "unknown"
    return out


@app.get("/api/proc")
async def proc_status():
    st = await asyncio.to_thread(sup.status)
    st["inspection_busy"] = (
        mode == "ros" and _busy())
    # 실기 브링업이 떠 있는데 백엔드가 합성이면 웹 긴급 정지가 없는 것과 같다.
    # 카드가 그걸 눈에 보이게 띄우려면 소스 모드를 알아야 한다 (_no_software_estop).
    st["source_mode"] = mode
    st.setdefault("external_real", await asyncio.to_thread(sup.external_real))
    st["robot_link"] = _robot_link(st)
    # 검사가 도는 중인데 로봇이 아무 데도 안 붙어 있다 — **모순이다.**
    #
    # 2026-08-27 실기에서 브링업이 스스로 죽었는데(자식 노드가 exit 1) 검사
    # 노드는 그대로 살아서 `inspecting · 슬롯 8/16` 을 계속 발행했다. 명령은
    # 나가지만 로봇은 없고 슬롯 번호만 흘러간다. 화면만 보면 정상 검사다.
    #
    # 칩 두 개("검사 중" 과 "로봇 연결 없음")가 나란히 있었지만, 그 둘이
    # 모순이라는 것은 사람이 조합해서 알아내야 했다. 여기서 판단해 준다 —
    # 화면이 `inspection_busy && state === "down"` 을 복사하면 기준이 두 벌이
    # 되고, 판단이 바뀌는 날 한쪽만 낡는다.
    st["link_lost"] = bool(
        st["inspection_busy"] and st["robot_link"]["state"] == "down")
    return st


#: 초기화가 내리는 순서 — **켠 역순**이다.
#: 실습·검사 노드가 브링업(로봇 연결) 위에 얹혀 있으므로 위에서부터 걷는다.
#: 브링업을 먼저 끊으면 그 위의 노드들이 컨트롤러를 잃은 채 남는다.
_RESET_ORDER = ("practice1", "practice2", "practice3", "node", "bringup")

#: 초기화는 최대 하나만 돈다. 종료에는 프로그램마다 최대 8초가 걸리므로,
#: 연타로 두 요청이 같은 tmux 세션을 동시에 내리게 두지 않는다.
_reset_lock = asyncio.Lock()


@app.post("/api/proc/reset", dependencies=OPERATOR)
async def proc_reset():
    """검사를 안전 정지한 뒤 웹이 띄운 것을 모두 내려 처음 상태로.

    검사 중이면 move_stop(QSTOP)과 /inspection/stop 을 **먼저** 호출한다.
    실패하면 노드나 브링업을 내리지 않는다 — 로봇이 계속 움직일 수 있는데
    제어 연결부터 끊는 것이 더 위험하기 때문이다. 정지가 확인된 뒤에만
    실습 → 검사 노드 → 브링업 순서로 종료한다.

    **이력(DB)은 건드리지 않는다.** 여기서 지우는 것은 실행 중인 프로세스뿐
    이다. 판정 결과는 남는다 — 시연 뒤에 돌아볼 것이 사라지면 안 된다.

    /api/proc/{name}/{action} 과 세그먼트 수가 달라 경로가 겹치지 않는다.
    /api/proc 접두사라 인증 커버리지 테스트(tests/test_auth.py)에 자동으로
    걸린다.
    """
    async with _reset_lock:
        inspection_stopped = False
        if mode == "ros" and _busy():
            if not hasattr(source, "estop"):
                return JSONResponse(
                    {"ok": False, "inspection_stopped": False,
                     "message": "소프트웨어 안전 정지를 지원하지 않아 초기화를 "
                                "중단했습니다 — 물리 E-Stop으로 로봇을 확인하세요"},
                    status_code=503)
            try:
                # 검사 노드는 시퀀스 실행 중 spin_once를 돌리지 않아
                # /inspection/stop 콜백이 늦을 수 있다. estop은 웹 브리지가
                # 컨트롤러의 move_stop(QSTOP)을 직접 호출한 뒤 검사 중단
                # 신호도 보낸다. 그 성공을 확인한 뒤에만 프로세스를 내린다.
                result = await asyncio.to_thread(source.estop)
            except Exception as exc:
                result = False, f"안전 정지 예외: {exc}"
            ok, stop_message = result or (True, "검사 안전 정지")
            if not ok:
                return JSONResponse(
                    {"ok": False, "inspection_stopped": False,
                     "message": "검사를 정지하지 못해 초기화를 중단했습니다 — "
                                f"{stop_message}. 물리 E-Stop으로 로봇을 확인하세요"},
                    status_code=503)
            inspection_stopped = True

        st = await asyncio.to_thread(sup.status)
        progs = st.get("programs", {})
        done, failed = [], []
        for name in _RESET_ORDER:
            if not (progs.get(name) or {}).get("running"):
                continue
            ok, _msg = await asyncio.to_thread(sup.stop, name)
            (done if ok else failed).append(sup.programs[name]["title"])

        if failed:
            return JSONResponse(
                {"ok": False, "inspection_stopped": inspection_stopped,
                 "stopped": done, "failed": failed,
                 "message": "내리지 못한 것: " + ", ".join(failed)},
                status_code=503)
        if not done:
            message = ("검사를 정지하고 처음 상태로 되돌렸습니다"
                       if inspection_stopped else "이미 처음 상태입니다")
            return JSONResponse(
                {"ok": True, "inspection_stopped": inspection_stopped,
                 "stopped": [], "message": message})
        prefix = "검사 정지 → " if inspection_stopped else ""
        return JSONResponse(
            {"ok": True, "inspection_stopped": inspection_stopped,
             "stopped": done,
             "message": prefix + "처음 상태로 되돌렸습니다 — "
                        + ", ".join(done) + " 정지"})


@app.post("/api/proc/{name}/start", dependencies=OPERATOR)
async def proc_start(name: str, payload: dict | None = None):
    payload = payload or {}
    proc_mode = payload.get("mode")
    ext = sup.external_real()
    if name == "bringup" and proc_mode == "real" and ext.get("active"):
        return JSONResponse(
            {"ok": False,
             "message": "웹 밖(SSH 등)에서 이미 실기 연결 흔적이 감지되어 real 기동을 막습니다. "
                        "기존 연결을 정리한 뒤 다시 시도하세요",
             "external_real": ext},
            status_code=409)
    if name.startswith("practice") \
            and mode == "ros" and _busy():
        return JSONResponse(
            {"ok": False, "message": "검사 진행 중 — 실습 프로그램을 띄울 수 없습니다"},
            status_code=409)
    # 다른 곳에서 브링업이 돌고 있으면 시작하는 순간 그 연결이 끊긴다.
    # 컨트롤러는 제어 연결을 하나만 받는다 (network-setup.md). 막지는 않되
    # **끊는다는 것을 알고 누르게** 한다 — 브링업 정지의 force 와 같은 방식.
    if name == "bringup" and not payload.get("takeover"):
        st = await asyncio.to_thread(sup.status)
        st["external_real"] = ext
        link = _robot_link(st)
        if link["state"] == "external":
            return JSONResponse(
                {"ok": False, "robot_link": link,
                 "message": "다른 곳에서 브링업이 돌고 있습니다 (이 웹이 띄운 것이 아닙니다). "
                            "지금 시작하면 그쪽 연결이 끊깁니다 — 로봇이 움직이는 중이면 "
                            "위험합니다. 슬랙으로 확인한 뒤 takeover 로 다시 시도하세요"},
                status_code=409)
    if proc_mode == "real" and not payload.get("confirm"):
        return JSONResponse(
            {"ok": False,
             "message": "실기 기동은 안전 체크리스트 확인(confirm)이 필요합니다"},
            status_code=428)
    # 실제로 팔이 움직이는 기동인가 — real 브링업이거나, real 브링업 위의 실습.
    moves_arm = proc_mode == "real" or (
        name.startswith("practice")
        and sup._meta("bringup").get("mode") == "real")
    if moves_arm:
        blocked = _no_software_estop()
        if blocked:
            return JSONResponse({"ok": False, "message": blocked}, status_code=428)
    params = None
    if name.startswith("practice"):
        danger = _robot_danger()
        if danger:
            return JSONResponse(
                {"ok": False,
                 "message": f"로봇이 {danger} 상태입니다 — 펜던트에서 복구 후 시도하세요"},
                status_code=409)
        # 속도 프롬프트를 -p speed:= 로 건너뛰므로 여기서 범위를 지킨다.
        # 0 은 '실행할 때 물어봄' 이라 웹에서는 의미가 없다 — 1~100 만 받는다.
        try:
            speed = int(payload.get("speed", 20))
        except (TypeError, ValueError):
            return JSONResponse({"ok": False, "message": "speed 가 정수가 아닙니다"},
                                status_code=422)
        if not 1 <= speed <= 100:
            return JSONResponse(
                {"ok": False, "message": "speed 는 1~100 사이여야 합니다"},
                status_code=422)
        params = {"speed": speed}
    ok, msg = await asyncio.to_thread(
        sup.start, name, proc_mode, payload.get("operator"), params)
    return JSONResponse({"ok": ok, "message": msg}, status_code=200 if ok else 409)


@app.post("/api/proc/{name}/stop", dependencies=OPERATOR)
async def proc_stop(name: str, payload: dict | None = None):
    payload = payload or {}
    if name == "bringup" and not payload.get("force"):
        # 로봇이 움직이는 중에 브링업을 끊으면 컨트롤러가 하트비트 유실로
        # 서보 오프되며 그 자세 그대로 얼어붙는다 (08/21: 누르던 힘 그대로
        # 굳은 사고). 모션의 근원을 먼저 정지시키게 강제한다.
        reason = None
        if mode == "ros" and _busy():
            reason = "검사가 진행 중입니다. 먼저 검사를 정지하세요"
        demo = getattr(source, "demo", None)
        if reason is None and demo and demo["running"]:
            reason = "데모 모션이 동작 중입니다. 끝나길 기다리거나 긴급 정지 후에"
        if reason is None:
            for pname in sup.programs:
                if pname.startswith("practice") \
                        and await asyncio.to_thread(sup._alive, pname):
                    reason = "실습 프로그램이 실행 중입니다. 먼저 실습을 정지하세요"
                    break
        if reason:
            return JSONResponse(
                {"ok": False, "message": f"{reason} (강제로 끊으려면 force)"},
                status_code=409)
    ok, msg = await asyncio.to_thread(sup.stop, name)
    return JSONResponse({"ok": ok, "message": msg}, status_code=200 if ok else 409)


@app.get("/api/proc/logs")
async def proc_logs(offsets: str = ""):
    """여러 프로그램의 로그를 한 번에. `offsets=bringup:120,node:0` 꼴.

    카드마다 따로 부르면 5개 × 1.5초 = 시간당 12,000 요청이 된다.
    tailnet 너머로는 그게 체감된다.
    """
    want = {}
    for part in offsets.split(","):
        name, _, off = part.partition(":")
        name = name.strip()
        if name in sup.programs:
            try:
                want[name] = max(0, int(off or 0))
            except ValueError:
                want[name] = 0
    if not want:
        want = {n: 0 for n in sup.programs}

    def read_all():
        return {n: sup.read_log(n, off) for n, off in want.items()}

    return {"logs": await asyncio.to_thread(read_all)}


@app.get("/api/proc/{name}/log")
async def proc_log(name: str, offset: int = 0):
    out = await asyncio.to_thread(sup.read_log, name, offset)
    if out is None:
        raise HTTPException(404, f"{name}: 모르는 프로그램입니다")
    return out


@app.websocket("/ws/stream")
async def stream(ws: WebSocket):
    await ws.accept()
    q = source.subscribe()
    try:
        # 붙자마자 현재 상태를 한 번 밀어준다. 빈 화면으로 시작하지 않도록.
        await ws.send_json({"kind": "state", "data": source.latest_state})
        if source.latest_contact:
            await ws.send_json({"kind": "contact", "data": source.latest_contact})
        if source.latest_result:
            await ws.send_json({"kind": "result", "data": source.latest_result})
        while True:
            await ws.send_text(await q.get())
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        source.unsubscribe(q)


# ── 화면 파일 캐시 정책 ────────────────────────────────────────────
#
# **no-store 가 아니라 no-cache 다.** no-cache 는 "캐시하되 쓰기 전에 서버에
# 물어봐라" 라서, 안 바뀐 파일은 ETag 로 304 만 오고 본문은 다시 안 받는다.
# no-store 로 두면 매번 전송이라 실습망에서 화면이 눈에 띄게 느려진다.
#
# 안 붙이면 브라우저 휴리스틱에 맡겨진다. 배포 직후 **어떤 파일은 새것 어떤
# 파일은 옛것**인 상태가 실제로 났다 — 검사 화면엔 새 네비게이션이 있는데
# 설정 화면엔 없었다. index.html 은 다시 받았고 settings.html 은 아니었다.
# PR #37 의 pose.js 도 같은 함정이었다.
NO_CACHE = "no-cache"

#: 배포마다 내용이 바뀌는 화면 파일. 이미지·폰트는 해당 없다.
PAGE_SUFFIXES = (".html", ".js", ".css")


class PageStatics(StaticFiles):
    """`.html`/`.js`/`.css` 응답에만 `Cache-Control: no-cache` 를 붙인다.

    StaticFiles 는 ETag/Last-Modified 를 이미 붙이지만 Cache-Control 은 안
    붙인다. 그러면 브라우저가 스스로 만료 시각을 추정해 **묻지도 않고**
    옛 파일을 쓴다. 여기서 "쓰기 전에 물어봐라" 만 얹는다.
    """

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path.endswith(PAGE_SUFFIXES):
            resp.headers["Cache-Control"] = NO_CACHE
        return resp


#: 화면 파일을 실제로 읽어 내보내는 것. 아래 세 라우트와 `/` 마운트가
#: **같은 것**을 쓴다 — 갈라 두면 한쪽만 헤더가 붙는 일이 난다.
statics = PageStatics(directory=FRONTEND) if FRONTEND.exists() else None


async def page(request: Request, name: str):
    """화면 HTML.

    FileResponse 를 직접 만들지 않고 statics 를 거친다. FileResponse 는 ETag 를
    붙이기만 하고 `If-None-Match` 를 **읽지 않아서**, 안 바뀐 파일도 매번
    본문째 다시 나간다. statics 는 304 로 끊는다.
    """
    if statics is None:
        raise HTTPException(status_code=404, detail="frontend 없음")
    return await statics.get_response(name, request.scope)


@app.get("/")
async def index(request: Request):
    return await page(request, "index.html")


@app.get("/settings")
async def settings_page(request: Request):
    return await page(request, "settings.html")


@app.get("/control")
async def control_page(request: Request):
    """로봇 조작 — 브링업·검사 노드와 수동 조작(조그·텔레옵).

    검사 화면에서 갈라 나왔다. 한 화면에 같이 두면 세로가 모자라 곡선·판정·
    운전 패널·로봇 조작 넷 중 둘만 보였다. 검사를 지켜보는 일과 팔을 움직이는
    일은 동시에 하지 않으므로 화면을 나눈다.
    """
    return await page(request, "control.html")


@app.get("/history")
async def history_page(request: Request):
    """히스토리 — 지나간 동작을 개략도로 되짚는 화면.

    검사 화면의 목록은 최근 50건이 흘러갈 뿐이라, "그때 로봇이 어디서
    어디로 갔나" 를 되돌아볼 수가 없었다. 여기는 DB 를 직접 읽는다.
    """
    return await page(request, "history.html")


if statics is not None:
    app.mount("/", statics, name="static")
