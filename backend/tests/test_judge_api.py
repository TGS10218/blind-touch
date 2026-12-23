#!/usr/bin/env python3
"""독립 판정 API 회귀 테스트."""

import asyncio
import pathlib
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import app.main as main  # noqa: E402
from app import node_contract  # noqa: E402


def _samples(force=3.0, count=20):
    return [[i * 0.01, i, force] for i in range(count)]


def test_judge_응답_계약(monkeypatch):
    monkeypatch.setattr(node_contract, "evaluate", lambda samples, stop_z: {
        "code": 0,
        "verdict": "ok",
        "severity": "ok",
        "stop_z": stop_z,
        "break_loose_n": 4.2,
        "glide_mean_n": 3.1,
        "ripple_pp_n": 0.4,
        "max_force_n": 5.0,
        "final_disp_mm": 19.0,
        "sample_count": len(samples),
        "message": "전 구간 정상 (양품)",
        "reasons": ["전 구간 정상 (양품)"],
    })
    out = asyncio.run(main.judge({"samples": _samples(), "stop_z": -130}))
    assert out["ok"] is True
    assert out["bucket"] == "ok"
    assert out["code"] == 0
    assert out["verdict"] == "ok"
    assert out["metrics"]["sample_count"] == 20


@pytest.mark.parametrize("payload", [
    {},
    {"samples": [], "stop_z": -130},
    {"samples": [[0, 0, 1]] * 5},
    {"samples": [[0, 0]] * 5, "stop_z": -130},
    {"samples": [[0, 0, float("nan")]] * 5, "stop_z": -130},
    {"samples": [[0, 0, 1]] * 5, "stop_z": float("inf")},
])
def test_judge_잘못된_입력은_422(payload):
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.judge(payload))
    assert exc.value.status_code == 422


def test_judge_판정엔진_없으면_503(monkeypatch):
    monkeypatch.setattr(node_contract, "evaluate", lambda samples, stop_z: None)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.judge({"samples": _samples(), "stop_z": -130}))
    assert exc.value.status_code == 503
