"""Inspection process lifecycle orchestration.

This module deliberately has no FastAPI or ROS imports.  HTTP routes translate the
returned outcome into a response, while the injected source and supervisor perform
the actual robot/process work.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable, Protocol


class InspectionSource(Protocol):
    """Small source contract required by the stop lifecycle."""

    latest_state: dict[str, Any]

    def stop(self) -> tuple[bool, str]: ...

    async def publish(self, kind: str, payload: dict[str, Any]) -> None: ...


class InspectionSupervisor(Protocol):
    """Small supervisor contract required by the stop lifecycle."""

    def _alive(self, name: str) -> bool: ...

    def stop(self, name: str) -> tuple[bool, str]: ...


@dataclass(frozen=True)
class LifecycleOutcome:
    """Framework-neutral result returned to the HTTP adapter."""

    status_code: int
    payload: dict[str, Any]


class InspectionLifecycle:
    """Serialize and execute inspection stop transitions.

    Dependencies are getters because FastAPI's lifespan replaces the module-level
    source and mode after import.  Resolving them at command time avoids retaining
    the synthetic startup placeholder after ROS has connected.
    """

    def __init__(
        self,
        *,
        source_getter: Callable[[], InspectionSource],
        mode_getter: Callable[[], str],
        supervisor: InspectionSupervisor,
        busy_check: Callable[[], bool],
    ) -> None:
        self._source_getter = source_getter
        self._mode_getter = mode_getter
        self._supervisor = supervisor
        self._busy_check = busy_check
        self._stop_lock = asyncio.Lock()

    async def stop(self) -> LifecycleOutcome:
        """Stop one inspection without releasing the lock before it is safe.

        A running ROS inspection is stopped in this order:

        1. controller QSTOP through ``source.estop``;
        2. verify that the inspection node belongs to the web supervisor;
        3. stop that node;
        4. publish ``idle`` and release the manual-operation lock.

        Any failure before step 4 is fail-closed and leaves the last inspection
        state untouched.
        """
        async with self._stop_lock:
            source = self._source_getter()
            if source is None or not hasattr(source, "stop"):
                return LifecycleOutcome(503, {"ok": False, "message": "미지원"})

            inspection_busy = self._mode_getter() == "ros" and self._busy_check()
            if inspection_busy:
                if not hasattr(source, "estop"):
                    return LifecycleOutcome(
                        503,
                        {
                            "ok": False,
                            "message": "소프트웨어 안전 정지를 지원하지 않습니다",
                        },
                    )

                ok, message = (await asyncio.to_thread(source.estop)) or (
                    True,
                    "검사 안전 정지",
                )
                if not ok:
                    return LifecycleOutcome(
                        503,
                        {"ok": False, "message": message, "node_stopped": False},
                    )

                if not await asyncio.to_thread(self._supervisor._alive, "node"):
                    return LifecycleOutcome(
                        409,
                        {
                            "ok": False,
                            "node_stopped": False,
                            "message": (
                                f"{message} · 검사 노드가 웹 관리 세션이 아니어서 "
                                "자동 종료하지 못했습니다"
                            ),
                        },
                    )

                node_ok, node_message = await asyncio.to_thread(
                    self._supervisor.stop,
                    "node",
                )
                if not node_ok:
                    return LifecycleOutcome(
                        503,
                        {
                            "ok": False,
                            "node_stopped": False,
                            "message": f"{message} · {node_message}",
                        },
                    )
                message = f"{message} · 검사 노드 종료"
            else:
                ok, message = (await asyncio.to_thread(source.stop)) or (True, "정지")
                if not ok:
                    return LifecycleOutcome(
                        503,
                        {"ok": False, "message": message},
                    )

            previous = getattr(source, "latest_state", {}) or {}
            await source.publish(
                "state",
                {
                    "state": "idle",
                    "index": previous.get("index"),
                    "message": "검사 안전 정지",
                },
            )
            return LifecycleOutcome(
                200,
                {
                    "ok": True,
                    "message": f"{message} · 조작 잠금 해제",
                    "node_stopped": inspection_busy,
                },
            )
