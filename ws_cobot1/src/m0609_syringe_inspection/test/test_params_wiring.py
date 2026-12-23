#!/usr/bin/env python3
"""관리한계 배선 테스트 — yaml 의 값이 판정까지 닿는지. ROS 없이 돈다.

    cd ws_cobot1/src/m0609_syringe_inspection && python3 -m pytest test -q

왜 여기까지 테스트하나
    `inspection_node` 는 `DEFAULT_LIMITS` 의 키로 파라미터를 선언하고 그 이름
    그대로 yaml 에서 읽는다. 그래서 **yaml 의 키가 하나라도 어긋나면 조용히
    기본값으로 떨어진다** — 노드는 에러 없이 뜨고, 튜닝만 반영되지 않는다.
    실기에서 "기준을 바꿨는데 판정이 그대로" 로 나타나는 종류라 눈에 안 잡힌다.
"""

import pathlib

import pytest
import yaml

from m0609_syringe_inspection.judgment import DEFAULT_LIMITS

_PARAMS = pathlib.Path(__file__).resolve().parents[1] / "config" / "inspection_params.yaml"


@pytest.fixture(scope="module")
def params():
    return yaml.safe_load(_PARAMS.read_text(encoding="utf-8"))


def test_모든_관리한계가_yaml_에_있다(params):
    """하나라도 빠지면 그 항목만 조용히 기본값으로 판정된다."""
    declared = params["/**"]["ros__parameters"]
    missing = set(DEFAULT_LIMITS) - set(declared)
    assert not missing, f"yaml 에 없는 관리한계: {sorted(missing)}"


def test_관리한계가_한_곳에만_있다(params):
    """노드별 블록에 두 벌로 적으면 한쪽만 튜닝됐을 때 판정이 갈린다."""
    for node, block in params.items():
        if node == "/**":
            continue
        dup = set(DEFAULT_LIMITS) & set(block.get("ros__parameters", {}))
        assert not dup, f"{node} 에 관리한계가 또 있다: {sorted(dup)}"


def test_값이_숫자다(params):
    declared = params["/**"]["ros__parameters"]
    for key in DEFAULT_LIMITS:
        assert isinstance(declared[key], (int, float)), f"{key} 가 숫자가 아니다"


def test_상하한이_뒤집히지_않았다(params):
    """min > max 면 모든 검사가 그 지표로 NG 가 된다."""
    p = params["/**"]["ros__parameters"]
    assert p["break_loose_min"] < p["break_loose_max"]
    assert p["glide_mean_min"] < p["glide_mean_max"]


def test_외력_신선도_임계값이_있다(params):
    """가압 감시 루프가 이 값으로 '힘을 못 보는 상태' 를 판단한다."""
    stale = params["/**"]["ros__parameters"]["force_stale_s"]
    # 서비스 폴링이 0.15초 타임아웃이라, 이보다 짧으면 정상 상황에서도 걸린다.
    assert 0.15 < float(stale) <= 5.0


def test_정지마찰_상한이_제동_임계를_넘지_않는다(params):
    """조립 불량(Code 2)의 정의와 판정식을 붙잡아 두는 불변식.

    조립 불량은 "force_limit_z 로 눌러도 플런저가 안 밀리는" 개체다. 하강 감시
    루프가 그 힘에서 제동하므로, 그런 개체의 break_loose 는 **force_limit_z +
    제동 오버슈트**로 찍힌다 (2026-08-26 실측 30.176N, 제동 30.0N).

    판정식은 `break_loose > break_loose_max` 다. 상한을 제동 임계보다 **위로**
    올리면 제동이 걸린 개체조차 상한을 못 넘어 Code 2 가 안 나오고, 다음 규칙인
    stop_z 에 걸려 **Code 3(폐기)** 으로 샌다 — 에러 없이 배출 박스만 갈린다.
    """
    p = params["/**"]["ros__parameters"]
    assert p["break_loose_max"] <= p["force_limit_z"], (
        f"break_loose_max({p['break_loose_max']}) 가 제동 임계 "
        f"force_limit_z({p['force_limit_z']}) 보다 큽니다 — 조립 불량이 폐기 박스로 샙니다"
    )


# ── 강제 조립 (Code 2 취급) ─────────────────────────────────────────

def _force_assembly_keys(params):
    return {k: v for k, v in params["/**"]["ros__parameters"].items()
            if k.startswith("force_assembly_")}


def test_강제_조립_파라미터가_노드에_선언돼_있다(params):
    """yaml 에만 있고 declare_parameter 가 없으면 **조용히 무시된다.**

    노드는 에러 없이 뜨고, 값을 바꿔도 동작만 그대로다. 관리한계와 같은
    실패 방식이라 같은 방식으로 막는다. rclpy 없이 돌아야 하므로 소스를 읽는다.
    """
    import re

    src = (pathlib.Path(__file__).resolve().parents[1]
           / "m0609_syringe_inspection" / "inspection_node.py").read_text(encoding="utf-8")
    declared = set(re.findall(r'declare_parameter\(\s*"([^"]+)"', src))

    missing = set(_force_assembly_keys(params)) - declared
    assert not missing, f"노드가 선언하지 않는 yaml 키: {sorted(missing)}"


def test_뚫기_힘이_제동_임계보다_크다(params):
    """1단계가 이미 멈춘 힘으로 다시 밀면 아무것도 못 뚫는다 — 조용히 실패한다."""
    p = params["/**"]["ros__parameters"]
    assert p["force_assembly_force_start_n"] > p["force_limit_z"]


def test_뚫기_상한이_중단선_아래다(params):
    """상한이 중단선 이상이면 마지막 단계가 스스로 중단을 부른다."""
    p = params["/**"]["ros__parameters"]
    assert p["force_assembly_force_start_n"] <= p["force_assembly_force_max_n"]
    assert p["force_assembly_force_max_n"] < p["force_assembly_abort_n"]


def test_강제_조립_대상이_판정_코드다(params):
    """대상 코드가 실제 판정 코드여야 한다. 오타면 아무 슬롯에서도 안 돈다."""
    from m0609_syringe_inspection import contract

    codes = params["/**"]["ros__parameters"]["force_assembly_codes"]
    assert codes, "대상 코드가 비어 있으면 기능 전체가 꺼진 것과 같다"
    for c in codes:
        assert int(c) in contract.CODE_NAMES, f"{c} 는 판정 코드가 아니다"


# ── 지표 창 (곡선의 어디를 재는가) ──────────────────────────────────
#
# 관리한계와 같은 실패 방식을 갖는다: 키가 어긋나면 조용히 코드 기본값으로
# 떨어지고, 노드는 에러 없이 뜬다. 다른 점은 **증상이 더 안 보인다는 것**이다 —
# 관리한계는 화면에 숫자가 뜨지만 창은 아무 데도 안 뜬다.

def test_모든_지표창이_yaml_에_있다(params):
    from m0609_syringe_inspection.judgment import DEFAULT_WINDOWS

    declared = params["/**"]["ros__parameters"]
    missing = set(DEFAULT_WINDOWS) - set(declared)
    assert not missing, f"yaml 에 없는 지표 창: {sorted(missing)}"


def test_지표창이_노드에_선언되고_판정으로_넘어간다():
    """선언만 하고 안 넘기면 yaml 이 화면상 존재할 뿐 판정은 기본값으로 돈다.

    창은 `DEFAULT_WINDOWS` 를 루프로 선언하므로 키 하나씩 볼 수 없다.
    루프와 전달 두 가지가 살아 있는지를 소스에서 본다 (rclpy 없이 돌아야 한다).
    """
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "m0609_syringe_inspection" / "inspection_node.py").read_text(encoding="utf-8")
    assert "DEFAULT_WINDOWS.items()" in src, "노드가 지표 창 파라미터를 선언하지 않는다"
    assert "windows=self.windows" in src, "선언한 지표 창을 판정으로 안 넘긴다"


def test_접촉_유지_샘플수가_정수다(params):
    """노드가 int 로 declare 한다 — yaml 에 5.0 을 적으면 타입 불일치로 안 뜬다."""
    assert isinstance(params["/**"]["ros__parameters"]["contact_hold_samples"], int)


def test_지표창_구간이_뒤집히지_않았다(params):
    """min > max 면 그 창이 비어 폴백 경로(초기 10개 샘플 등)로 떨어진다."""
    p = params["/**"]["ros__parameters"]
    assert p["break_loose_disp_min"] < p["break_loose_disp_max"]
    assert p["glide_disp_min"] < p["glide_disp_max"]


def test_판정이_yaml_지표창을_실제로_쓴다(params):
    """**배선 확인** — 창을 바꾸면 지표가 바뀌어야 한다.

    `judgment` 가 `extract_metrics(samples)` 를 인자 없이 부르던 시절에는 이
    테스트가 실패한다. 그게 §16.4 가 지적한 상태다.
    """
    from m0609_syringe_inspection import contract
    from m0609_syringe_inspection.judgment import evaluate_inspection

    # 접촉(3N 이상 5샘플) 후, 앞은 5N · 뒤는 15N 인 곡선
    samples = []
    for i in range(400):
        disp = i * 0.2
        force = 0.1 if disp < 10.0 else (5.0 if disp < 30.0 else 15.0)
        samples.append(contract.pack_sample(i * 0.01, disp, force))

    wide = evaluate_inspection(samples, stop_z=-110.0)[2]["glide_mean_n"]
    narrow = evaluate_inspection(
        samples, stop_z=-110.0,
        windows={"glide_disp_min": 4.0, "glide_disp_max": 15.0},
    )[2]["glide_mean_n"]

    assert wide != narrow, (
        "지표 창을 바꿔도 지표가 그대로다 — judgment 가 창을 metrics 로 안 넘기고 있다"
    )


def test_변위_축_파라미터가_있다(params):
    """`disp_read_hz` — 판정 창이 자르는 x 축을 무엇으로 만드느냐.

    기본은 0(추정 축 `t × press_speed`)이다. 여기를 켜면 축이 10~35% 줄어
    같은 창이 실린지의 다른 구간을 본다 — 관리한계 재조정 없이 켜면 안 된다.
    """
    p = params["/**"]["ros__parameters"]
    assert "disp_read_hz" in p, "변위 축 파라미터가 yaml 에 없다"
    hz = float(p["disp_read_hz"])
    assert hz >= 0.0
    if hz > 0.0:
        # 축 오차 상한 = 주기 × 속도. 100Hz 루프보다 빠르게 읽을 수는 없다.
        assert hz <= 100.0, "루프가 100Hz 다 — 그보다 빠른 읽기 주기는 의미가 없다"


# ── 파지 확인 (헛물림 감지) ────────────────────────────────────────
#
# 검증이 정확해도 **결과를 안 보면** 슬롯 상태가 틀어진다. 헛물림이면 실린지가
# 슬롯에 그대로 남는데, 그 슬롯을 비었다고 표시하면 3단계 보충이 그 위에
# 양품을 또 꽂는다. 증상이 로그에만 나고 화면에는 "배출 완료" 로 보인다.

def _node_src():
    return (pathlib.Path(__file__).resolve().parents[1]
            / "m0609_syringe_inspection" / "inspection_node.py").read_text(encoding="utf-8")


def test_배출_결과를_보고_슬롯을_비운다():
    src = _node_src()
    assert "if self._execute_discharge(slot_idx, dest):" in src, (
        "배출 결과를 안 보고 슬롯을 비우고 있다 — 헛물림이면 실린지 위에 양품을 꽂는다"
    )
    assert "\n                self._execute_discharge(slot_idx, dest)\n" not in src, (
        "반환값을 버리는 호출이 남아 있다"
    )


def test_배출이_성공_여부를_돌려준다():
    """호출부가 볼 값이 없으면 위 테스트가 통과해도 의미가 없다."""
    import ast

    tree = ast.parse(_node_src())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "_execute_discharge")
    returns = [n for n in ast.walk(fn) if isinstance(n, ast.Return)]
    assert returns, "_execute_discharge 가 아무것도 안 돌려준다"
    assert all(r.value is not None for r in returns), (
        "값 없는 return 이 남아 있다 — 그 경로는 None(=실패)으로 읽힌다"
    )


def test_파지_확인_파라미터가_yaml_과_코드에서_같다(params):
    """yaml 이 이기지만, 코드 기본값이 다르면 어느 게 기준인지 헷갈린다."""
    import re

    p = params["/**"]["ros__parameters"]
    src = _node_src()
    for key in ("grip_verify_touch_mm", "grip_verify_force_n"):
        assert key in p, f"{key} 가 yaml 에 없다"
        m = re.search(rf'declare_parameter\(\s*"{key}",\s*([0-9.]+)\s*\)', src)
        assert m, f"{key} 를 노드가 선언하지 않는다"
        assert float(m.group(1)) == float(p[key]), (
            f"{key}: 코드 기본값 {m.group(1)} != yaml {p[key]}"
        )


def test_터치_깊이가_접촉_판정보다_넉넉하다(params):
    """트레이가 실린지 하단만 잡아 살짝 떠 있을 수 있다 — 그만큼 여유가 필요하다."""
    p = params["/**"]["ros__parameters"]
    assert p["grip_verify_touch_mm"] >= 10.0, (
        "터치 깊이가 짧으면 정상 파지를 헛물림으로 오판한다"
    )


def test_밀어넣기_제동이_1단계보다_세다(params):
    """② 가 1단계와 같은 힘에서 멈추면 **깊이 증가를 못 잰다.**

    ① 이 45~60N 으로 뚫어도 ② 가 30N 에서 멈추면 stop_z 는 "끝까지 들어간
    지점" 이 아니라 "30N 이 걸리는 지점" 이다. gained 가 안 커져서 강제 조립이
    매번 무효로 끝난다 (2026-08-27 실기에서 실제로 그랬다 — ① 3.50mm 내려갔는데
    ② 는 1.49mm 만 보고했다).
    """
    p = params["/**"]["ros__parameters"]
    assert p["force_assembly_press_limit_n"] > p["force_limit_z"], (
        "밀어넣기 제동이 1단계 제동 이하다 — ① 이 뚫은 만큼이 안 보인다"
    )


def test_밀어넣기_제동이_뚫기_상한_이상이다(params):
    """① 이 그 힘으로 밀어 넣은 깊이를 ② 가 확인할 수 있어야 한다."""
    p = params["/**"]["ros__parameters"]
    assert p["force_assembly_press_limit_n"] >= p["force_assembly_force_max_n"], (
        "① 이 밀어 넣은 깊이에 ② 가 못 닿는다"
    )


def test_밀어넣기_제동이_중단선을_넘지_않는다(params):
    """중단선은 이 셀이 실린지에 가하기로 한 힘의 천장이다."""
    p = params["/**"]["ros__parameters"]
    assert p["force_assembly_press_limit_n"] <= p["force_assembly_abort_n"]
