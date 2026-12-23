#!/usr/bin/env python3
"""합성 힘–변위 곡선. ROS 에 의존하지 않는다.

리플레이 노드와 테스트가 **같은 곡선 생성기를 쓴다.** 각자 만들면
곡선 모양이 갈라져서, 테스트는 통과하는데 화면에서는 다르게 보이는 일이 생긴다.

실측 CSV 가 생기면 이 모듈은 백업용으로만 남는다.
"""

import math
import random

#: 곡선 구간 (mm). 제안서 §6 그림 3 의 형태를 따른다.
RISE_MM = 1.0        # 정지마찰 극복까지
SETTLE_MM = 2.5      # 피크에서 등속으로 내려앉는 지점
BOTTOM_MM = 2.0      # 끝에서 이만큼은 바닥 접촉 구간
BOTTOM_SLOPE = 40.0  # 바닥 접촉 시 힘 급상승 [N per BOTTOM_MM]


def synth(break_loose=18.0, glide=8.0, ripple=0.0, noise=0.05,
          stroke=20.0, n=600, dt=0.01, seed=0):
    """[[t_s, disp_mm, force_n], ...] 를 만든다.

    break_loose  ① 초기 피크 [N]
    glide        ② 등속 구간 평균 [N]
    ripple       ③ 등속 구간 진폭 [N] — 이물·긁힘 모사
    """
    rng = random.Random(seed)
    out = []
    for i in range(n):
        d = stroke * i / (n - 1)
        if d < RISE_MM:
            f = break_loose * (d / RISE_MM)
        elif d < SETTLE_MM:
            f = break_loose - (break_loose - glide) * ((d - RISE_MM) / (SETTLE_MM - RISE_MM))
        elif d < stroke - BOTTOM_MM:
            f = glide + ripple * math.sin(d * 4.0) + rng.uniform(-noise, noise)
        else:
            f = glide + BOTTOM_SLOPE * ((d - (stroke - BOTTOM_MM)) / BOTTOM_MM)
        out.append([i * dt, d, f])
    return out


#: 리플레이가 순환시킬 세트. 정상 3개에 제안서 §7 의 불량 3종을 섞어,
#: 화면에서 판정이 실제로 갈리는 것을 볼 수 있게 했다.
DEMO_SET = [
    ("정상", dict(seed=1)),
    ("정상", dict(break_loose=18.6, glide=8.3, seed=2)),
    ("코팅 부족", dict(break_loose=40.0, glide=20.0, seed=3)),
    ("정상", dict(break_loose=17.9, glide=7.8, seed=4)),
    ("가스켓 이물", dict(break_loose=18.4, glide=8.2, ripple=3.0, seed=5)),
    ("배럴 변형", dict(break_loose=19.0, glide=9.5, ripple=1.6, seed=6)),
]


def baseline_set(n=30):
    """관리한계 수립용 정상 곡선 묶음. 개체 산포를 조금씩 준다."""
    return [synth(break_loose=18 + i * 0.1, glide=8 + i * 0.05, seed=i)
            for i in range(n)]
