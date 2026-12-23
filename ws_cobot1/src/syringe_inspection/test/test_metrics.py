"""로봇 없이 도는 판정 로직 검사.

    cd ws_cobot1/src/syringe_inspection && python3 -m pytest test/ -q
"""
import pytest

from syringe_inspection import curves, metrics


def curve(**kw):
    return curves.synth(**kw)


def baseline(n=30):
    return [metrics.compute(c) for c in curves.baseline_set(n)]


def test_지표가_설계값을_되찾는다():
    m = metrics.compute(curve(break_loose=18.0, glide=8.0, ripple=0.0))
    assert m["break_loose_n"] == pytest.approx(18.0, abs=0.5)
    assert m["glide_mean_n"] == pytest.approx(8.0, abs=0.2)
    assert m["ripple_pp_n"] < 0.5


def test_바닥접촉이_등속구간을_오염시키지_않는다():
    """끝을 잘라내지 않으면 40N 급상승이 평균과 p-p 를 망가뜨린다."""
    m = metrics.compute(curve(glide=8.0))
    assert m["glide_mean_n"] < 10.0, "바닥 접촉 구간이 섞였다"


def test_정상품은_ok():
    lim = metrics.build_limits(baseline())
    m = metrics.compute(curve(break_loose=19.5, glide=8.7, seed=99))
    assert metrics.judge(m, lim)[0] == "ok"


def test_코팅부족은_두_지표가_같이_오른다():
    """실리콘 코팅 부족 — 전 구간 상승. ①② 동시 반응 (제안서 §7)"""
    lim = metrics.build_limits(baseline())
    m = metrics.compute(curve(break_loose=40.0, glide=20.0, seed=7))
    verdict, reasons = metrics.judge(m, lim)
    assert verdict == "ng"
    assert any("break_loose" in r for r in reasons)
    assert any("glide_mean" in r for r in reasons)


def test_이물은_변동폭만_오른다():
    """가스켓 이물 — 평균은 정상, 국부 스파이크. ③만 반응 (제안서 §7)"""
    lim = metrics.build_limits(baseline())
    m = metrics.compute(curve(break_loose=18.5, glide=8.2, ripple=3.0, seed=11))
    verdict, reasons = metrics.judge(m, lim)
    assert verdict == "ng"
    assert all("ripple" in r for r in reasons), f"③만 걸려야 하는데: {reasons}"


def test_변동폭이_작은_것은_불량이_아니다():
    """ripple 은 위쪽만 본다. 힘이 고른 것은 좋은 것이다."""
    lim = metrics.build_limits(baseline())
    m = metrics.compute(curve(break_loose=19.0, glide=8.5, seed=3))
    m["ripple_pp_n"] = 0.0
    assert metrics.judge(m, lim)[0] != "ng"


def test_경계_구간이_동작한다():
    lim = metrics.build_limits(baseline())
    m = metrics.compute(curve(seed=5))
    center, hi = lim["glide_mean_n"]["mean"], lim["glide_mean_n"]["hi"]
    m["glide_mean_n"] = center + (hi - center) * 0.9      # 한계의 90%
    assert metrics.judge(m, lim)[0] == "margin"


def test_스트로크가_짧으면_이유를_말하고_거부한다():
    with pytest.raises(metrics.NotEnoughData, match="등속 구간"):
        metrics.compute(curve(stroke=4.0, n=100))


def test_기준선_산포가_0이어도_관리한계가_붕괴하지_않는다():
    """정상품이 지나치게 고르면 σ→0 이 되어 잡음도 NG 가 된다.
    표준편차 하한이 그걸 막는지 본다."""
    flat = [metrics.compute(curve(seed=0)) for _ in range(10)]   # 완전히 동일
    lim = metrics.build_limits(flat)
    for key in ("break_loose_n", "glide_mean_n", "ripple_pp_n"):
        assert lim[key]["hi"] > lim[key]["lo"], f"{key} 한계가 한 점으로 붕괴"
        assert lim[key]["sd_floored"] is True

    # 잡음 수준(하한 이내)의 차이는 NG 가 아니어야 한다
    m = metrics.compute(curve(seed=0))
    m["ripple_pp_n"] += metrics.MIN_SD_N * 0.5
    assert metrics.judge(m, lim)[0] != "ng"
