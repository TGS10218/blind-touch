#!/usr/bin/env python3
"""m0609_syringe_inspection 판정 엔진과 이 테스트 패키지를 잇는 다리 — **rclpy 없이 import 된다.**

왜 별도 모듈인가
----------------
판정에 넣는 입력(`stop_z` 좌표계, `disp` 원점, tare 기준)이 노드와 조금이라도
다르면 **같은 실린지에 다른 OK/NG 가 나옵니다.** 그 변환을 여기 한 곳에만 두고
`force_publisher_logger`(온라인)와 `force_plotter`(오프라인)가 같이 씁니다.
전에는 yaml 로더와 관리한계 사본이 두 파일에 각각 있었습니다.

`judgment.py` 와 같은 이유로 rclpy 를 import 하지 않습니다 — 그래야 ROS 없이
테스트할 수 있습니다.
"""

import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

# ── m0609_syringe_inspection 판정 엔진 ──
# 관리한계 기본값 사본을 여기 두지 않습니다. 사본을 두면 판정 기준이 두 벌이
# 되어, 한쪽만 튜닝됐을 때 노드와 이 도구가 다른 판정을 냅니다 (CLAUDE.md §2).
# 검사 패키지가 없으면 판정을 아예 하지 않고, 외력 로거로만 동작합니다.
try:
    from m0609_syringe_inspection import contract, poses
    from m0609_syringe_inspection.judgment import (
        DEFAULT_LIMITS,
        DEFAULT_WINDOWS,
        evaluate_inspection,
    )
    HAVE_JUDGMENT = True
except ImportError as _exc:  # pragma: no cover - 검사 패키지가 없는 환경
    contract = None
    poses = None
    DEFAULT_LIMITS = {}
    DEFAULT_WINDOWS = {}
    evaluate_inspection = None
    HAVE_JUDGMENT = False
    IMPORT_ERROR = str(_exc)
else:
    IMPORT_ERROR = ""


def load_inspection_yaml_params() -> Dict[str, Any]:
    """`inspection_params.yaml` 에서 관리한계·모션 파라미터를 읽는다.

    주의: ament share 를 먼저 봅니다. **yaml 을 고치고 `colcon build` 를 안 하면
    설치본의 옛 값을 읽습니다.** 노드는 launch 가 매번 yaml 을 읽으므로 이쪽만
    옛값이 되는 비대칭이 생깁니다 — "튜닝했는데 판정이 안 바뀐다" 의 정체입니다.
    `describe_param_source()` 가 실제로 읽은 경로를 알려주니 로그에서 확인하세요.
    """
    for path in _param_candidates():
        if not os.path.isfile(path):
            continue
        try:
            import yaml
            with open(path, "r", encoding="utf-8") as fp:
                cfg = yaml.safe_load(fp)
            params = (cfg or {}).get("/**", {}).get("ros__parameters", {})
            if params:
                global _PARAM_PATH
                _PARAM_PATH = path
                return params
        except Exception:
            continue
    return {}


def _config_candidates(filename: str) -> List[str]:
    """검사 패키지의 config/<filename> 을 설치본 -> 소스 트리 순으로 찾는다."""
    candidates = []
    try:
        from ament_index_python.packages import get_package_share_directory
        pkg_dir = get_package_share_directory("m0609_syringe_inspection")
        candidates.append(os.path.join(pkg_dir, "config", filename))
    except Exception:
        pass

    # 소스 트리에서 직접 돌릴 때 (…/src/m0609_force_log_test/m0609_force_log_test/ -> …/src/)
    this_dir = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.abspath(os.path.join(
        this_dir, "..", "..", "m0609_syringe_inspection", "config", filename
    )))
    return candidates


def _param_candidates() -> List[str]:
    return _config_candidates("inspection_params.yaml")


_PARAM_PATH = ""
YAML_PARAMS = load_inspection_yaml_params()


def describe_param_source() -> str:
    """어느 yaml 을 실제로 읽었는지 (또는 못 읽었는지) 한 줄로."""
    if not YAML_PARAMS:
        return "inspection_params.yaml 을 찾지 못해 judgment.py 기본값을 씁니다"
    return f"파라미터 출처: {_PARAM_PATH}"


def _resolve_limits() -> Dict[str, float]:
    """판정 관리한계 — SSOT 는 inspection_params.yaml, 없는 키만 judgment 기본값."""
    limits = dict(DEFAULT_LIMITS)
    for key in DEFAULT_LIMITS:
        if key in YAML_PARAMS:
            limits[key] = float(YAML_PARAMS[key])
    return limits


INSPECTION_LIMITS: Dict[str, float] = _resolve_limits()


def _resolve_windows() -> Dict[str, float]:
    """지표 창 — 관리한계와 같은 규칙. **노드와 같은 창을 봐야 판정이 같다.**

    갈리는 곳은 판정 함수가 아니라 늘 입력이었다. 창이 다르면 같은 곡선에서
    다른 지표가 나오고, 도구로 맞춘 관리한계가 노드에서 재현되지 않는다.
    """
    if not HAVE_JUDGMENT:
        return {}
    windows = dict(DEFAULT_WINDOWS)
    for key in DEFAULT_WINDOWS:
        if key in YAML_PARAMS:
            windows[key] = YAML_PARAMS[key]
    return windows


INSPECTION_WINDOWS: Dict[str, float] = _resolve_windows()

#: 하강 변위를 실측 Z 로 잴 주기 [Hz]. 0 이면 `t × press_speed` (추정 축).
#: **노드의 disp_read_hz 와 같이 켜고 같이 끈다** — 축이 갈리면 도구로 맞춘
#: 관리한계가 노드에서 재현되지 않는다.
DISP_READ_HZ = float(YAML_PARAMS.get("disp_read_hz", 0.0))


def make_disp_tracker(read_z=None, press_speed_mms: Optional[float] = None,
                      read_hz: Optional[float] = None):
    """노드와 **같은** 변위 축 계산기. 검사 패키지가 없으면 None.

    `disp` 는 판정이 지표를 자르는 x 축이다. 도구와 노드가 축을 다르게 만들면
    같은 곡선에서 다른 지표가 나온다 — 도구로 맞춘 관리한계가 노드에서
    재현되지 않는다. 그래서 계산을 복제하지 않고 검사 패키지 것을 그대로 쓴다.
    """
    if not HAVE_JUDGMENT:
        return None
    from m0609_syringe_inspection import descent as _descent
    return _descent.DispTracker.from_hz(
        press_speed_mms=PRESS_SPEED if press_speed_mms is None else float(press_speed_mms),
        read_hz=DISP_READ_HZ if read_hz is None else float(read_hz),
        read_z=read_z,
    )

# 모션 파라미터 — 노드(inspection_node)와 같은 값을 봐야 곡선이 비교 가능하다.
PRESS_SPEED = float(YAML_PARAMS.get("press_speed", 20.0))
FORCE_LIMIT_Z_N = float(YAML_PARAMS.get("force_limit_z", 30.0))
FORCE_STALE_S = float(YAML_PARAMS.get("force_stale_s", 0.5))
#: 슬롯 상공 접근 / 인출 속도. 노드가 같은 구간에 쓰는 값이다.
APPROACH_SPEED = abs(float(YAML_PARAMS.get("approach_speed", 150.0)))
LIFT_SPEED = abs(float(YAML_PARAMS.get("lift_speed", 80.0)))


# ── 검사 트레이 슬롯 자세 (poses.yaml SSOT) ──────────────────────────
# 하강 시작점을 검사 노드와 **같은 좌표**로 맞추기 위한 것입니다. 전에는 이
# 도구가 standby 자세에서 내려가서, metrics 의 지표 창(break-loose 0.2~4.0mm,
# glide 4.0~18.0mm)이 스트로크의 다른 구간을 봤습니다. 그러면 여기서 맞춘
# 관리한계가 실제 검사에서 그대로 재현되지 않습니다.
POSES_YAML: Dict[str, Any] = {}
_POSES_PATH = ""


def load_poses_yaml() -> Dict[str, Any]:
    """검사 패키지의 `poses.yaml` (티칭 좌표 SSOT)을 읽는다."""
    global _POSES_PATH
    for path in _config_candidates("poses.yaml"):
        if not os.path.isfile(path):
            continue
        try:
            import yaml
            with open(path, "r", encoding="utf-8") as fp:
                cfg = yaml.safe_load(fp)
            if cfg:
                _POSES_PATH = path
                return cfg
        except Exception:
            continue
    return {}


POSES_YAML = load_poses_yaml()


def describe_poses_source() -> str:
    if not POSES_YAML:
        return "poses.yaml 을 찾지 못했습니다"
    return f"티칭 좌표 출처: {_POSES_PATH}"


def inspect_slot_pose(slot_idx: int = 0) -> Optional[List[float]]:
    """검사 트레이 슬롯의 **상공 접근 자세** (기본: 1행 1열).

    좌표를 여기서 다시 계산하지 않고 `poses.calc_slot_pose` 를 그대로 부릅니다.
    노드가 `_execute_single_press_inspection` 에 넘기는 `approach_pose` 와 같은
    함수·같은 yaml 이므로, 트레이를 재티칭하면 양쪽이 같이 따라갑니다.

    slot_idx 는 행 우선입니다 — 0 이 1행 1열, 1 이 1행 2열(cols=2 기준).
    읽을 수 없으면 None (추측해서 로봇을 보내지 않습니다).
    """
    if poses is None:
        return None
    cfg = POSES_YAML.get("inspect_tray")
    if not cfg:
        return None
    origin = cfg.get("origin_pose")
    if not origin or len(origin) < 6:
        return None

    rows = int(cfg.get("rows", poses.DEFAULT_INSPECT_ROWS))
    cols = int(cfg.get("cols", poses.DEFAULT_INSPECT_COLS))
    if not (0 <= slot_idx < rows * cols):
        return None

    return poses.calc_slot_pose(
        origin,
        slot_idx=slot_idx,
        cols=cols,
        dx=float(cfg.get("dx", poses.DEFAULT_INSPECT_DX)),
        dy=float(cfg.get("dy", poses.DEFAULT_INSPECT_DY)),
    )


def describe_slot(slot_idx: int = 0) -> str:
    """사람이 읽는 슬롯 이름 — '1행 1열'."""
    cols = int(POSES_YAML.get("inspect_tray", {}).get(
        "cols", poses.DEFAULT_INSPECT_COLS if poses else 2))
    return f"{slot_idx // cols + 1}행 {slot_idx % cols + 1}열"


def relative_stop_z(stop_z_abs: float, start_z_abs: float) -> float:
    """절대 base Z 두 개를 **상대 변위**로 바꾼다.

    **이게 판정의 1번 입력입니다.** `judgment.evaluate_inspection` 의
    `z_bottom_threshold`(-105mm) 는 하강 시작 높이 대비 상대 변위 기준입니다
    (`inspection_node._execute_single_press_inspection`: `stop_z = stop_z_abs -
    approach_pose[2]`). 절대 Z 를 그대로 넣으면 200mm 대 값이 들어가 `stop_z >
    -105` 가 항상 참이 되어, **어떤 실린지든 Code 3(조기 정지)** 이 됩니다.
    """
    return float(stop_z_abs) - float(start_z_abs)


def pack(t_s: float, disp_mm: float, force_n: float) -> List[float]:
    """샘플 한 줄. 컬럼 순서를 contract 에 맡긴다 (S_T, S_DISP, S_FORCE)."""
    if contract is not None:
        return contract.pack_sample(t_s, disp_mm, force_n)
    return [float(t_s), float(disp_mm), float(force_n)]


def judge(
    samples: Sequence[Sequence[float]],
    stop_z: float,
    limits: Optional[Dict[str, float]] = None,
    windows: Optional[Dict[str, float]] = None,
) -> Optional[Tuple[int, str, Dict[str, float], str]]:
    """노드와 같은 판정 함수를 같은 관리한계·같은 지표 창으로 부른다.

    판정 불가면 None.
    """
    if not HAVE_JUDGMENT or not samples:
        return None
    return evaluate_inspection(
        samples=list(samples),
        stop_z=float(stop_z),
        limits=dict(limits) if limits else INSPECTION_LIMITS,
        mock_random=False,   # 실측 곡선을 보는 도구다. 랜덤 모드는 의미가 없다
        windows=dict(windows) if windows else (INSPECTION_WINDOWS or None),
    )


# ── 지표 창 진단 ─────────────────────────────────────────────────────
# metrics 의 지표 창은 **접촉 시점이 disp 0** 이라고 전제합니다 (기준 곡선
# sample_data/*.csv 가 전부 disp 0~19.5mm, 즉 플런저 행정입니다).
#
# 그런데 실측 disp 는 `cur_t * press_speed` — **TCP 하강 거리**라 0~113mm 입니다
# (inspection_node.py:968). 툴이 플런저에 닿기까지 자유 하강한 구간이 앞에
# 통째로 붙습니다. 그러면 break-loose(0.2~4.0mm) · glide(4.0~18.0mm) 창이
# 접촉 전 허공을 보게 되고, 지표가 0 에 가까워져 **정상 실린지도 Code 2** 가
# 됩니다. 에러 없이 판정만 틀리므로 여기서 눈에 보이게 만듭니다.
#: 이만큼 힘이 오르면 접촉으로 본다 (N).
#:
#: 자유 하강 구간에도 팔의 동역학 때문에 힘이 실린다. 2026-08-26 실기에서
#: **빈 슬롯**으로 한 번 내려본 결과 배경 노이즈가 최대 2.05N 이었다
#: (data/curve_*run01.csv). 0.5N 으로 두면 그 노이즈를 접촉으로 오인해서,
#: 아무것도 없는데 "접촉 변위 21.1mm" 라고 보고했다. 배경 위로 충분히 띄운다.
#: 실측 접촉은 0.24N -> 5.71N 로 튀므로 3N 이면 놓치지 않는다.
CONTACT_RISE_N = 3.0
CONTACT_HOLD_SAMPLES = 5  #: 노이즈 스파이크를 거르기 위해 연속으로 유지돼야 하는 샘플 수


def metric_windows() -> Dict[str, Tuple[float, float]]:
    """metrics 가 실제로 쓰는 지표 창. **사본을 만들지 않고 기본값을 읽는다.**"""
    if not HAVE_JUDGMENT:
        return {}
    import inspect as _inspect

    from m0609_syringe_inspection import metrics as _metrics
    params = _inspect.signature(_metrics.extract_metrics).parameters
    return {
        "break_loose": tuple(params["break_loose_disp_range"].default),
        "glide": tuple(params["glide_disp_range"].default),
    }


def contact_disp_mm(
    samples: Sequence[Sequence[float]],
    rise_n: float = CONTACT_RISE_N,
    hold: int = CONTACT_HOLD_SAMPLES,
) -> Optional[float]:
    """힘이 처음으로 `rise_n` 이상 올라 `hold` 샘플 이상 유지된 변위 [mm].

    자유 하강 구간이 어디서 끝나는지 — 즉 **지표 창을 어디에 놓아야 하는지**를
    실측으로 알려준다. 끝까지 힘이 안 오르면 None.
    """
    if not samples:
        return None
    run = 0
    start_idx = None
    for i, s in enumerate(samples):
        if s[2] >= rise_n:
            if run == 0:
                start_idx = i
            run += 1
            if run >= hold:
                return float(samples[start_idx][1])
        else:
            run = 0
            start_idx = None
    return None


def diagnose_metric_windows(samples: Sequence[Sequence[float]]) -> Optional[str]:
    """지표 창이 접촉 전 구간에 놓였으면 경고 문구를, 문제없으면 None."""
    windows = metric_windows()
    if not windows or not samples:
        return None
    contact_at = contact_disp_mm(samples)
    if contact_at is None:
        return ("⚠ 하강 내내 힘이 오르지 않았습니다 — 툴이 실린지에 닿지 않았거나 "
                "외력 수집이 죽었습니다. 지표는 의미가 없습니다.")

    glide_end = windows["glide"][1]
    if contact_at < glide_end:
        return None   # 창 안에서 접촉이 일어난다 — 정상

    bl, gl = windows["break_loose"], windows["glide"]

    # 창을 접촉점으로 옮기면 지표가 어떻게 나오는지 같이 보여준다.
    # 이 숫자가 있어야 창을 어디로 옮길지, 관리한계를 얼마로 둘지 정할 수 있다.
    shifted = [[s[0], s[1] - contact_at, s[2]] for s in samples if s[1] >= contact_at]
    from m0609_syringe_inspection import metrics as _metrics
    now = _metrics.extract_metrics(list(samples))
    then = _metrics.extract_metrics(shifted)
    compare = (
        f"     지표 비교 (현재 -> 접촉 기준):\n"
        f"       break-loose : {now['break_loose_n']:6.2f} -> {then['break_loose_n']:6.2f} N\n"
        f"       glide mean  : {now['glide_mean_n']:6.2f} -> {then['glide_mean_n']:6.2f} N\n"
        f"       ripple P-P  : {now['ripple_pp_n']:6.2f} -> {then['ripple_pp_n']:6.2f} N\n"
    )

    return (
        f"⚠ 지표 창이 접촉 전 허공을 보고 있습니다.\n"
        f"     실측 접촉 변위        : {contact_at:.1f} mm (힘이 {CONTACT_RISE_N:.1f}N 이상 오른 지점)\n"
        f"     break-loose 창        : {bl[0]:.1f} ~ {bl[1]:.1f} mm\n"
        f"     glide 창              : {gl[0]:.1f} ~ {gl[1]:.1f} mm\n"
        f"     -> 두 창 모두 접촉({contact_at:.1f}mm) 보다 앞이라 지표가 0 에 가깝게 나오고,\n"
        f"        정상 실린지도 break_loose 하한 미달로 Code 2 가 됩니다.\n"
        f"     원인: 실측 disp 는 TCP 하강 거리(0~{samples[-1][1]:.0f}mm)인데, 지표 창은\n"
        f"        기준 곡선(sample_data/*.csv, disp 0~19.5mm = 플런저 행정)에 맞춰져 있습니다.\n"
        + compare +
        f"     m0609_syringe_inspection 의 metrics.extract_metrics 창을 실측 접촉 변위\n"
        f"        기준으로 옮겨야 합니다 (노드 담당과 확인 필요)."
    )


def format_verdict(result, stop_z: float, limits: Optional[Dict[str, float]] = None) -> str:
    """판정 결과와 관리한계를 나란히 보여주는 블록. 로거와 plotter 가 같이 쓴다."""
    code, desc, met, message = result
    lim = dict(limits) if limits else INSPECTION_LIMITS
    lines = [
        "=" * 70,
        f" 📊 [품질 판정 — m0609_syringe_inspection 기준] Code {code} ({desc})",
        f"  - 판정 사유 : {message}",
        "  - 세부 측정 지표 및 관리한계:",
        f"    · 정지 변위 (stop_z)         : {stop_z:.2f} mm "
        f"(기준: <= {lim['z_bottom_threshold']:.1f} mm, 하강 시작점 대비 상대값)",
        f"    · 정지마찰 피크 (Break-loose): {met.get('break_loose_n', 0.0):.2f} N "
        f"(기준: [{lim['break_loose_min']:.1f}, {lim['break_loose_max']:.1f}] N)",
        f"    · 등속 활강력 (Glide Mean)   : {met.get('glide_mean_n', 0.0):.2f} N "
        f"(기준: [{lim['glide_mean_min']:.1f}, {lim['glide_mean_max']:.1f}] N)",
        f"    · 등속 리플 (Ripple P-P)     : {met.get('ripple_pp_n', 0.0):.2f} N "
        f"(기준: <= {lim['ripple_pp_max']:.1f} N)",
        f"    · 활강 중 융기 (Bump)        : {met.get('bump_prominence_n', 0.0):.2f} N "
        f"(기준: < {lim.get('bump_prominence_max', 0.0):.1f} N — 배럴 변형 신호)",
        f"    · 최대 과하중 (Max Force)    : {met.get('max_force_n', 0.0):.2f} N "
        f"(이상값 그물: < {lim['force_damage_limit']:.1f} N — 제품 기준 아님)",
        f"    · 접촉 변위                  : {met.get('contact_disp_mm', -1.0):.1f} mm "
        f"(지표 창의 원점)",
        f"    · 샘플 수                    : {met.get('sample_count', 0)} 개",
        "=" * 70,
    ]
    return "\n".join(lines)


# ── 곡선 CSV (contract 포맷) ─────────────────────────────────────────
# 외력 원본 CSV(tool_force_*.csv)는 fx..tz 6축이라 replay_node 가 못 읽는다.
# 판정에 실제로 쓴 [t_s, disp_mm, force_n] 을 따로 남겨야 같은 곡선을 다른
# 관리한계로 다시 돌려볼 수 있다 — 파라미터 조정의 핵심이다.
CURVE_PREFIX = "curve_"


def curve_path_for(force_csv_path: str) -> str:
    """원본 외력 CSV 경로 -> 짝이 되는 곡선 CSV 경로."""
    d, base = os.path.split(force_csv_path)
    if base.startswith("tool_force_"):
        base = base[len("tool_force_"):]
    return os.path.join(d, CURVE_PREFIX + base)


def save_curve_csv(path: str, samples: Sequence[Sequence[float]], meta: Dict[str, Any]) -> bool:
    """판정에 쓴 곡선을 contract 포맷으로 저장 (replay_node 로 재생 가능)."""
    if contract is None:
        return False
    contract.write_csv(path, [list(s) for s in samples], meta)
    return True


def load_curve_csv(path: str) -> Tuple[List[List[float]], Dict[str, str]]:
    """곡선 CSV -> (samples, meta)."""
    if contract is None:
        raise RuntimeError("m0609_syringe_inspection 을 import 할 수 없어 곡선 CSV 를 읽을 수 없습니다")
    return contract.read_csv(path)
