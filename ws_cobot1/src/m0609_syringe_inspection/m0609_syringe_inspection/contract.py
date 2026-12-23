#!/usr/bin/env python3
"""검사 셀 인터페이스 계약 (Contract). **단일 진실 원천 (SSOT)**.

노드, UI, 데이터베이스, 로그, 테스트가 모두 본 계약에 정의된 상수와 포맷을 따릅니다.
"""

import csv
import json
from typing import Any, Dict, List, Optional, Tuple

# ── 토픽 · 서비스 이름 ────────────────────────────────────────────────
TOPIC_SAMPLE = "/inspection/sample"
TOPIC_STATE = "/inspection/state"
TOPIC_RESULT = "/inspection/result"
SRV_START = "/inspection/start"
SRV_STOP = "/inspection/stop"

# DSR 실시간 토픽 (dsr_controller2)
RT_FORCE = "rt_topic/external_tcp_force"      # [fx, fy, fz, tx, ty, tz]
RT_POSITION = "rt_topic/actual_tcp_position"  # [x, y, z, rx, ry, rz]


import os

RT_TOPIC_PREFIX = os.environ.get("RT_TOPIC_PREFIX", "/rt_topic")

def rt_topic(name: str, robot_id: str = "dsr01") -> str:
    """RT 토픽의 전체 네임스페이스 경로."""
    name = name.rsplit("/", 1)[-1]
    prefix = RT_TOPIC_PREFIX
    if "{robot_id}" in prefix:
        prefix = prefix.format(robot_id=robot_id)
    return f"{prefix}/{name}"


# ── 5대 품질 판정 코드 및 분류 체계 ────────────────────────────────────
CODE_OK = 0                 #: 양품 (정상 마찰력 및 정상 바닥 도달)
CODE_RECYCLE_COATING = 1    #: 재활용 (실리콘 코팅 부족/불균일 — Glide 저항 불량)
CODE_RECYCLE_PEAK = 2       #: 재활용 (초기 정지마찰 이상 — Break-loose Peak 불량)
CODE_DISCARD_FOREIGN = 3    #: 폐기 (내부 이물질 혼입 — 중간 조기 정지 Z_stop > Z_bottom)
CODE_DISCARD_DAMAGE = 4     #: 폐기 (배럴 크랙/파손/변형 또는 과하중 파손 위험)
#: 빈 슬롯 (실린지 없음). **불량이 아니라 부재다.**
#:
#: 예전에는 빈 슬롯이 Code 2(조립 불량)로 떨어졌다 — 아무것도 안 닿으니
#: break_loose 가 0 에 가깝고, 그게 하한(3.0N)에 걸렸기 때문이다. 그러면
#: 두 가지가 따라온다:
#:   1) 배출 대상이 되어 **허공을 집으러 내려간다** (하강 한계까지 내려간
#:      stop_z 를 기준으로 파지 깊이를 잡아 트레이 쪽으로 20mm 더 판다)
#:   2) 강제 조립 대상(force_assembly_codes=[2])이라 **빈 슬롯 바닥을 45N 으로
#:      누른다**
#: 부재를 부재로 판정하면 둘 다 애초에 일어나지 않는다.
CODE_EMPTY = 5

CODE_NAMES = {
    CODE_OK: "ok",
    CODE_RECYCLE_COATING: "recycle_coating",
    CODE_RECYCLE_PEAK: "recycle_peak",
    CODE_DISCARD_FOREIGN: "discard_foreign",
    CODE_DISCARD_DAMAGE: "discard_damage",
    CODE_EMPTY: "empty",
}

CODE_DESCRIPTIONS = {
    CODE_OK: "양품 (검사 트레이 유지)",
    CODE_RECYCLE_COATING: "재활용 NG (실리콘 코팅 부족/불균일 -> 재활용 박스)",
    CODE_RECYCLE_PEAK: "재활용 NG (Break-loose Peak 이상 -> 재활용 박스)",
    CODE_DISCARD_FOREIGN: "폐기 NG (내부 이물질/조기 정지 -> 폐기 박스)",
    CODE_DISCARD_DAMAGE: "폐기 NG (배럴 크랙/과하중 -> 폐기 박스)",
    CODE_EMPTY: "빈 슬롯 (실린지 없음 -> 배출 없이 보충 대상)",
}


def is_ok(code: int) -> bool:
    """양품 여부."""
    return code == CODE_OK


def is_recycle(code: int) -> bool:
    """재활용 대상 여부 (Code 1, 2)."""
    return code in (CODE_RECYCLE_COATING, CODE_RECYCLE_PEAK)


def is_discard(code: int) -> bool:
    """완전 폐기 대상 여부 (Code 3, 4)."""
    return code in (CODE_DISCARD_FOREIGN, CODE_DISCARD_DAMAGE)


def is_empty(code: int) -> bool:
    """빈 슬롯 여부 (Code 5)."""
    return code == CODE_EMPTY


def is_ng(code: int) -> bool:
    """불량 여부 (Code 1, 2, 3, 4).

    **빈 슬롯(Code 5)은 불량이 아니다.** 여기 포함시키면 배출 대상 목록
    (`get_defect_slots`)에 들어가서 허공을 집으러 내려간다.
    """
    return code not in (CODE_OK, CODE_EMPTY)


# ── 곡선 샘플 (100Hz 스트리밍) ─────────────────────────────────────────
# Float32MultiArray.data 의 인덱스 순서
SAMPLE_FIELDS = ("t_s", "disp_mm", "force_n")
S_T, S_DISP, S_FORCE = 0, 1, 2


def pack_sample(t_s: float, disp_mm: float, force_n: float) -> List[float]:
    """Float32MultiArray.data 형태로 변환."""
    return [float(t_s), float(disp_mm), float(force_n)]


def unpack_sample(data: List[float]) -> Dict[str, float]:
    """Float32MultiArray.data -> dict."""
    return {
        "t_s": float(data[S_T]),
        "disp_mm": float(data[S_DISP]),
        "force_n": float(data[S_FORCE]),
    }


# ── FSM 상태 ──────────────────────────────────────────────────────────
STATE_IDLE = "idle"
STATE_STANDBY = "standby"
STATE_RUNNING = "running"
STATE_INSPECTING = "inspecting"
STATE_DISCHARGING = "discharging"
STATE_DISPOSING_NG = "disposing_ng"
STATE_REPLENISHING = "replenishing"
STATE_REPLENISHING_OK = "replenishing_ok"
STATE_COMPLETED = "completed"
STATE_ERROR = "error"

# ── 배출 목적지 ──────────────────────────────────────────────────────────
DEST_INSPECT_TRAY = "inspect_tray"
DEST_RECYCLE_BOX = "recycle_box"
DEST_DISCARD_BOX = "discard_box"
#: 보낼 것이 없다 (빈 슬롯). 배출 모션을 타지 않는다.
DEST_NONE = "none"

STATES = (
    STATE_IDLE,
    STATE_STANDBY,
    STATE_RUNNING,
    STATE_INSPECTING,
    STATE_DISCHARGING,
    STATE_DISPOSING_NG,
    STATE_REPLENISHING,
    STATE_REPLENISHING_OK,
    STATE_COMPLETED,
    STATE_ERROR,
)


def pack_state(
    state: str,
    phase: int = 0,
    slot_idx: Optional[int] = None,
    total_slots: int = 16,
    message: str = "",
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    """상태 보고용 JSON 문자열 생성."""
    assert state in STATES, f"알 수 없는 상태: {state}"
    payload = {
        "state": state,
        "phase": phase,
        "slot_idx": slot_idx,
        "total_slots": total_slots,
        "message": message,
    }
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


# ── 판정 결과 ─────────────────────────────────────────────────────────
RESULT_FIELDS = (
    "slot_idx",        # 슬롯 인덱스 (0-based)
    "code",            # 5대 판정 코드 (0~4)
    "verdict",         # 판정 라벨 ("ok", "recycle_coating", ...)
    "stop_z",          # 최종 도달 Z좌표 (mm)
    "break_loose_n",   # 정지마찰 극복 피크 (N)
    "glide_mean_n",    # 등속 활강 평균 마찰력 (N)
    "ripple_pp_n",     # 리플 Peak-to-Peak (N)
    "destination",     # 후속 이송 목적지 ("inspect_tray", "recycle_box", "discard_box")
    "message",         # 판정 상세 메시지
)


def pack_result(
    slot_idx: int,
    code: int,
    verdict: str,
    stop_z: Optional[float],
    break_loose_n: float = 0.0,
    glide_mean_n: float = 0.0,
    ripple_pp_n: float = 0.0,
    destination: str = "inspect_tray",
    message: str = "",
    **extra: Any,
) -> str:
    """판정 결과 JSON 문자열 생성.

    `stop_z=None`(측정 실패)은 숫자로 때우지 않고 `null` 로 내보낸다. 화면은
    `app.js` 에서 `r.stop_z != null` 로 걸러 읽는다.
    """
    payload = {
        "slot_idx": int(slot_idx),
        "code": int(code),
        "verdict": verdict,
        "stop_z": None if stop_z is None else round(float(stop_z), 3),
        "break_loose_n": round(float(break_loose_n), 3),
        "glide_mean_n": round(float(glide_mean_n), 3),
        "ripple_pp_n": round(float(ripple_pp_n), 3),
        "destination": destination,
        "message": message,
    }
    if extra:
        payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def unpack_result(json_str: str) -> Dict[str, Any]:
    """JSON 문자열 -> 결과 dict."""
    return json.loads(json_str)


def format_state_msg(state: str, phase: int = 0, slot_idx: Optional[int] = None, message: str = "") -> str:
    """상태 메시지 포맷팅 래퍼."""
    return pack_state(state=state, phase=phase, slot_idx=slot_idx, message=message)


def format_result_msg(
    slot_idx: int,
    code: int,
    desc: str,
    destination: str,
    metrics: Optional[Dict[str, Any]] = None,
    z_depth: float = 0.0,
) -> str:
    """판정 결과 메시지 포맷팅 래퍼.

    `metrics` 는 `metrics.extract_metrics()` 가 낸 딕셔너리 — 판정이 실제로
    본 지표를 그대로 싣는다.

    예전에는 전체 최대힘(`f_max`)과 평균힘(`f_avg`)을 받아 각각
    `break_loose_n` / `glide_mean_n` 이라는 **다른 이름**으로 실었고,
    `ripple_pp_n` 은 아예 넘기지 않아 항상 0.0 이었다. 화면·이력이 판정
    근거가 아닌 값을 보고 있었다.
    """
    met = metrics or {}
    return pack_result(
        slot_idx=slot_idx,
        code=code,
        verdict=desc,
        stop_z=z_depth,
        break_loose_n=float(met.get("break_loose_n", 0.0)),
        glide_mean_n=float(met.get("glide_mean_n", 0.0)),
        ripple_pp_n=float(met.get("ripple_pp_n", 0.0)),
        max_force_n=float(met.get("max_force_n", 0.0)),
        final_disp_mm=float(met.get("final_disp_mm", 0.0)),
        destination=destination,
        message=desc,
    )


# ── CSV 저장/로드 유틸리티 ───────────────────────────────────────────
CSV_HEADER = list(SAMPLE_FIELDS)
CSV_META_PREFIX = "#"


def write_csv(path: str, samples: List[List[float]], meta: Optional[Dict[str, Any]] = None) -> None:
    """샘플 데이터를 CSV 파일로 저장."""
    with open(path, "w", newline="", encoding="utf-8") as fp:
        for k, v in (meta or {}).items():
            fp.write(f"{CSV_META_PREFIX} {k}={v}\n")
        w = csv.writer(fp)
        w.writerow(CSV_HEADER)
        for s in samples:
            w.writerow([f"{s[S_T]:.4f}", f"{s[S_DISP]:.4f}", f"{s[S_FORCE]:.4f}"])


def read_csv(path: str) -> Tuple[List[List[float]], Dict[str, str]]:
    """CSV 파일 -> (samples, meta)."""
    meta: Dict[str, str] = {}
    rows: List[List[float]] = []
    with open(path, newline="", encoding="utf-8") as fp:
        lines = []
        for line in fp:
            if line.startswith(CSV_META_PREFIX):
                body = line[len(CSV_META_PREFIX):].strip()
                if "=" in body:
                    k, v = body.split("=", 1)
                    meta[k.strip()] = v.strip()
            else:
                lines.append(line)
        for row in csv.DictReader(lines):
            rows.append(
                pack_sample(float(row["t_s"]), float(row["disp_mm"]), float(row["force_n"]))
            )
    return rows, meta
