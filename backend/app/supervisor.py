#!/usr/bin/env python3
"""브링업·검사 노드를 웹에서 켜고 끄는 tmux 슈퍼바이저.

왜 tmux 인가
------------
백엔드의 자식 프로세스로 띄우면 안 된다. `run_web.sh` 가 `--reload` 로 돌아서
코드를 저장할 때마다 백엔드가 재시작되고, 그때마다 브링업이 같이 죽는다.
로봇이 움직이는 중이면 위험하다.

tmux 세션은 백엔드와 수명이 분리되어 있고, 현장에서 `tmux attach -t insp-bringup`
으로 웹이 보는 것과 똑같은 화면을 볼 수 있다. 지금 팀이 손으로 하는 방식
(remote-access.md 4-2) 을 그대로 자동화하는 것이라 웹이 죽어도 손 절차로
언제든 돌아갈 수 있다.

동작 방식
---------
세션을 만들 때 명령을 바로 넘기지 않고, 빈 셸을 띄운 뒤

    1. pipe-pane 으로 판 출력을 로그 파일에 흘리고
    2. send-keys 로 명령을 넣는다

이 순서라야 소싱 메시지부터 로그가 전부 남는다. 명령 끝에 `exit` 를 붙여
프로세스가 끝나면 세션도 사라지게 한다 — "세션이 있다 = 돌고 있다" 가 성립한다.

준비 상태는 프로세스 생존만으로는 모자란다. 브링업이 떠 있어도 컨트롤러에
못 붙었을 수 있다. 그래서 로그에서 remote-access.md 의 성공 마커
("Connected to DRCF" 등) 를 찾아 단계(phase)로 보여준다.

메타(누가·언제·무슨 모드로 켰는지)는 JSON 파일로 남긴다. `--reload` 재시작에도
tmux 세션은 살아 있으므로, 메모리에 두면 재시작 후 "누가 켰는지" 를 잃는다.
"""

import json
import os
import pathlib
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time

#: 세션 이름 접두사. 손으로 붙을 때: tmux attach -t insp-bringup
SESSION_PREFIX = "insp"

#: 로그 한 번에 읽는 상한. 브라우저에 수 MB 를 밀어넣지 않기 위해.
LOG_CHUNK = 64 * 1024

#: 브링업 로그에서 찾는 성공 마커 (remote-access.md 4-1 의 판정 기준과 동일)
BRINGUP_PHASES = (
    ("ready", "Configured and activated dsr_controller2"),
    ("authority", "INITIAL AUTHORITY GRANTED"),
    ("connected", "Connected to DRCF"),
)

_REPO = pathlib.Path(__file__).resolve().parents[2]

#: CSI/OSC 이스케이프와 그 잔해. pane 을 거친 출력에는 반드시 섞여 있다.
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[@-_]|\r")

#: supervisor 가 로그에 직접 쓰는 줄의 표시. 프로그램 출력이 아니다.
#:
#: **_phase() 는 이 줄들을 빼고 마커를 찾는다.** 이 줄에는 조작자가 입력한
#: 이름이 섞여 들어가는데, 그대로 두면 조작자 이름에 "Connected to DRCF" 를
#: 넣어 브링업이 준비된 것처럼 보이게 만들 수 있다. 준비 완료는 사람이
#: "컨트롤러에 붙었다" 고 판단하는 근거라, 그게 거짓이면 위험하다.
_OWN_LINE = "=== "

#: 조작자 이름 상한. 로그와 meta JSON 에 그대로 들어가므로 길이를 자른다.
OPERATOR_MAX = 40

#: 이름에서 지우는 것 — 개행·탭·기타 제어문자. 개행이 들어가면 로그가
#: 여러 줄로 쪼개져 위 _OWN_LINE 필터를 빠져나간다.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SPACE = re.compile(r"\s+")


def clean_operator(raw):
    """조작자 이름을 로그·meta 에 넣어도 되는 형태로 만든다."""
    return _CONTROL.sub(" ", str(raw or "")).strip()[:OPERATOR_MAX]


def _default_programs():
    """프로그램 정의. 명령은 시작 시점에 조립한다 — .env 를 반영하기 위해.

    소싱 경로는 마스터 PC 기준이 기본값이고 .env 로 바꿀 수 있다
    (remote-access.md §7 의 두 워크스페이스 구성).
    """
    ws_dsr = os.environ.get(
        "WS_DSR_SETUP", "~/ws_cobot_pjt/ws_dsr/install/setup.bash")
    ws_cobot1 = os.environ.get(
        "WS_COBOT1_SETUP", str(_REPO / "ws_cobot1" / "install" / "setup.bash"))
    host = os.environ.get("ROBOT_HOST", "192.168.1.100")
    model = os.environ.get("ROBOT_MODEL", "m0609")

    def bringup_cmd(mode, params=None):
        h = host if mode == "real" else "127.0.0.1"
        return [
            f"source {ws_dsr}",
            f"ros2 launch m0609_rg2_bringup bringup.launch.py "
            f"mode:={mode} host:={h} model:={model}",
        ]

    def node_cmd(mode, params=None):
        # 2026-08-25 판정 통일 — m0609_syringe_inspection 으로 간다.
        # run 이 아니라 launch 인 이유: 검사 노드와 판정 노드가 한 쌍이고
        # (inspection.launch.py), 파라미터도 config/inspection_params.yaml 에서
        # 같이 실린다. run 으로 띄우면 판정 노드가 빠진 채 돌아간다.
        return [
            f"source {ws_dsr}",
            f"source {ws_cobot1}",
            "ros2 launch m0609_syringe_inspection inspection.launch.py",
        ]

    def practice_cmd(exe):
        # 속도 프롬프트는 -p speed:= 로 건너뛴다 (dsr_task.ask_speed_percent).
        # 웹에서 띄우는 것은 항상 낮은 속도로 시작한다.
        return lambda mode, params=None: [
            f"source {ws_dsr}",
            f"source {ws_cobot1}",
            f"ros2 run m0609_picknplace {exe} --ros-args "
            f"-p speed:={int((params or {}).get('speed', 20))}",
        ]

    practices = {
        f"practice{i}": {
            "title": title, "cmd": practice_cmd(exe), "modes": (), "phases": (),
        }
        for i, (title, exe) in enumerate([
            ("실습 1 — picknplace (절대좌표)", "picknplace"),
            ("실습 2 — picknplace_rel (상대좌표)", "picknplace_rel"),
            ("실습 3 — picknplace_round", "picknplace_round"),
        ], start=1)
    }

    return {
        **practices,
        "bringup": {
            "title": "브링업 (m0609_rg2_bringup)",
            "cmd": bringup_cmd,
            "modes": ("virtual", "real"),
            "phases": BRINGUP_PHASES,
        },
        "node": {
            "title": "검사 노드 (m0609_syringe_inspection)",
            "cmd": node_cmd,
            "modes": (),           # 모드 없음. 브링업의 모드를 따라간다
            "phases": (),
        },
    }


#: cmd 줄에서 파이썬 진입점을 뽑는다 (`inspection.launch.py`, `bringup.launch.py`).
#: `.launch.py` 를 먼저 본다 — `[\w.-]+` 가 점을 먹어서 순서를 안 두면
#: `launch.py` 만 잘려 나온다.
_ENTRY_RE = re.compile(r"[\w-]+\.launch\.py|[\w.-]+\.py")

#: `.py` 가 없는 경우 — `ros2 run <pkg> <exe>` 는 실행파일 이름만 준다
#: (실습 셋이 그렇다. entry_points 로 등록된 이름이라 파일명이 안 보인다).
#: 파일명을 setup.py 에서 되짚어 지어내지 않고 **있는 그대로** 그 이름을 쓴다.
_RUN_RE = re.compile(r"ros2\s+run\s+[\w-]+\s+([\w-]+)")


class Supervisor:
    def __init__(self, log_dir=None, programs=None,
                 link_poll=2.0, link_fails=5):
        # 반드시 절대 경로로. pipe-pane 의 cat 과 세션 안의 exec bash 는
        # 백엔드가 아니라 tmux 서버의 cwd 에서 돈다 — 서버가 이미 다른 곳에서
        # 떠 있으면 (마스터 PC 에서 실제 발생) 상대 경로는 엉뚱한 곳을 가리킨다.
        self.log_dir = pathlib.Path(
            log_dir or os.environ.get("PROC_LOG_DIR", "./data/proc")).resolve()
        self.programs = programs if programs is not None else _default_programs()

        # 링크 워치독 — "준비 완료" 는 기동 시점 로그 마커라, 그 뒤에 랜선이
        # 빠져도 아무도 모른다 (실제 발생). real 브링업이 도는 동안 컨트롤러에
        # 핑을 보내고, 연속 실패하면 브링업을 자동 정지하고 사유를 남긴다.
        self.link = {"state": "idle", "fails": 0}
        self._link_poll, self._link_fails = link_poll, link_fails
        if "bringup" in self.programs and self.available():
            threading.Thread(target=self._watchdog, daemon=True).start()

    # ── tmux 호출 ────────────────────────────────────────────────────
    _has_tmux = None

    @classmethod
    def available(cls):
        # status() 가 프로그램마다 불러서 which 가 호출당 여러 번 돌았다.
        # tmux 가 도중에 설치/삭제될 일은 없으니 한 번만 잰다.
        if cls._has_tmux is None:
            cls._has_tmux = shutil.which("tmux") is not None
        return cls._has_tmux

    @staticmethod
    def _tmux(*args, check=False):
        return subprocess.run(("tmux",) + args, capture_output=True,
                              text=True, timeout=5, check=check)

    def _session(self, name):
        return f"{SESSION_PREFIX}-{name}"

    def _alive(self, name):
        # '=' 를 붙여 정확 일치로 찾는다. tmux 의 -t 는 기본이 접두사 매칭이라
        # insp-bringup 을 찾다가 insp-bringup2 에 걸릴 수 있다.
        return self._tmux("has-session", "-t", "=" + self._session(name)).returncode == 0

    def _live_sessions(self):
        """살아 있는 세션 이름 집합. **한 번의 tmux 호출로 전부 본다.**

        예전에는 status() 가 프로그램마다 has-session 을 따로 불러서, 호출
        하나에 프로세스가 5개씩 떴다 (2초 폴링이면 시간당 9,000개).
        list-sessions 한 번이면 같은 답을 내고 5배 이상 빠르다.
        """
        r = self._tmux("list-sessions", "-F", "#{session_name}")
        if r.returncode != 0:          # 세션이 하나도 없으면 tmux 가 1 을 낸다
            return set()
        return set(r.stdout.split())

    # ── 파일 경로 ────────────────────────────────────────────────────
    def _log_path(self, name):
        return self.log_dir / f"{name}.log"

    def _meta_path(self, name):
        return self.log_dir / f"{name}.meta.json"

    def _meta(self, name):
        try:
            return json.loads(self._meta_path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def external_real(self):
        """웹이 띄운 세션 밖에서 실기 연결 흔적이 보이면 경고 정보를 돌려준다.

        주 대상은 SSH 로 직접 `ros2 launch ... mode:=real` 을 올린 경우다.
        웹이 모르는 실기 연결이 있는 상태에서 virtual 화면만 보고 조작하면
        가장 위험하므로, 그 경우를 차단·경고하는 용도다.
        """
        host = os.environ.get("ROBOT_HOST", "192.168.1.100")
        try:
            r = subprocess.run(
                ("ps", "-eo", "pid=,args="),
                capture_output=True, text=True, timeout=3, check=False)
        except Exception:
            return {"active": False, "count": 0, "lines": []}
        if r.returncode != 0:
            return {"active": False, "count": 0, "lines": []}

        hits = []
        for raw in r.stdout.splitlines():
            line = _SPACE.sub(" ", raw.strip())
            if not line:
                continue
            if "ros2 launch" not in line:
                continue
            if "m0609_rg2_bringup" in line and (
                "mode:=real" in line or f"host:={host}" in line):
                hits.append(line)
                continue
            if "m0609_syringe_inspection" in line and (
                "dry_run:=false" in line or "robot_id:=dsr01" in line):
                hits.append(line)

        if not hits:
            return {"active": False, "count": 0, "lines": []}

        managed = self._alive("bringup")
        # 웹 관리 브링업이 없는데 실기 흔적이 있으면 외부 연결로 본다.
        # 웹 관리 브링업이 있어도 같은 패턴이 2개 이상이면 외부 세션이 하나 더
        # 붙은 것으로 의심한다.
        suspicious = (not managed) or len(hits) > 1
        return {
            "active": suspicious,
            "count": len(hits),
            "lines": hits[:6],
            "managed": managed,
            "host": host,
        }

    # ── 조회 ─────────────────────────────────────────────────────────
    def _phase(self, name, alive):
        """로그 꼬리에서 성공 마커를 찾아 단계를 정한다."""
        if not alive:
            return "stopped"
        markers = self.programs[name].get("phases", ())
        if not markers:
            return "running"
        try:
            with open(self._log_path(name), "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - LOG_CHUNK))
                tail = f.read().decode("utf-8", "replace")
        except OSError:
            return "starting"
        # 이번 기동 이후만 본다. 지난 기동의 마커에 속지 않도록.
        head = f"=== start {name} "
        idx = tail.rfind(head)
        if idx >= 0:
            tail = tail[idx:]
        # supervisor 가 쓴 줄은 빼고 본다 (_OWN_LINE 주석 참고). ANSI 를 먼저
        # 걷어내야 pane 을 거친 줄도 같은 기준으로 걸러진다.
        body = "\n".join(ln for ln in _ANSI.sub("", tail).split("\n")
                         if not ln.startswith(_OWN_LINE))
        for phase, marker in markers:
            if marker in body:
                return phase
        return "starting"

    def _entry(self, prog):
        """이 프로그램이 실행하는 파이썬 진입점 파일명. 못 뽑으면 None.

        cmd 는 (mode, params) 를 받는 순수 함수라 불러도 부작용이 없다. 그래도
        모드 목록이 비거나 시그니처가 달라질 수 있어 통째로 감싼다 — 여기서
        죽으면 운전 패널 전체가 안 뜬다.
        """
        try:
            modes = tuple(prog.get("modes") or ()) or (None,)
            lines = [str(x) for x in prog["cmd"](modes[0], None)]
            for line in lines:
                m = _ENTRY_RE.search(line)
                if m:
                    return m.group(0)
            for line in lines:
                m = _RUN_RE.search(line)
                if m:
                    return m.group(1)
        except Exception:
            return None
        return None

    def status(self):
        have = self.available()
        live = self._live_sessions() if have else set()
        out = {"tmux": have, "programs": {}, "link": dict(self.link),
               "external_real": self.external_real()}
        for name, prog in self.programs.items():
            alive = self._session(name) in live
            meta = self._meta(name)
            out["programs"][name] = {
                "title": prog["title"],
                # 화면 아래 디버그 한 줄이 쓴다. cmd 를 통째로 주지 않는 이유:
                # 절대 경로와 임시 파라미터 파일까지 들어 있어 한 줄에 안 들어간다
                # (운전 패널 로그에 그 전문이 이미 있다).
                "entry": self._entry(prog),
                "modes": list(prog.get("modes", ())),
                "running": alive,
                "phase": self._phase(name, alive),
                "mode": meta.get("mode"),
                "operator": meta.get("operator"),
                "started_at": meta.get("started_at"),
                "params": meta.get("params"),
                "auto_stopped": None if alive else meta.get("auto_stopped"),
                "auto_stopped_at": None if alive else meta.get("auto_stopped_at"),
                "attach": f"tmux attach -t {self._session(name)}",
            }
        return out

    # ── 링크 워치독 ──────────────────────────────────────────────────
    def _watchdog(self):
        fails = 0
        while True:
            time.sleep(self._link_poll)
            try:
                if not self._alive("bringup"):
                    fails = 0
                    self.link.update(state="idle", fails=0)
                    continue
                if self._meta("bringup").get("mode") != "real":
                    fails = 0
                    self.link.update(state="virtual", fails=0)
                    continue
                # 오탐이 브링업을 죽이면 감시가 없느니만 못하다 (실기에서
                # 실제 발생). 두 방법 중 하나만 성공해도 정상으로 본다:
                #   1) ping — 마스터 PC 에서 검증된 진단법 (remote-access.md §8)
                #   2) TCP 80 — ping 이 없는 환경(테스트 컨테이너)용
                host = os.environ.get("ROBOT_HOST", "192.168.1.100")
                ok = False
                if shutil.which("ping"):
                    ok = subprocess.run(
                        ("ping", "-c", "1", "-W", "1", host),
                        capture_output=True, timeout=3).returncode == 0
                if not ok:
                    try:
                        with socket.create_connection((host, 80), timeout=1.5):
                            ok = True
                    except OSError:
                        pass
                if ok:
                    fails = 0
                    self.link.update(state="ok", fails=0)
                    continue
                fails += 1
                self.link.update(state="lost" if fails >= self._link_fails
                                 else "flaky", fails=fails)
                if fails == self._link_fails:
                    reason = (f"로봇({host}) 연결 확인 {fails}회 연속 실패 — "
                              "이더넷·컨트롤러 전원을 확인하세요")
                    with open(self._log_path("bringup"), "a",
                              encoding="utf-8") as f:
                        f.write(f"\n=== watchdog: {reason} → 브링업 자동 정지 "
                                f"ts={time.strftime('%H:%M:%S')} ===\n")
                    self.stop("bringup")
                    # 로봇 없이 모션 프로그램만 살아 있으면 안 된다
                    for pname in self.programs:
                        if pname.startswith("practice") and self._alive(pname):
                            self.stop(pname)
                    meta = self._meta("bringup")
                    meta["auto_stopped"] = "로봇 연결 끊김 — 자동 정지"
                    meta["auto_stopped_at"] = time.time()
                    self._meta_path("bringup").write_text(
                        json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass          # 감시는 절대 죽지 않는다

    # ── 시작 · 정지 ──────────────────────────────────────────────────
    def start(self, name, mode=None, operator=None, params=None):
        prog = self.programs.get(name)
        if prog is None:
            return False, f"{name}: 모르는 프로그램입니다"
        if not self.available():
            return False, "tmux 가 없습니다 (sudo apt install tmux)"
        if self._alive(name):
            return False, f"{prog['title']} 이(가) 이미 실행 중입니다"
        # 로그·meta 에 그대로 들어가는 값이라 여기서 한 번 정리한다.
        operator = clean_operator(operator)

        modes = prog.get("modes", ())
        if modes:
            if mode not in modes:
                return False, f"mode 는 {' / '.join(modes)} 중 하나여야 합니다"
            #: 실기는 실제 로봇이 움직인다. 로그에 누가 켰는지 남지 않으면
            #: 사고가 났을 때 아무것도 추적할 수 없다 (remote-access.md §6).
            if mode == "real" and not operator:
                return False, "실기(real) 기동에는 조작자 이름이 필요합니다"

        self.log_dir.mkdir(parents=True, exist_ok=True)
        sess, log = self._session(name), self._log_path(name)
        started = time.time()
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"\n=== start {name} mode={mode or '-'} "
                    f"operator={operator or '-'} "
                    f"ts={time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(started))} ===\n")

        # 명령은 스크립트 파일로 만들어 실행한다. send-keys 에 명령을 직접 넣으면
        # tmux 가 문자열 안의 ';' 를 자기 명령 구분자로 파싱해버린다.
        lines = ["#!/usr/bin/env bash",
                 "# supervisor 가 시작할 때마다 새로 쓰는 파일. 손으로 고치지 마세요."]
        # 브링업·노드·백엔드 브리지가 같은 도메인이어야 서로 보인다 (ROS-07).
        # 조작자의 셸 기본값이 아니라 백엔드의 값을 명시적으로 심는다.
        domain = os.environ.get("ROS_DOMAIN_ID")
        if domain:
            lines.append(f"export ROS_DOMAIN_ID={shlex.quote(domain)}")
        for cmd in prog["cmd"](mode, params):
            lines += ["echo " + shlex.quote(f"[supervisor] $ {cmd}"), cmd]
        script = self.log_dir / f"{name}.sh"
        script.write_text("\n".join(lines) + "\n", encoding="utf-8")

        # 빈 셸 → pipe-pane → send-keys 순서. 위 모듈 주석 참고.
        # exec 라서 스크립트가 끝나면 셸도 끝나고 세션이 사라진다.
        self._tmux("new-session", "-d", "-s", sess, "-x", "220", "-y", "50",
                   check=True)
        # pane 타깃은 세션 타깃과 달리 '=이름:' 꼴이어야 정확 일치가 된다
        self._tmux("pipe-pane", "-t", f"={sess}:", "-o",
                   f"cat >> {shlex.quote(str(log))}", check=True)
        self._tmux("send-keys", "-t", f"={sess}:",
                   f"exec bash {shlex.quote(str(script))}", "C-m", check=True)

        self._meta_path(name).write_text(json.dumps({
            "mode": mode, "operator": operator, "started_at": started,
            "params": params,
        }, ensure_ascii=False), encoding="utf-8")
        return True, f"{prog['title']} 시작 — 로그에서 진행을 확인하세요"

    def stop(self, name, grace=8.0):
        """Ctrl+C 를 보내고 스스로 내려가길 기다린다. 안 내려가면 세션을 죽인다.

        브링업은 SIGINT 로 컨트롤러 연결을 정리하며 내려간다. 바로 kill 하면
        컨트롤러가 죽은 연결을 잡고 있어 다음 접속이 거부될 수 있다.
        """
        prog = self.programs.get(name)
        if prog is None:
            return False, f"{name}: 모르는 프로그램입니다"
        if not self.available() or not self._alive(name):
            return False, f"{prog['title']} 이(가) 실행 중이 아닙니다"

        sess = self._session(name)
        self._tmux("send-keys", "-t", f"={sess}:", "C-c")
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            if not self._alive(name):
                return True, f"{prog['title']} 정지"
            time.sleep(0.25)
        self._tmux("kill-session", "-t", "=" + sess)
        return True, f"{prog['title']} 강제 종료 ({grace:.0f}초 내에 안 내려감)"

    # ── 로그 ─────────────────────────────────────────────────────────
    def read_log(self, name, offset=0):
        """offset 부터 새로 쌓인 로그를 돌려준다. 프론트가 폴링하며 이어 붙인다."""
        if name not in self.programs:
            return None
        try:
            size = os.path.getsize(self._log_path(name))
        except OSError:
            return {"text": "", "offset": 0, "size": 0}
        if offset > size or offset < 0:    # 파일이 새로 시작됐다 — 처음부터
            offset = 0
        if offset == 0 and size > LOG_CHUNK:
            offset = size - LOG_CHUNK    # 첫 조회는 꼬리만
        with open(self._log_path(name), "rb") as f:
            f.seek(offset)
            data = f.read(LOG_CHUNK)
        # pane 출력이라 ANSI 이스케이프(색·괄호 붙여넣기 모드)가 섞인다. 걷어낸다.
        text = _ANSI.sub("", data.decode("utf-8", "replace"))
        return {"text": text, "offset": offset + len(data), "size": size}
