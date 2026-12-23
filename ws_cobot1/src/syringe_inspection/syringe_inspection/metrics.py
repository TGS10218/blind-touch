#!/usr/bin/env python3
"""힘–변위 곡선에서 3지표를 뽑고 판정한다.

ROS 에 의존하지 않는 순수 파이썬이다. 로봇 없이 만들고 테스트할 수 있게
일부러 분리했다. 백엔드도 이 모듈을 그대로 쓴다.

지표 (제안서 §6)
    ① break_loose_n  정지마찰 극복 피크 — 초기 구간의 최대 힘
    ② glide_mean_n   등속 구간 평균 — 마찰 특성
    ③ ripple_pp_n    등속 구간 peak-to-peak — 이물·긁힘·진원도

판정은 임계값 비교뿐이다. 정상 샘플 N개의 평균 ± 3σ 를 관리한계로 삼는다
(SPC 의 표준적 접근). 학습 모델이 개입할 여지가 없고, 판정 근거를 수치로
설명할 수 있어야 품질 문서로 인정받는다.
"""

import math

#: 초기 피크를 찾을 구간. 변위 0 부터 이 값까지에서 최대 힘을 break-loose 로 본다.
BREAK_LOOSE_MM = 2.0

#: 등속 구간. 초기 피크를 지난 뒤부터 바닥 접촉 전까지.
#: 끝을 잘라내는 이유 — 플런저가 배럴 바닥에 닿으면 힘이 급상승해
#: 마찰 특성이 아닌 값이 평균과 p-p 를 오염시킨다.
GLIDE_START_MM = 3.0
GLIDE_END_TRIM_MM = 2.0

#: 관리한계 폭. 평균 ± SIGMA_K x 표준편차
SIGMA_K = 3.0

#: 경계(margin) 구간. 관리한계의 이 비율을 넘으면 '경계' 로 본다.
#: 확정 시험 장비로 넘길 대상을 고르기 위한 구간이다.
MARGIN_RATIO = 0.8

#: 표준편차 하한 [N]. 기준선 산포가 0 에 가까우면 관리한계가 한 점으로
#: 붕괴해서, 잡음 수준의 차이도 전부 NG 가 된다. 센서가 구분하지 못하는
#: 크기를 불량 판정 근거로 삼을 수는 없으므로 바닥을 깐다.
#:
#: **이 값은 실측으로 정해야 한다.** session_check 의 resolution 모드가
#: 정지 상태 3σ 를 재준다. 그 값을 여기 넣으면 "센서가 구분 못 하는 차이는
#: 판정하지 않는다" 가 수치로 보장된다.
MIN_SD_N = 0.05

#: 평균 대비 최소 산포. 힘이 큰 지표일수록 절대 하한만으로는 부족하다.
MIN_SD_RATIO = 0.01


class NotEnoughData(ValueError):
    """지표를 낼 만큼 곡선이 확보되지 않았다."""


def _window(samples, lo_mm, hi_mm):
    return [s for s in samples if lo_mm <= s[1] < hi_mm]


def compute(samples, break_loose_mm=BREAK_LOOSE_MM,
            glide_start_mm=GLIDE_START_MM, glide_end_trim_mm=GLIDE_END_TRIM_MM):
    """samples: [[t_s, disp_mm, force_n], ...] → 지표 dict.

    변위가 단조 증가한다고 가정하지 않는다. 구간을 변위 값으로 자른다.
    """
    if len(samples) < 10:
        raise NotEnoughData(f"샘플이 {len(samples)}개뿐입니다 (최소 10)")

    max_disp = max(s[1] for s in samples)
    glide_end = max_disp - glide_end_trim_mm

    if glide_end <= glide_start_mm:
        raise NotEnoughData(
            f"등속 구간이 없습니다. 최대 변위 {max_disp:.1f}mm 로는 "
            f"{glide_start_mm}~{glide_end:.1f}mm 구간을 잡을 수 없습니다. "
            "가압 스트로크를 늘리거나 구간 설정을 낮추세요."
        )

    initial = _window(samples, 0.0, break_loose_mm)
    glide = _window(samples, glide_start_mm, glide_end)

    if not initial:
        raise NotEnoughData(f"초기 구간(0~{break_loose_mm}mm)에 샘플이 없습니다")
    if len(glide) < 5:
        raise NotEnoughData(f"등속 구간 샘플이 {len(glide)}개뿐입니다 (최소 5)")

    gf = [s[2] for s in glide]
    mean = sum(gf) / len(gf)

    return {
        "break_loose_n": max(s[2] for s in initial),
        "glide_mean_n": mean,
        "ripple_pp_n": max(gf) - min(gf),
        "n_samples": len(samples),
        "n_glide": len(glide),
        "max_disp_mm": max_disp,
    }


def build_limits(baseline, sigma_k=SIGMA_K, min_sd_n=MIN_SD_N,
                 min_sd_ratio=MIN_SD_RATIO):
    """정상 샘플들의 지표 목록 → 관리한계.

    baseline: compute() 결과 dict 의 리스트 (정상품 30개 이상 권장)

    표준편차에 하한을 건다. 기준선이 지나치게 고르면 관리한계가 한 점으로
    붕괴해서 잡음 수준의 차이까지 NG 로 만들기 때문이다. 하한이 실제로
    적용됐는지는 결과의 `sd_floored` 로 알 수 있다.
    """
    if len(baseline) < 2:
        raise NotEnoughData(f"기준선에 샘플이 {len(baseline)}개뿐입니다 (최소 2)")

    limits = {
        "sigma_k": sigma_k,
        "n_baseline": len(baseline),
        "min_sd_n": min_sd_n,
        "min_sd_ratio": min_sd_ratio,
    }
    for key in ("break_loose_n", "glide_mean_n", "ripple_pp_n"):
        vals = [b[key] for b in baseline]
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / (len(vals) - 1)
        raw_sd = math.sqrt(var)
        sd = max(raw_sd, min_sd_n, abs(mean) * min_sd_ratio)
        limits[key] = {
            "mean": mean,
            "sd": sd,
            "raw_sd": raw_sd,
            "sd_floored": sd > raw_sd,
            "lo": mean - sigma_k * sd,
            "hi": mean + sigma_k * sd,
        }
    return limits


def judge(m, limits, margin_ratio=MARGIN_RATIO):
    """지표 + 관리한계 → (verdict, reasons).

    ripple 은 **위쪽만** 본다. 힘이 고르게 나오는 것은 불량이 아니다.
    """
    reasons, worst = [], 0.0

    for key, upper_only in (
        ("break_loose_n", False),
        ("glide_mean_n", False),
        ("ripple_pp_n", True),
    ):
        lim = limits[key]
        v = m[key]
        center = lim["mean"]
        half = (lim["hi"] - lim["mean"]) or 1e-9
        dev = (v - center) / half          # 1.0 = 관리한계
        dev = max(dev, 0.0) if upper_only else abs(dev)
        worst = max(worst, dev)
        if dev >= 1.0:
            side = "높음" if v > center else "낮음"
            reasons.append(
                f"{key} {v:.2f} ({side}, 한계 {lim['lo']:.2f}~{lim['hi']:.2f})"
            )

    if worst >= 1.0:
        return "ng", reasons
    if worst >= margin_ratio:
        return "margin", [f"관리한계의 {worst * 100:.0f}% 지점"]
    return "ok", []
