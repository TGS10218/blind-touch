#!/usr/bin/env python3
"""5대 품질 판정 시나리오별 가상 합성 곡선(Synthetic Curve) 생성기.

실제 로봇이나 센서가 없는 가상 환경에서도 5대 유형(Code 0~4)의 촉각 데이터를
수학적 물리 모델로 생성하여 테스트 및 시뮬레이션을 수행할 수 있습니다.
"""

import math
import random
from typing import Dict, List, Tuple
from m0609_syringe_inspection import contract


#: 슬롯 상공에서 툴이 실린지에 닿기까지의 **자유 하강 거리** [mm].
#: 2026-08-26 실기 5개 시료에서 14.0~17.3mm 였다. disp 는 TCP 하강 거리이므로
#: 이 구간이 곡선 앞에 그대로 붙는다 — 합성 곡선도 같은 모양이어야
#: metrics 의 접촉 보정이 실제와 같은 경로를 탄다.
CONTACT_GAP_MM = 17.0

#: 자유 하강 구간의 배경 외력 [N]. 실측 빈 슬롯 최대 2.05N.
FREE_AIR_N = 0.4

#: 상태별 실측 프로파일 (2026-08-26, ws_cobot1/data/curve_*.csv).
#:
#:   peak_n     : 접촉 직후 4mm 구간의 힘 (break-loose 창)
#:   glide_n    : 활강 구간 평균 (glide 창)
#:   ripple_n   : 활강 구간 변동폭 P-P
#:   end_p_mm   : 접촉 이후 몇 mm 에서 종료 사건이 나는가 (None = 끝까지)
#:   end_n      : 그때의 힘 (제동 오버슈트 포함)
#:   stop_z     : 최종 정지 변위 (하강 시작점 대비)
#:   bump       : (시작mm, 폭mm, 최대높이N) 활강 중 일시적 융기 — 배럴 변형 신호.
#:                올라갔다가 **원래대로 돌아온다.** 없으면 None.
SCENARIO_PROFILES = {
    contract.CODE_OK: dict(
        peak_n=8.2, glide_n=9.2, ripple_n=2.0, end_p_mm=114.0, end_n=32.1, stop_z=-110.7),
    contract.CODE_RECYCLE_COATING: dict(
        # 코팅이 부족하면 활강 마찰이 올라간다. 끝까지 30N 에 안 닿아 제동이 없다.
        peak_n=11.3, glide_n=13.7, ripple_n=2.5, end_p_mm=None, end_n=18.3, stop_z=-110.5),
    contract.CODE_RECYCLE_PEAK: dict(
        # 결합 불량 — 닿자마자 30N. 플런저가 아예 안 밀린다.
        peak_n=30.2, glide_n=30.2, ripple_n=0.3, end_p_mm=2.0, end_n=30.2, stop_z=-6.4),
    contract.CODE_DISCARD_FOREIGN: dict(
        # 이물질 — 활강은 정상인데 중간에 걸려 바닥에 못 간다.
        peak_n=7.0, glide_n=9.5, ripple_n=2.2, end_p_mm=73.0, end_n=46.9, stop_z=-88.4),
    contract.CODE_DISCARD_DAMAGE: dict(
        # 배럴 손상 — 깊이는 정상인데 **중간에서 힘이 튀었다가 돌아온다.**
        # 실측(run05): 65mm 에서 7.3N -> 80mm 에서 15.4N -> 95mm 에서 6.0N.
        peak_n=7.2, glide_n=7.4, ripple_n=2.0, end_p_mm=106.0, end_n=45.5, stop_z=-112.0,
        bump=(53.0, 30.0, 12.0)),
    contract.CODE_EMPTY: dict(
        # 빈 슬롯 — **아무것도 안 닿는다.** 하강 한계까지 자유 낙하 노이즈만 남고
        # 접촉이 한 번도 안 잡히므로 judgment 가 Code 5 로 가른다.
        # peak/glide 는 쓰이지 않는다 (접촉 이후 구간이 없다). 값은 자유 하강
        # 배경값에 맞춰 둔다 — 혹시 접촉 구간이 생기더라도 지표가 튀지 않게.
        peak_n=FREE_AIR_N, glide_n=FREE_AIR_N, ripple_n=0.2,
        end_p_mm=None, end_n=FREE_AIR_N, stop_z=-127.69, no_contact=True),
}


def generate_synthetic_curve(
    code: int,
    press_speed_mms: float = 20.0,
    sampling_hz: float = 100.0,
    noise_level: float = 0.05,
    contact_gap_mm: float = CONTACT_GAP_MM,
) -> Tuple[List[List[float]], float]:
    """지정된 판정 코드(Code 0~5)에 해당하는 가상 가압 데이터 생성.

    **실측 곡선과 같은 좌표계로 만든다.** `disp` 는 슬롯 상공을 0 으로 한 TCP
    하강 거리이고, 앞쪽 `contact_gap_mm` 는 아무것도 안 닿은 자유 하강이다.
    예전에는 이 구간 없이 플런저 행정(0~20mm)만 만들어서, 합성 곡선은 통과하는데
    실측 곡선은 전부 오분류되는 상태를 못 잡았다.

    Returns:
        (samples, stop_z)
        samples: [[t_s, disp_mm, force_n], ...]
        stop_z: 최종 정지 변위 (mm, 하강 시작점 대비 음수)
    """
    prof = SCENARIO_PROFILES.get(code)
    if prof is None:
        prof = SCENARIO_PROFILES[contract.CODE_OK]

    dt = 1.0 / sampling_hz
    step_mm = press_speed_mms * dt
    end_p = prof["end_p_mm"]
    # 종료 사건이 없으면 정지 변위까지 간다 (자유 하강 구간을 더해서)
    last_p = end_p if end_p is not None else (abs(prof["stop_z"]) - contact_gap_mm)
    total_steps = int((contact_gap_mm + last_p) / step_mm) + 1

    samples: List[List[float]] = []
    for i in range(total_steps):
        t_s = i * dt
        disp = i * step_mm
        noise = random.gauss(0, noise_level)

        if prof.get("no_contact"):
            # 빈 슬롯 — 끝까지 아무것도 안 닿는다. 접촉 임계(metrics 의
            # contact_rise_n, 3.0N)를 한 번도 못 넘어야 Code 5 가 나온다.
            force = FREE_AIR_N + noise
        elif disp < contact_gap_mm:
            force = FREE_AIR_N + noise          # 아직 안 닿았다
        else:
            p = disp - contact_gap_mm           # 접촉 이후 변위
            if end_p is not None and p >= end_p:
                samples.append(contract.pack_sample(t_s, disp, prof["end_n"]))
                break
            if p <= 4.0:
                force = prof["peak_n"] + noise  # break-loose 창
            else:
                # 활강 — 평균 glide_n, P-P 가 ripple_n 이 되도록 흔든다
                force = prof["glide_n"] + math.sin(p * 0.6) * (prof["ripple_n"] / 2.0) + noise
                # 배럴 변형 — 그 지점을 지나는 동안만 힘이 솟았다가 돌아온다
                b = prof.get("bump")
                if b is not None:
                    b_start, b_width, b_height = b
                    if b_start <= p <= b_start + b_width:
                        phase = (p - b_start) / b_width          # 0 -> 1
                        force += b_height * math.sin(math.pi * phase)

        samples.append(contract.pack_sample(t_s, disp, max(0.0, force)))

    return samples, prof["stop_z"]


def generate_scenario_csvs(output_dir: str = "sample_data") -> Dict[str, str]:
    """시나리오별 샘플 CSV 파일 일괄 생성 (빈 슬롯 포함)."""
    import os
    os.makedirs(output_dir, exist_ok=True)

    file_map = {}
    for code, name in contract.CODE_NAMES.items():
        samples, stop_z = generate_synthetic_curve(code)
        file_path = os.path.join(output_dir, f"curve_code{code}_{name}.csv")
        meta = {
            "code": str(code),
            "verdict": name,
            "stop_z": f"{stop_z:.2f}",
            "description": contract.CODE_DESCRIPTIONS[code],
        }
        contract.write_csv(file_path, samples, meta)
        file_map[name] = file_path

    return file_map
