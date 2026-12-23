#!/usr/bin/env python3
"""이 서버가 **어느 브랜치에서 도는가**.

2026-08-27 에 실제로 났습니다. 마스터 PC 가 `main` 이 아니라
`docs/result-report-p1b2` 를 물고 있었고, 그 상태로 반나절을 갔습니다.
증상이 에러가 아니라 **"화면과 판정만 조용히 예전 것"** 이라 아무도 몰랐습니다
— 웹은 멀쩡히 떴고, 고쳐서 머지한 것이 화면에 안 나타날 뿐이었습니다.

배포 타이머는 제대로 멈춰 섰습니다(`scripts/master-deploy.sh:114`). 다만
저널에만 한 줄 남기는데, **저널을 보는 사람이 없었습니다.**

브랜치를 판 것은 사람이 아니라 마스터 PC 에서 돌던 에이전트 세션이었습니다.
`main` 직접 push 금지를 지키려면 브랜치를 파야 하고, 판 다음 돌아오라는 말이
어디에도 없었습니다. 그래서 **기억이 아니라 화면이 말하게** 합니다.

여기서 하는 일은 읽기 하나뿐입니다. 브랜치를 옮기지도, 고치지도 않습니다.
"""

import pathlib
import subprocess
import time

#: 레포 루트 (backend/app/repo_state.py → ../../..)
REPO = pathlib.Path(__file__).resolve().parents[2]

#: 마스터 PC 가 있어야 하는 브랜치. `docs/team-workflow.md` 와 CLAUDE.md §2.
EXPECTED = "main"

#: 캐시 수명 (초). `git` 을 매 요청 부르지 않는다.
TTL = 10.0

_cache = {"at": 0.0, "branch": None}


def _git(*args):
    """레포에서 git 을 한 번 부른다. 못 부르면 None — **예외를 올리지 않는다.**

    git 이 없거나(도커 이미지) `.git` 이 없는 배포에서도 웹은 떠야 한다.
    브랜치를 모르는 것은 오류가 아니라 정보 부재다.
    """
    try:
        r = subprocess.run(
            ("git", "-C", str(REPO)) + args,
            capture_output=True, text=True, timeout=3, check=False)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    out = r.stdout.strip()
    return out or None


def branch(force=False):
    """현재 브랜치 이름. detached HEAD 면 `"HEAD"`, 모르면 `None`."""
    now = time.monotonic()
    if not force and _cache["branch"] is not None and now - _cache["at"] < TTL:
        return _cache["branch"]
    b = _git("rev-parse", "--abbrev-ref", "HEAD")
    _cache["at"] = now
    _cache["branch"] = b
    return b


def state():
    """`/api/status` 에 실어 보내는 조각.

    `expected` 를 같이 보내는 이유는 **화면이 판단을 복사하지 않게** 하려는
    것이다. 프론트에 `!== "main"` 을 박아두면 기준이 두 벌이 된다.

    브랜치를 모르면(`None`) `ok` 는 `True` 다 — 모른다는 이유로 경고를 띄우면
    도커·CI 처럼 정상적으로 `.git` 이 없는 곳에서 늘 빨간 줄이 뜬다. 늘 뜨는
    경고는 진짜일 때 무시된다.
    """
    b = branch()
    return {"branch": b, "expected": EXPECTED, "ok": b is None or b == EXPECTED}
