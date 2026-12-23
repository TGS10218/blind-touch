#!/usr/bin/env python3
"""트레이 슬롯 상태 관리 및 다원화 공정 제어 매니저.

순서도 명세서 5.1절 기반의 슬롯 상태 관리 및 불량 분기/양품 보충 로직.
"""

from typing import Any, Dict, List, Optional
from m0609_syringe_inspection import contract


# 슬롯 안전 상태 정의 (바둑판 회피 경로 연산용)
SLOT_STATE_UNINSPECTED = "UNINSPECTED"      #: 미검사 상태 (플런저 미압축 돌출 장애물)
SLOT_STATE_COMPRESSED = "COMPRESSED"        #: 완전 압축 상태 (Z=400mm 통과 안전)
SLOT_STATE_HIGH_OBSTACLE = "HIGH_OBSTACLE"  #: 이물질 등 덜 압축된 돌출 장애물 (충돌 위험)
SLOT_STATE_EMPTY = "EMPTY"                  #: 빈 슬롯 (통과 안전)


class InspectionProcessManager:
    """실린지 검사 셀 공정 및 트레이 슬롯 관리자."""

    def __init__(
        self,
        inspect_tray_size: int = 16,
        good_tray_size: int = 32,
        z_bottom_threshold: float = -125.0,
    ):
        self.inspect_tray_size = inspect_tray_size
        self.good_tray_size = good_tray_size
        self.z_bottom_threshold = z_bottom_threshold

        # 슬롯별 검사 결과 딕셔너리: {slot_idx: {...}}
        self.inspect_results: Dict[int, Dict[str, Any]] = {}

        # 슬롯별 물리적 안전/높이 상태: {slot_idx: SLOT_STATE_...}
        self.slot_states: Dict[int, str] = {
            i: SLOT_STATE_UNINSPECTED for i in range(self.inspect_tray_size)
        }

        # 양품 트레이 취출 인덱스 포인터 (0부터 순차 증가)
        self.good_tray_ptr: int = 0

    def reset(self) -> None:
        """새 검사 사이클 시작 시 검사 결과 및 슬롯 상태 초기화."""
        self.reset_inspection()

    def reset_inspection(self) -> None:
        """새 검사 사이클 시작 시 검사 결과 및 슬롯 상태 초기화."""
        self.inspect_results.clear()
        self.slot_states = {
            i: SLOT_STATE_UNINSPECTED for i in range(self.inspect_tray_size)
        }

    def record_result(
        self,
        slot_idx: int,
        code: int,
        verdict: str,
        stop_z: Optional[float],
        break_loose_n: float = 0.0,
        glide_mean_n: float = 0.0,
        ripple_pp_n: float = 0.0,
        message: str = "",
    ) -> Dict[str, Any]:
        """슬롯 검사 판정 결과 기록 (인터록: 정상 바닥 미도달 시 Code 3 강제 분류).

        `stop_z=None` 은 **측정 실패**다. 인터록은 그것을 정상으로 보지 않는다.
        """
        # 정지 Z 를 못 쟀으면 바닥 도달을 확인할 수 없다 — 정상으로 통과시키지 않는다
        if stop_z is None:
            if code == contract.CODE_OK:
                code = contract.CODE_DISCARD_FOREIGN
                verdict = contract.CODE_NAMES[contract.CODE_DISCARD_FOREIGN]
                message = "정지 Z 측정 실패 -> 바닥 도달 미확인, 이물질 결함으로 폐기"
        # 정상 바닥 깊이보다 높게 멈추었으면(조기 정지), 이물질 결함(Code 3)으로 강제 판정
        elif stop_z > self.z_bottom_threshold and code == contract.CODE_OK:
            code = contract.CODE_DISCARD_FOREIGN
            verdict = contract.CODE_NAMES[contract.CODE_DISCARD_FOREIGN]
            message = f"조기 정지 감지 (stop_z={stop_z:.2f}mm > {self.z_bottom_threshold:.2f}mm) -> 이물질 결함 폐기"

        # 목적지 결정
        # 빈 슬롯(Code 5)은 **보낼 것이 없다.** 박스 이름을 넣으면 화면과 이력에
        # "배출됐다" 로 남고, 배출 목록에 들어가면 허공을 집으러 내려간다.
        if contract.is_empty(code):
            destination = contract.DEST_NONE
        elif contract.is_ok(code):
            destination = "inspect_tray"
        elif contract.is_recycle(code):
            destination = "recycle_box"
        else:
            destination = "discard_box"

        res = {
            "slot_idx": int(slot_idx),
            "code": int(code),
            "verdict": str(verdict),
            "stop_z": None if stop_z is None else round(float(stop_z), 3),
            "break_loose_n": round(float(break_loose_n), 3),
            "glide_mean_n": round(float(glide_mean_n), 3),
            "ripple_pp_n": round(float(ripple_pp_n), 3),
            "destination": destination,
            "message": message or contract.CODE_DESCRIPTIONS.get(code, ""),
        }
        self.inspect_results[slot_idx] = res

        # 물리적 슬롯 안전 상태 갱신
        # 못 쟀으면 높이를 모른다 — 안전한 쪽(장애물 있음)으로 둔다
        is_high = (
            stop_z is None
            or stop_z > self.z_bottom_threshold
            or code == contract.CODE_DISCARD_FOREIGN
        )
        if contract.is_empty(code):
            # 부재는 배출을 기다리지 않는다. 바로 보충 대상(EMPTY)이다 —
            # 이 슬롯은 이미 비어 있으므로 3단계가 그대로 채우면 된다.
            self.slot_states[slot_idx] = SLOT_STATE_EMPTY
        elif is_high:
            self.slot_states[slot_idx] = SLOT_STATE_HIGH_OBSTACLE
        else:
            self.slot_states[slot_idx] = SLOT_STATE_COMPRESSED

        return res

    def record_inspection(
        self,
        slot_idx: int,
        code: int,
        desc: str,
        metrics: Optional[Dict[str, Any]] = None,
        stop_z: float = 0.0,
    ) -> Dict[str, Any]:
        """InspectionNode 인터페이스 호환 기록 함수.

        `metrics` 는 판정이 실제로 본 지표다. 예전에는 전체 최대힘·평균힘을
        받아 `break_loose_n` / `glide_mean_n` 으로 이름만 바꿔 넣었다.
        """
        met = metrics or {}
        return self.record_result(
            slot_idx=slot_idx,
            code=code,
            verdict=desc,
            stop_z=stop_z,
            break_loose_n=float(met.get("break_loose_n", 0.0)),
            glide_mean_n=float(met.get("glide_mean_n", 0.0)),
            ripple_pp_n=float(met.get("ripple_pp_n", 0.0)),
        )

    def get_destination_for_code(self, code: int) -> str:
        """결함 코드에 따른 배출 대상 박스 반환."""
        if contract.is_empty(code):
            return contract.DEST_NONE
        if contract.is_ok(code):
            return "inspect_tray"
        elif contract.is_recycle(code):
            return "recycle_box"
        else:
            return "discard_box"

    def get_slot_safety_state(self, slot_idx: int) -> str:
        """슬롯의 물리적 안전 상태 반환 (UNINSPECTED, COMPRESSED, HIGH_OBSTACLE, EMPTY)."""
        return self.slot_states.get(slot_idx, SLOT_STATE_UNINSPECTED)

    def get_all_slot_states(self) -> Dict[int, str]:
        """모든 슬롯의 안전 상태 딕셔너리 반환."""
        return dict(self.slot_states)

    def get_defect_slots(self) -> List[int]:
        """전체 불량 슬롯 목록 (Code 1, 2, 3, 4)."""
        return self.get_all_ng_slots()

    def get_empty_slots(self) -> List[int]:
        """배출되어 비어있는 슬롯 목록."""
        return sorted([
            idx for idx, state in self.slot_states.items()
            if state == SLOT_STATE_EMPTY
        ])

    def mark_slot_empty(self, slot_idx: int) -> None:
        """슬롯 배출 완료 후 EMPTY 상태로 마킹."""
        self.slot_states[slot_idx] = SLOT_STATE_EMPTY

    def replenish_slot(self, target_slot: int, good_slot: int) -> None:
        """슬롯 양품 보충 완료 기록 및 COMPRESSED 상태로 갱신."""
        self.slot_states[target_slot] = SLOT_STATE_COMPRESSED
        if target_slot in self.inspect_results:
            self.inspect_results[target_slot]["code"] = contract.CODE_OK
            self.inspect_results[target_slot]["verdict"] = "정상 (보충 완료)"

    def allocate_good_syringe(self) -> Optional[int]:
        """다음 양품 슬롯 할당 (재고 없으면 None)."""
        try:
            return self.pop_next_good_slot()
        except IndexError:
            return None

    def get_recycle_slots(self) -> List[int]:
        """재활용(Recycle) 대상 슬롯 목록 (Code 1, 2)."""
        return sorted([
            idx for idx, data in self.inspect_results.items()
            if contract.is_recycle(data["code"])
        ])

    def get_discard_slots(self) -> List[int]:
        """완전 폐기(Discard) 대상 슬롯 목록 (Code 3, 4)."""
        return sorted([
            idx for idx, data in self.inspect_results.items()
            if contract.is_discard(data["code"])
        ])

    def get_all_ng_slots(self) -> List[int]:
        """전체 불량 슬롯 목록 (Code 1, 2, 3, 4)."""
        return sorted([
            idx for idx, data in self.inspect_results.items()
            if contract.is_ng(data["code"])
        ])

    def get_ok_slots(self) -> List[int]:
        """양품 슬롯 목록 (Code 0)."""
        return sorted([
            idx for idx, data in self.inspect_results.items()
            if contract.is_ok(data["code"])
        ])

    def is_good_tray_available(self, required_count: int) -> bool:
        """양품 트레이에 보충할 수량이 남아있는지 검증."""
        return (self.good_tray_ptr + required_count) <= self.good_tray_size

    def pop_next_good_slot(self) -> int:
        """다음 양품 슬롯 인덱스를 가져오고 포인터를 1 증가."""
        if self.good_tray_ptr >= self.good_tray_size:
            raise IndexError("양품 트레이의 재고가 모두 소진되었습니다.")
        current = self.good_tray_ptr
        self.good_tray_ptr += 1
        return current

    def get_summary(self) -> Dict[str, Any]:
        """현재 공정 결과 요약 반환."""
        total = len(self.inspect_results)
        ok_count = len(self.get_ok_slots())
        recycle_count = len(self.get_recycle_slots())
        discard_count = len(self.get_discard_slots())
        ng_count = len(self.get_all_ng_slots())

        return {
            "total_inspected": total,
            "ok_count": ok_count,
            "ng_count": ng_count,
            "recycle_count": recycle_count,
            "discard_count": discard_count,
            "good_tray_used": self.good_tray_ptr,
            "good_tray_remaining": self.good_tray_size - self.good_tray_ptr,
        }
