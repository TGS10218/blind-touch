#!/usr/bin/env python3
"""그리퍼 DO 되읽기 판정 — 로봇도 ROS 도 없이.

    cd backend && python3 -m pytest tests/test_gripper_do.py -q

여기서 지키는 것 하나: **극성을 모르면 모른다고 한다.** 두산 srv 문서가
`0 : ON, 1 : OFF` 라고 적고 있는데 우리 코드는 반대로 쓰고 있어서, 어느
쪽이 맞는지 하드웨어 없이는 못 가린다 (app/gripper_do.py 머리말).
로봇 옆에서 정반대를 보여주는 것은 아무것도 안 보여주는 것보다 나쁘다.
"""

from app import gripper_do as g


# ── 극성 설정 읽기 ──────────────────────────────────────────────────

def test_정상적으로_적으면_읽힌다():
    assert g.parse_closed_pattern("1,0") == (1, 0)
    assert g.parse_closed_pattern("0,1") == (0, 1)
    assert g.parse_closed_pattern(" 1 , 0 ") == (1, 0)


def test_안_적으면_None_이다():
    """기본값이다. 이 상태에서는 화면이 '미확정' 으로 뜬다."""
    assert g.parse_closed_pattern("") is None
    assert g.parse_closed_pattern(None if False else "") is None


def test_잘못_적으면_반대로_단정하지_않고_None_이다():
    """오타 하나로 조작자에게 정반대를 보여주면 안 된다."""
    for bad in ("1", "1,0,1", "열림,닫힘", "2,0", "1,7", "", "abc"):
        assert g.parse_closed_pattern(bad) is None, bad


def test_두_값이_같으면_None_이다():
    """그리퍼는 상보 신호로 물린다. 같은 값이면 열림과 구분이 안 된다."""
    assert g.parse_closed_pattern("1,1") is None
    assert g.parse_closed_pattern("0,0") is None


# ── 판정 ────────────────────────────────────────────────────────────

def test_극성을_알면_가른다():
    closed = (1, 0)
    assert g.classify(1, 0, closed) == "closed"
    assert g.classify(0, 1, closed) == "open"


def test_극성이_반대여도_그대로_따른다():
    """설정이 뒤집히면 판정도 뒤집힌다 — 하드코딩된 가정이 없다는 뜻이다."""
    closed = (0, 1)
    assert g.classify(0, 1, closed) == "closed"
    assert g.classify(1, 0, closed) == "open"


def test_극성을_모르면_값이_멀쩡해도_None_이다():
    """이게 이 모듈의 핵심이다. 읽히는데 이름을 못 붙이는 상태."""
    assert g.classify(1, 0, None) is None
    assert g.classify(0, 1, None) is None


def test_두_포트가_같으면_None_이다():
    """동시 ON·동시 OFF 는 정상 상태가 아니다 (배선·전원)."""
    assert g.classify(1, 1, (1, 0)) is None
    assert g.classify(0, 0, (1, 0)) is None


def test_이상한_값이면_None_이다():
    """서비스 실패·필드 불일치로 엉뚱한 값이 올 수 있다."""
    for a, b in ((None, 0), (0, None), (2, 0), (0, -1), ("1", 0)):
        assert g.classify(a, b, (1, 0)) is None, (a, b)


# ── 극성과 무관하게 아는 것 ─────────────────────────────────────────

def test_극성을_몰라도_읽기가_성했는지는_안다():
    """이름은 못 붙여도 **바뀌었다는 사실**은 안다 — 그래서 애니메이션은 돈다."""
    assert g.is_valid_pair(1, 0) is True
    assert g.is_valid_pair(0, 1) is True


def test_상보가_아니면_읽기가_성한_게_아니다():
    assert g.is_valid_pair(1, 1) is False
    assert g.is_valid_pair(0, 0) is False
    assert g.is_valid_pair(None, 0) is False
    assert g.is_valid_pair(5, 0) is False


# ── 화면 문구 ───────────────────────────────────────────────────────

def test_모름이_두_가지로_갈린다():
    """조작자가 할 일이 다르다 — 못 읽는 것은 브링업·배선, 미확정은 설정 한 번."""
    assert g.label("open", True) == "그리퍼 열림"
    assert g.label("closed", True) == "그리퍼 닫힘"

    미확정 = g.label(None, True)      # 읽히는데 극성을 모름
    못읽음 = g.label(None, False)     # 신호 자체가 안 옴
    assert 미확정 != 못읽음
    assert "미확정" in 미확정
    assert 못읽음 == "그리퍼 상태 모름"


# ── 상수 ────────────────────────────────────────────────────────────

def test_포트는_dsr_task_와_같은_두_개다():
    """m0609_picknplace/dsr_task.py 의 grasp/release 가 쓰는 포트다."""
    assert (g.DO_INDEX_A, g.DO_INDEX_B) == (1, 2)


def test_폴링이_개폐보다_촘촘하다():
    """실제 개폐에 ~1초 걸린다. 그보다 성기면 전이를 통째로 놓친다."""
    assert 0 < g.POLL_S <= 1.0
    assert g.STALE_S > g.POLL_S


# ── 어느 값을 쓸 것인가 ─────────────────────────────────────────────
#
# 이게 실습3 증상의 핵심이다. 되읽기가 되는데도 명령값으로 되돌아가면
# 화면이 다시 얼어붙는다.

NOW = 1000.0


def test_되읽기가_신선하면_그걸_쓴다():
    v = g.view((1, 0), NOW, "closed", "open", NOW)
    assert v == {"state": "closed", "source": "measured",
                 "do": [1, 0], "pair_ok": True}


def test_되읽기가_되면_극성을_몰라도_명령값으로_안_돌아간다():
    """제일 중요한 줄이다.

    되읽을 수 있다는 것은 곧 '명령 기준 값은 못 믿는다' 를 아는 상태다 —
    노드가 만진 것을 웹은 못 봤을 수 있다. 여기서 commanded 로 떨어지면
    실습 내내 '닫힘' 이 박혀 있던 그 상태로 돌아간다.
    """
    v = g.view((1, 0), NOW, None, "closed", NOW)
    assert v["source"] == "measured"
    assert v["state"] is None            # 모르면 모른다고
    assert v["pair_ok"] is True          # 그래도 바뀌는 것은 안다


def test_상보가_아니면_pair_ok_가_내려간다():
    v = g.view((1, 1), NOW, None, "closed", NOW)
    assert v["source"] == "measured" and v["pair_ok"] is False


def test_되읽기가_낡으면_명령_기준으로_떨어진다():
    """브링업이 내려가 서비스가 멎은 경우다. 낡은 DO 를 지금 값처럼 쓰면 안 된다."""
    v = g.view((1, 0), NOW, "closed", "open", NOW + g.STALE_S + 1)
    assert v == {"state": "open", "source": "commanded",
                 "do": None, "pair_ok": False}


def test_되읽기가_아예_없으면_명령_기준이다():
    """구버전 dsr_msgs2 에 GetCtrlBoxDigitalOutput 이 없는 경우."""
    v = g.view(None, 0.0, None, "open", NOW)
    assert v == {"state": "open", "source": "commanded",
                 "do": None, "pair_ok": False}


def test_경계에서_아직_신선하다():
    v = g.view((0, 1), NOW, "open", None, NOW + g.STALE_S)
    assert v["source"] == "measured"
