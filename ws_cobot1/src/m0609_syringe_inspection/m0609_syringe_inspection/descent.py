#!/usr/bin/env python3
"""하강 변위(`disp`) 추적 — **판정 입력의 x 축**.

`disp` 는 판정이 지표를 자르는 축이다 (break-loose 창, glide 창, 융기 구간).
이 축이 늘어나면 같은 창이 실린지의 **다른 물리 구간**을 본다. 힘 값은 그대로인데
판정만 달라진다 — 에러가 안 난다.

지금까지는 `disp = t × press_speed` 였다. 2026-08-26 실측 5개(`test/measured/`)로
추정과 실제 하강량(`stop_z_mm`)을 맞춰보면 이만큼 어긋나 있다:

    code0 정상    추정 131.16mm  실측 110.71mm  +20.45mm  (+18.5%)
    code1 코팅    추정 141.37mm  실측 104.55mm  +36.83mm  (+35.2%)
    code2 결합    추정  16.10mm  실측   6.43mm   +9.67mm (+150.3%)
    code3 이물질  추정  99.23mm  실측  88.36mm  +10.88mm  (+12.3%)
    code4 배럴    추정 122.90mm  실측 112.02mm  +10.88mm   (+9.7%)

가감속 램프와 제동 후 감속 꼬리가 통째로 축에 들어가고, **걸려서 실제로는 안
내려가는 동안에도 축은 20mm/s 로 계속 증가한다** (code2 가 그 경우다 — 6.4mm 만
내려갔는데 축은 16.1mm 를 가리킨다).

이 모듈은 그 축을 **실측 Z** 로 바꾼다. `rclpy` 를 쓰지 않는다 — Z 를 읽는
방법은 호출자가 콜러블로 넘긴다. 그래야 검사 노드와 조정 도구가 같은 계산을
쓰면서, 테스트는 로봇 없이 돈다.

⚠ **켜면 판정이 달라진다.** 지금 관리한계는 전부 추정 축 위에서 잡힌 값이다
(접촉 변위 14.0~17.3mm, glide 창 4~40mm 등). 실측 축으로 바꾸면 축이 10~35%
줄어들어 창이 다른 구간을 본다. `disp_read_hz` 기본값이 0(꺼짐)인 이유다 —
실기에서 실측 축으로 5종을 다시 찍고 관리한계를 재조정한 뒤에 켠다.
"""

from typing import Callable, Dict, Optional


#: Z 읽기를 이만큼 연속으로 실패하면 추정 축으로 물러선다.
#: 한 번 튀는 것(서비스 타임아웃)으로 축을 통째로 바꾸지는 않는다.
MAX_CONSECUTIVE_FAILURES = 3

#: `disp_read_hz` 를 안 줬을 때의 읽기 주기 [s].
DEFAULT_READ_PERIOD_S = 0.05


class DispTracker:
    """하강 변위를 잰다. 실측 Z 를 못 쓰면 `t × press_speed` 로 물러선다.

    **추정 경로와 실측 경로가 같은 식을 쓴다.**

        disp = anchor_disp + (t - anchor_t) × press_speed

    Z 를 한 번 읽을 때마다 앵커를 실측값으로 옮기고, 읽기 사이는 공칭 속도로
    잇는다. `read_z` 가 없으면 앵커가 (0, 0) 에 그대로 있어 식이 정확히
    `t × press_speed` 가 된다 — **끄면 예전 동작 그대로**라는 뜻이고, 그래서
    켜고 끄는 것이 판정 경로를 두 벌로 만들지 않는다.

    읽기 주기 × 속도가 축 오차의 상한이다. 20Hz · 20mm/s 면 1mm — 지금의
    10~37mm 와 비교할 것.

    Args:
        press_speed_mms: 공칭 하강 속도 [mm/s]. 읽기 사이를 잇는 데 쓴다.
        read_z: 현재 TCP 절대 Z [mm] 를 돌려주는 콜러블. `None` 이면 추정 축.
        read_period_s: Z 읽기 주기 [s].
        max_consecutive_failures: 이만큼 연속 실패하면 추정 축으로 물러선다.
    """

    def __init__(
        self,
        press_speed_mms: float,
        read_z: Optional[Callable[[], Optional[float]]] = None,
        read_period_s: float = DEFAULT_READ_PERIOD_S,
        max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
    ) -> None:
        self.press_speed = float(press_speed_mms)
        self.read_period_s = float(read_period_s)
        self.max_consecutive_failures = int(max_consecutive_failures)

        self._read_z = read_z
        self._start_z: Optional[float] = None
        self._anchor_t = 0.0
        self._anchor_disp = 0.0
        self._last_read_t = 0.0
        self._last_disp = 0.0
        self._fail_streak = 0

        #: 통계 — 로그와 CSV 메타에 남긴다.
        self.read_count = 0
        self.fail_count = 0
        self.gave_up: Optional[str] = None
        self.start_z_abs: Optional[float] = None

    @classmethod
    def from_hz(
        cls,
        press_speed_mms: float,
        read_hz: float,
        read_z: Optional[Callable[[], Optional[float]]] = None,
        **kwargs,
    ) -> "DispTracker":
        """`disp_read_hz` 파라미터로 만든다. **0 이하면 추정 축**(읽지 않는다)."""
        if read_hz is None or read_hz <= 0.0:
            return cls(press_speed_mms, read_z=None, **kwargs)
        return cls(
            press_speed_mms,
            read_z=read_z,
            read_period_s=1.0 / float(read_hz),
            **kwargs,
        )

    @property
    def measuring(self) -> bool:
        """지금 실측 Z 로 축을 잡고 있나."""
        return (
            self._read_z is not None
            and self._start_z is not None
            and self.gave_up is None
        )

    @property
    def source(self) -> str:
        return "measured" if self.measuring else "estimated"

    def start(self, t0: float = 0.0) -> bool:
        """하강 시작점을 잡는다. 실측 축을 쓰게 됐으면 True.

        **`amovel` 직후에 부른다.** 여기서 읽은 Z 가 축의 원점이다 — 원점이
        어긋나면 접촉 변위부터 전부 밀린다.
        """
        self._anchor_t = float(t0)
        self._anchor_disp = 0.0
        self._last_read_t = float(t0)
        self._last_disp = 0.0
        self._fail_streak = 0

        if self._read_z is None:
            return False

        z = self._read_once()
        if z is None:
            self.gave_up = "start_read_failed"
            return False
        self._start_z = z
        self.start_z_abs = z
        return True

    def update(self, cur_t: float) -> float:
        """이번 샘플의 변위 [mm]. 매 루프마다 부른다 (읽기는 주기로 걸러진다)."""
        if self.measuring and (cur_t - self._last_read_t) >= self.read_period_s:
            self._last_read_t = cur_t
            z = self._read_once()
            if z is None:
                self._fail_streak += 1
                if self._fail_streak >= self.max_consecutive_failures:
                    # 앵커는 마지막 성공 지점에 그대로 둔다. 식이 같으므로
                    # 여기서부터는 자연스럽게 추정 축으로 이어진다 — 값이 튀지 않는다.
                    self.gave_up = "read_failed"
            else:
                self._fail_streak = 0
                self._anchor_t = cur_t
                # 아래로 내려갈수록 + 가 되도록 (Z 는 위가 크다)
                self._anchor_disp = self._start_z - z

        disp = self._anchor_disp + (cur_t - self._anchor_t) * self.press_speed

        # **축은 되감기지 않는다.** 지표 창이 disp 로 자르므로 뒤로 가면 같은
        # 구간을 두 번 본다. 걸려서 안 내려가는 동안 읽기 사이에 앞서 나간
        # 만큼(주기 × 속도)은 그대로 두고, 그 위에서만 다시 전진한다.
        if disp < self._last_disp:
            disp = self._last_disp
        self._last_disp = disp
        return disp

    def summary(self) -> Dict[str, object]:
        """로그·CSV 메타용. **어느 축으로 판정했는지가 결과에 남아야 한다.**"""
        return {
            "disp_source": self.source,
            "disp_reads": self.read_count,
            "disp_read_failures": self.fail_count,
            "disp_gave_up": self.gave_up or "",
            "disp_read_period_s": round(self.read_period_s, 4),
        }

    def _read_once(self) -> Optional[float]:
        try:
            z = self._read_z()
        except Exception:
            self.fail_count += 1
            return None
        if z is None:
            self.fail_count += 1
            return None
        self.read_count += 1
        return float(z)
