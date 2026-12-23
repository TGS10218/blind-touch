#!/usr/bin/env python3
"""웹이 검사 노드와 **같은 기준으로** 판정하게 만드는 한 곳.

2026-08-25 결정 — 판정은 `m0609_syringe_inspection` 하나로 간다.

그 전까지 판정 로직이 두 벌이었다. `syringe_inspection` 은 정상 샘플
기준선에서 평균 ± kσ 로 관리한계를 세웠고(제안서 §6/§7),
`m0609_syringe_inspection` 은 고정 스펙 리밋으로 5대 코드를 낸다. 웹은
앞의 것을, 실제로 돌 노드는 뒤의 것을 보고 있었다 — **화면과 노드의 OK/NG 가
갈리는 상태**였다. 이제 웹도 뒤의 것을 본다.

여기서 두 계층을 구분한다.

판정 계층 — `m0609_syringe_inspection` 에서 가져온다
    사본을 만들지 않는다. 어느 코드가 폐기인지, 한계값이 얼마인지는 저쪽
    파일이 정할 일이다. 다만 저 패키지는 활발히 수정 중이라, import 가
    깨져도 웹까지 같이 죽지는 않게 한다 (ROS 가 없으면 합성 곡선으로
    떨어지는 것과 같은 원칙). 못 읽은 이유는 `/api/status` 로 노출한다.

전송 계층 — 여기서 갖는다
    접촉 감지(`/inspection/contact`)와 원시 외력(`/m0609/tool_force`)은
    **판정이 아니라 화면용**이다. 하강 게이지와 텔레옵 접촉 가드가 쓴다.
    신 노드는 접촉을 따로 내지 않아서 저쪽 contract 에 없고, 그렇다고
    웹에서 지울 수는 없다 (force_publisher_logger 가 여전히 낸다).
"""

import json
import os
import pathlib
import sys

_SRC = pathlib.Path(__file__).resolve().parents[2] / "ws_cobot1" / "src"

#: 판정 패키지를 읽지 못한 이유. 못 읽어도 웹은 뜬다.
load_error = None


def _load(name):
    """ws_cobot1/src/<pkg> 를 경로에 얹고 모듈을 가져온다."""
    global load_error
    pkg = _SRC / "m0609_syringe_inspection"
    if not pkg.exists():
        load_error = f"{pkg} 없음"
        return None
    if str(pkg) not in sys.path:
        sys.path.insert(0, str(pkg))
    try:
        mod = __import__(f"m0609_syringe_inspection.{name}",
                         fromlist=["m0609_syringe_inspection"])
        return mod
    except Exception as exc:
        load_error = f"{name}: {type(exc).__name__}: {exc}"
        return None


_contract = _load("contract")
_metrics = _load("metrics")
_curves = _load("curves")
# judgment_node 가 아니라 judgment 를 읽는다. 전자는 맨 위에서 rclpy 를
# import 해서, ROS 를 소싱하지 않은 환경(합성 모드·CI)에서는 통째로 실패한다.
_judgment = _load("judgment")


def _c(name, fallback):
    """판정 패키지의 값. 못 읽었으면 fallback.

    fallback 은 **웹이 뜨게 하려는 것**이지 사본이 아니다. 저쪽이 살아 있는
    한 항상 저쪽 값을 쓴다 — 토픽 이름이 바뀌면 웹도 따라가야 한다.
    """
    return getattr(_contract, name, fallback) if _contract else fallback


# ── 전송 계층 ──────────────────────────────────────────────────────────

TOPIC_SAMPLE = _c("TOPIC_SAMPLE", "/inspection/sample")
TOPIC_STATE = _c("TOPIC_STATE", "/inspection/state")
TOPIC_RESULT = _c("TOPIC_RESULT", "/inspection/result")
SRV_START = _c("SRV_START", "/inspection/start")
SRV_STOP = _c("SRV_STOP", "/inspection/stop")
CSV_HEADER = list(_c("CSV_HEADER", ["t_s", "disp_mm", "force_n"]))

#: 곡선 샘플 배열의 자리. 인덱스를 직접 쓰지 않는다.
S_T = _c("S_T", 0)
S_DISP = _c("S_DISP", 1)
S_FORCE = _c("S_FORCE", 2)

#: 접촉 감지 — **판정 패키지에 없다.** 신 노드는 이걸 내지 않고,
#: force_publisher_logger 만 낸다. 화면의 하강 게이지가 이 값으로 눈금을
#: 그리므로 여기서 갖는다. 노드가 멈추는 실제 기준과 다르면 게이지가
#: 거짓말을 한다 — 노드 쪽을 바꾸면 여기도 같이 바꿔야 한다.
TOPIC_CONTACT = "/inspection/contact"
CONTACT_N = 1.5

#: 원시 외력 스트림 (force_publisher_logger).
TOPIC_FORCE = "/m0609/tool_force"

#: 접촉 메시지의 필수 칸. 하나라도 빠지면 화면의 하강 게이지가 조용히
#: 빈 값을 그린다 — 그래서 만들 때 바로 터뜨린다.
CONTACT_FIELDS = (
    "index",             # 트레이 인덱스
    "z_mm",              # 정지 지점의 TCP Z (베이스 기준, mm)
    "delta_fz_n",        # 정지시킨 |ΔFz| (하강 직전 영점 대비)
    "threshold_n",       # 그때 적용된 임계치
    "stopped_by_force",  # True=접촉 감지로 정지, False=목표 깊이까지 도달
)


def pack_contact(**kw):
    """접촉 메시지. 칸이 빠지면 여기서 터진다."""
    missing = set(CONTACT_FIELDS) - set(kw)
    assert not missing, f"접촉 필드 누락: {missing}"
    return json.dumps(kw, ensure_ascii=False)


#: RT 토픽의 메시지 타입. **타입이 틀리면 구독이 조용히 아무것도 못 받는다.**
#: 예전에 Float32 로 구독해놓고 "rt_topic 이 꺼져 있나 보다" 로 오진한 적이
#: 있다 (session_check 가 그래프에서 실제 타입을 찾아 알려준다).
#: dsr_controller2.cpp 는 Float64MultiArray 로 발행한다.
RT_MSG_TYPE = "std_msgs/msg/Float64MultiArray"

#: 로봇 네임스페이스. 신 contract 는 rt_topic 의 기본 인자로만 갖고 있어서
#: .env 의 ROBOT_ID 를 못 본다. 웹은 .env 를 따른다.
ROBOT_ID = os.environ.get("ROBOT_ID", "dsr01")

RT_FORCE = _c("RT_FORCE", "rt_topic/external_tcp_force")
RT_POSITION = _c("RT_POSITION", "rt_topic/actual_tcp_position")


def rt_topic(key, robot_id=None):
    """RT 토픽의 절대 이름. 두 패키지의 구현이 같은 문자열을 낸다
    (둘 다 마지막 조각만 남기고 RT_TOPIC_PREFIX 를 붙인다)."""
    if _contract and hasattr(_contract, "rt_topic"):
        return _contract.rt_topic(key, robot_id or ROBOT_ID)
    prefix = os.environ.get("RT_TOPIC_PREFIX", "/rt_topic").rstrip("/")
    return f"{prefix}/{key.rsplit('/', 1)[-1]}"


def unpack_sample(data):
    """Float32MultiArray.data → {t_s, disp_mm, force_n}."""
    if _contract and hasattr(_contract, "unpack_sample"):
        return _contract.unpack_sample(data)
    return {"t_s": data[S_T], "disp_mm": data[S_DISP], "force_n": data[S_FORCE]}


# ── 상태 ───────────────────────────────────────────────────────────────
#
# **모르는 상태는 busy 로 본다.** 틀릴 거면 안전한 쪽으로 틀려야 한다.
# 검사 중인데 idle 로 보면 잠금이 풀리고, idle 인데 busy 로 보면 버튼이
# 잠깐 안 먹을 뿐이다. 그래서 목록은 busy 가 아니라 **idle 쪽을 열거한다.**
#
# 구 syringe_inspection 어휘도 남겨둔다. 판정에는 더 이상 쓰지 않지만
# session_check·replay_node 가 그 패키지에 있어서 손으로 띄울 수 있다
# (scripts/session_check.sh, scripts/run_replay.sh).

IDLE_STATES = frozenset({
    "idle",
    "error",
    "standby",      # 대기 (지금 노드는 내보내지 않지만 어휘에 있다)
    "completed",    # 시퀀스 정상 종료 — 더 움직이지 않는다
})

#: 구 노드 어휘. 손으로 띄웠을 때도 잠금이 걸리게 남겨둔다.
LEGACY_STATES = ("idle", "picking", "inserting", "searching",
                 "pressing", "judging", "sorting", "error")


def is_busy(state):
    """지금 로봇이 움직이고 있(을 수 있)는가.

    수동 조작 거부·브링업 정지 잠금(SAF-08)·텔레옵 자동 정지가 전부
    이걸 본다. 처음 보는 값이면 busy 로 답한다.
    """
    if not state:
        return False            # 아직 아무 상태도 못 받았다 — 노드가 없다
    return state not in IDLE_STATES


def all_states():
    """상태 어휘. /api/config 로 화면에 내려준다."""
    out = list(LEGACY_STATES)
    for s in (getattr(_contract, "STATES", ()) or ()):
        if s not in out:
            out.append(s)
    return tuple(out)


def busy_states():
    return tuple(s for s in all_states() if is_busy(s))


#: 이 상태가 오면 진행 중이던 곡선 버퍼를 비운다 (새 가압이 시작됐다).
#:   신 inspecting = 슬롯 하나의 가압 검사 시작 (슬롯마다 한 번)
#:   구 pressing   = 등속 가압 구간 진입
CURVE_START_STATES = frozenset({"inspecting", "pressing"})

#: 이 상태가 오면 이전 접촉 지점을 지운다 (새 하강이 시작됐다).
#: 신 노드에는 하강 전용 상태가 없어서 inspecting 이 그 자리도 겸한다.
DESCENT_START_STATES = frozenset({"inspecting", "searching"})


# ── 판정 ───────────────────────────────────────────────────────────────

#: 화면이 색으로 쓰는 등급. style.css 의 .v.ok / .v.margin / .v.ng.
SEVERITIES = ("ok", "margin", "ng")

#: 판정 패키지를 못 읽었을 때만 쓰는 표.
_FALLBACK_CODE_SEVERITY = {0: "ok", 1: "margin", 2: "margin", 3: "ng", 4: "ng"}


def spec_limits():
    """고정 스펙 리밋을 화면이 아는 밴드 모양으로.

    화면은 곡선 위에 glide 평균 밴드를 그린다. 예전에는 기준선 ± kσ 가
    그 값이었고, 지금은 judgment_node.DEFAULT_LIMITS 가 그 자리다.
    **판정에 실제로 쓰이는 값과 화면 밴드가 같아야** 한다 — 다르면 조작자가
    밴드 안인데 NG 가 뜨는 걸 보게 된다.
    """
    lim = getattr(_judgment, "DEFAULT_LIMITS", None)
    if not lim:
        return None
    return {
        "source": "spec",          # 기준선 통계가 아니라 고정 스펙임을 밝힌다
        "break_loose_n": {"lo": lim["break_loose_min"], "hi": lim["break_loose_max"]},
        "glide_mean_n": {"lo": lim["glide_mean_min"], "hi": lim["glide_mean_max"]},
        "ripple_pp_n": {"lo": 0.0, "hi": lim["ripple_pp_max"]},
        "force_damage_limit": lim["force_damage_limit"],
        "z_bottom_threshold": lim["z_bottom_threshold"],
    }


def _classify_code(code):
    """code -> (bucket, severity). 모르면 ('discard', 'ng')."""
    if code is None:
        return "discard", "ng"
    try:
        c = int(code)
    except (TypeError, ValueError):
        return "discard", "ng"
    if _contract is not None:
        try:
            if _contract.is_ok(c):
                return "ok", "ok"
            if _contract.is_recycle(c):
                return "recycle", "margin"
            if _contract.is_discard(c):
                return "discard", "ng"
        except Exception:
            pass
    sev = _FALLBACK_CODE_SEVERITY.get(c, "ng")
    bkt = {0: "ok", 1: "recycle", 2: "recycle"}.get(c, "discard")
    return bkt, sev


def severity(verdict=None, code=None):
    """판정을 화면 등급(ok/margin/ng)으로. 모르면 'ng' — 안전한 쪽."""
    if verdict in SEVERITIES:            # 구 노드는 이미 ok/margin/ng 로 준다
        return verdict
    _, sev = _classify_code(code)
    return sev


def bucket(code):
    """5대 판정 코드를 후속 처리 3분류로 줄인다.

    API·로봇 이송이 같은 분류를 쓰도록 contract 의 판별 함수를 재사용한다.
    모르는 코드는 안전한 쪽인 discard 로 보낸다.
    """
    bkt, _ = _classify_code(code)
    return bkt


def verdicts():
    """이 셀이 낼 수 있는 판정 라벨 전부. /api/config 로 화면에 내려준다.

    구 3단계(ok/margin/ng)와 신 5대 코드 이름을 합쳐서 준다. 화면은 이걸로
    "아는 판정인지" 를 가른다.
    """
    names = list((getattr(_contract, "CODE_NAMES", None) or {}).values())
    return tuple(names) + tuple(v for v in SEVERITIES if v not in names)


def verdict_severity():
    """판정 라벨 → 화면 등급. /api/config 로 화면에 내려준다.

    이력 목록은 DB 에 저장된 verdict 문자열만 가지고 색을 칠해야 해서
    이 표가 필요하다. 화면에 사본을 두지 않으려고 서버가 내려준다.
    """
    out = {v: v for v in SEVERITIES}
    for code, name in (getattr(_contract, "CODE_NAMES", None) or {}).items():
        out[name] = severity(code=code)
    return out


def evaluate(samples, stop_z):
    """가압 곡선 하나를 판정한다. 노드가 쓰는 그 함수를 그대로 부른다.

    돌려주는 것은 `normalize_result()` 를 거친 결과 dict 다. 못 읽었으면
    None — 부른 쪽이 상태를 error 로 돌린다.
    """
    fn = getattr(_judgment, "evaluate_inspection", None)
    if fn is None:
        return None
    code, verdict, met, message = fn(
        samples=samples, stop_z=stop_z,
        limits=getattr(_judgment, "DEFAULT_LIMITS", None))
    return normalize_result({
        "code": code, "verdict": verdict, "message": message,
        "stop_z": stop_z, **{k: met[k] for k in met},
    })


def synth_curve(code):
    """합성 곡선. ROS 없이 화면을 리허설할 때 쓴다.

    노드가 쓰는 생성기를 그대로 부른다 — 화면 눈금이 실물과 다르면
    리허설이 의미가 없다. (samples, stop_z) 또는 못 읽었으면 None.
    """
    fn = getattr(_curves, "generate_synthetic_curve", None)
    return fn(code) if fn else None


def normalize_result(payload):
    """어느 노드의 결과든 store/화면이 아는 형태로 맞춘다.

    payload 를 제자리에서 고치지 않고 새 dict 를 돌려준다 — 원본은
    WebSocket 으로 그대로 나가야 저쪽 필드(destination 등)를 화면이 쓸 수 있다.
    """
    out = dict(payload or {})
    if "code" in out and out.get("index") is None:
        out["index"] = out.get("slot_idx")
    out["severity"] = severity(out.get("verdict"), out.get("code"))
    if not out.get("reasons"):
        msg = out.get("message") or out.get("desc")
        out["reasons"] = [msg] if msg else []
    return out
