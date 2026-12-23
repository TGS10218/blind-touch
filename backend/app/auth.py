#!/usr/bin/env python3
"""제어 API 운영자 인증.

**조회는 열려 있고, 로봇을 움직이는 것만 잠근다.** tailnet 안이라 해도
같은 tailnet 의 다른 사람이나, 조원이 열어둔 악성 페이지가 브라우저에서
`POST /api/proc/bringup/start` 를 날리면 실기 기동 요청이 서버까지 닿는다.
`confirm` 은 클라이언트가 보낸 값이라 이걸 막지 못한다 — 보내면 그만이다.

토큰은 `backend/.env` 의 `WEB_OPERATOR_TOKEN` 하나이고, 프론트는 그 값을
`X-Operator-Token` 헤더로 싣는다.

**기본은 꺼져 있다(`WEB_OPERATOR_AUTH_ENABLED`).** 이 셀은 실습실 강연에서만
쓰고 관객·조원이 같은 자리에 있으므로, 사용자 인증까지 요구할 이유가 없다는
팀 판단이다. 꺼져 있는 동안 `check()` 는 그냥 통과한다.

켜면 그때부터 fail-closed 다 — 토큰이 설정돼 있지 않으면 제어 API 를 503 으로
닫는다. "켜자고 해놓고 토큰이 없어 조용히 무인증" 이 제일 나쁜 상태라서다.
그래서 `/api/operator-auth` 는 토큰이 없으면 켜는 것 자체를 409 로 막는다.

**끄는 스위치 자신도 잠겨 있다.** 켜 둔 상태에서 아무나 토큰 없이 끌 수
있으면 인증 전체가 우회된다 (`main.py` 의 `/api/operator-auth` POST).

꺼진 상태에서 열려 있는 것:
    같은 tailnet 의 다른 사람, 그리고 조원이 열어둔 페이지의 JS 가
    `POST /api/proc/bringup/start` 를 날리면 실기 기동 요청이 서버까지 닿는다.
    `confirm` 은 클라이언트가 보낸 값이라 이걸 막지 못한다 — 보내면 그만이다.
    외부에 열거나 발표 리허설을 할 때는 켜는 것을 전제로 만들어 뒀다.
"""

import hmac
import os

#: 프론트가 싣는 헤더 이름. app.js 의 postJSON() 과 같아야 한다.
HEADER = "X-Operator-Token"

#: .env 키 이름.
ENV_KEY = "WEB_OPERATOR_TOKEN"
ENABLED_KEY = "WEB_OPERATOR_AUTH_ENABLED"

#: 너무 짧은 토큰은 tailnet 안에서도 금방 맞춰진다. .env 를 만든 사람이
#: `1234` 같은 값을 넣고 안심하지 않도록 기동 때 경고한다.
MIN_LEN = 16

_enabled_override = None

_TRUE = {"1", "true", "yes", "on", "enabled"}


class OperatorAuthError(Exception):
    """제어 API 인증 실패. main.py 가 핸들러에서 JSON 으로 바꾼다.

    status 401 = 토큰이 없거나 틀림, 503 = 서버에 토큰이 설정되지 않음.
    kind 는 프론트가 "다시 물어볼지 / 관리자에게 알릴지" 를 가르는 값이다.
    """

    def __init__(self, status, kind, message):
        super().__init__(message)
        self.status = status
        self.kind = kind
        self.message = message


def configured_token():
    """.env 에 설정된 토큰. 없으면 빈 문자열.

    import 시점이 아니라 부를 때마다 읽는다 — `--reload` 로 도는 개발 중에
    .env 만 고치고 확인할 수 있어야 한다.
    """
    return (os.getenv(ENV_KEY) or "").strip()


def _bool_env(name, default=False):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in _TRUE


def env_enabled():
    """환경 기본값. 현재 팀 운영은 내부망 실습이므로 기본은 꺼둔다."""
    return _bool_env(ENABLED_KEY, default=False)


def enabled():
    """현재 인증 강제 여부. 설정 화면 토글이 있으면 그것이 우선한다."""
    if _enabled_override is not None:
        return _enabled_override
    return env_enabled()


def set_enabled(flag):
    global _enabled_override
    _enabled_override = bool(flag)
    return enabled()


def status():
    token = configured_token()
    return {
        "enabled": enabled(),
        "configured": bool(token),
        "env_default": env_enabled(),
        "header": HEADER,
        "env_key": ENV_KEY,
        "enabled_key": ENABLED_KEY,
    }


def startup_warning():
    """기동 로그에 남길 경고. 문제 없으면 None."""
    if not enabled():
        return (f"{ENABLED_KEY}=0 — 운영자 토큰 강제가 꺼져 있습니다. "
                "팀 내부 실습용 모드로 제어 API 를 엽니다")
    token = configured_token()
    if not token:
        return (f"{ENV_KEY} 미설정 — 제어 API 가 전부 503 으로 닫혀 있습니다. "
                f"backend/.env 에 `{ENV_KEY}=$(openssl rand -hex 16)` 를 넣으세요")
    if len(token) < MIN_LEN:
        return (f"{ENV_KEY} 가 {len(token)}자로 짧습니다 — {MIN_LEN}자 이상 권장 "
                f"(`openssl rand -hex 16`)")
    return None


def check(header_value):
    """헤더 값을 검사한다. 통과하면 None 을 돌려주고, 아니면 예외를 던진다."""
    if not enabled():
        return None
    want = configured_token()
    if not want:
        raise OperatorAuthError(
            503, "unconfigured",
            f"서버에 운영자 토큰이 설정되지 않았습니다 (backend/.env 의 {ENV_KEY})")
    got = (header_value or "").strip()
    if not got:
        raise OperatorAuthError(401, "required", "운영자 토큰이 필요합니다")
    # 길이가 다르면 compare_digest 가 그 자체로 정보를 흘리지는 않지만,
    # 애초에 같은 길이일 때만 비교하도록 두는 편이 읽기 쉽다.
    if not hmac.compare_digest(got, want):
        raise OperatorAuthError(401, "required", "운영자 토큰이 맞지 않습니다")
    return None
