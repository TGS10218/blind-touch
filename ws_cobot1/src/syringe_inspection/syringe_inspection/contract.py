#!/usr/bin/env python3
"""검사 셀 인터페이스 계약. **이 파일이 단일 진실 원천이다.**

노드·백엔드·프론트엔드·CSV 가 모두 여기 정의를 따른다.
필드를 바꾸면 여기만 바꾸고 나머지는 import 해서 쓴다.

커스텀 메시지를 만들지 않는다
-----------------------------
`ament_python` 패키지에서 커스텀 .msg/.srv 를 쓰려면 별도 인터페이스 패키지와
`rosidl` 빌드가 필요해 빌드가 복잡해진다. 표준 메시지로 충분하다.

    /inspection/sample   Float32MultiArray  곡선 점 1개  (고주기)
    /inspection/state    String (JSON)      상태          (저주기)
    /inspection/result   String (JSON)      판정 결과      (샘플당 1회)
    /inspection/contact  String (JSON)      접촉 감지 1회 (하강 정지 지점)
    /inspection/start    std_srvs/Trigger   검사 시작
    /inspection/stop     std_srvs/Trigger   정지

    /m0609/tool_force    WrenchStamped      원시 외력 상시 스트림 (100Hz)
"""

import csv
import json
import os

# ── 토픽 · 서비스 이름 ────────────────────────────────────────────────
TOPIC_SAMPLE = "/inspection/sample"
TOPIC_STATE = "/inspection/state"
TOPIC_RESULT = "/inspection/result"
TOPIC_CONTACT = "/inspection/contact"
SRV_START = "/inspection/start"
SRV_STOP = "/inspection/stop"

#: 접촉 탐색 노드가 상시 내보내는 원시 외력 (geometry_msgs/WrenchStamped).
#: /inspection/sample 은 가압 구간에만 나오므로, 하강·탐색 중 화면이 비지
#: 않도록 웹은 이쪽도 함께 듣는다.
TOPIC_FORCE = "/m0609/tool_force"

# ── 컨트롤러 실시간 토픽 (dsr_controller2 의 use_rt_topic_pub 필요) ──
#
# **이름과 타입을 짐작하지 말 것.** 예전에 둘 다 틀려 있었다.
#
#   이름: dsr_controller2.cpp 는 `auto topic = "/rt_topic/" + key;` 로 만든다.
#         앞이 '/' 라 **절대 이름**이고 노드 네임스페이스가 붙지 않는다.
#         우리는 /dsr01/dsr_controller2/rt_topic/... 을 구독하고 있었다.
#   타입: Float64MultiArray 다 (같은 파일의 create_publisher).
#         session_check 는 Float32 로 구독하고 있어서, rt_topic 이 켜져
#         있어도 "수신 없음" 으로 보고했다.
#
# 설치된 버전이 다를 수 있으니 `session_check --ros-args -p mode:=check` 가
# 그래프에서 **실제 이름과 타입을 찾아** 알려준다. 다르면 RT_TOPIC_PREFIX 로
# 맞춘다 (예: RT_TOPIC_PREFIX=/dsr01/dsr_controller2/rt_topic).
RT_FORCE = "external_tcp_force"      # [fx,fy,fz,tx,ty,tz]
RT_POSITION = "actual_tcp_position"  # [x,y,z,rx,ry,rz]
RT_TOPIC_PREFIX = os.environ.get("RT_TOPIC_PREFIX", "/rt_topic")
RT_MSG_TYPE = "std_msgs/msg/Float64MultiArray"

#: 로봇 네임스페이스. **여기가 단일 원천이다.** 노드마다 따로 박아두면
#: 네임스페이스를 바꿨을 때 웹은 따라가고 노드는 안 따라간다 (PR #7 에서
#: 실제로 물렸던 종류의 문제다).
ROBOT_ID = os.environ.get("ROBOT_ID", "dsr01")


def rt_topic(key, robot_id=None):
    """RT 토픽의 절대 이름.

    key 는 "external_tcp_force" 같은 키다. 예전 형식("rt_topic/external_...")
    으로 불러도 받는다 — 호출부가 여기저기 있다.
    robot_id 는 RT_TOPIC_PREFIX 에 {robot_id} 자리가 있을 때만 쓰인다
    (네임스페이스가 붙는 버전을 만났을 때의 탈출구).
    """
    key = key.rsplit("/", 1)[-1]
    prefix = RT_TOPIC_PREFIX
    if "{robot_id}" in prefix:
        prefix = prefix.format(robot_id=robot_id or ROBOT_ID)
    return f"{prefix.rstrip('/')}/{key}"


# ── 곡선 샘플 ─────────────────────────────────────────────────────────
# Float32MultiArray.data 의 배열 순서. 인덱스를 직접 쓰지 말고 이 상수를 쓴다.
SAMPLE_FIELDS = ("t_s", "disp_mm", "force_n")
S_T, S_DISP, S_FORCE = 0, 1, 2

#: 변위 원점은 **노드가 잡는다.** 접촉 감지 지점의 TCP Z 를 0 으로 삼아
#: disp_mm 을 계산해 내보낸다. 웹이 원점을 계산하면 재검·재시작 때 어긋난다.
#: 부호 규약 — 눌러 들어간 거리를 양수로, 가압력을 양수로 한다.


def pack_sample(t_s, disp_mm, force_n):
    """Float32MultiArray.data 로 쓸 리스트."""
    return [float(t_s), float(disp_mm), float(force_n)]


def unpack_sample(data):
    """Float32MultiArray.data → dict."""
    return {
        "t_s": float(data[S_T]),
        "disp_mm": float(data[S_DISP]),
        "force_n": float(data[S_FORCE]),
    }


# ── 상태 ──────────────────────────────────────────────────────────────
STATES = (
    "idle",       # 대기
    "picking",    # 트레이에서 취출
    "inserting",  # 지그 삽입
    "searching",  # 접촉점 탐색
    "pressing",   # 등속 가압 — 곡선 획득 구간
    "judging",    # 판정
    "sorting",    # 분류 배출
    "error",
)

#: 이 상태들일 때 로봇이 움직이고 있(을 수 있)다. 웹의 수동 조작 거부와
#: 브링업 정지 잠금, 텔레옵 자동 정지가 모두 이 목록을 본다.
BUSY_STATES = tuple(s for s in STATES if s not in ("idle", "error"))


def pack_state(state, index=None, message=""):
    assert state in STATES, f"알 수 없는 상태: {state}"
    return json.dumps(
        {"state": state, "index": index, "message": message}, ensure_ascii=False
    )


# ── 접촉 감지 ─────────────────────────────────────────────────────────
# 순응 하강 중 |ΔFz| 가 임계치를 넘으면 즉시 정지하고, 그 지점의 TCP Z 를 남긴다.
# 이 Z 가 **변위축의 원점**이다. 곡선(sample)의 disp_mm 은 여기서부터 잰다.
#
# 왜 결과(result)와 따로 내보내나
#     접촉은 가압이 시작되기 **전에** 일어난다. 결과에 실어 보내면 조작자가
#     검사가 끝난 뒤에야 접촉 지점을 알게 된다. 화면에서 하강을 지켜보려면
#     그 순간에 나와야 한다.

#: 접촉으로 판정할 Z 외력 [N]. 노드가 이 값으로 멈추고, 웹 게이지가 이 값을
#: 눈금 끝으로 그린다. 두 벌로 두면 화면 눈금이 실제 정지 기준과 달라진다.
CONTACT_N = 1.5

CONTACT_FIELDS = (
    "index",             # 트레이 인덱스
    "z_mm",              # 정지 지점의 TCP Z (베이스 기준, mm)
    "delta_fz_n",        # 정지시킨 |ΔFz| (하강 직전 영점 대비)
    "threshold_n",       # 그때 적용된 임계치
    "stopped_by_force",  # True=접촉 감지로 정지, False=목표 깊이까지 도달
)


def pack_contact(**kw):
    missing = set(CONTACT_FIELDS) - set(kw)
    assert not missing, f"접촉 필드 누락: {missing}"
    return json.dumps(kw, ensure_ascii=False)


# ── 판정 결과 ─────────────────────────────────────────────────────────
VERDICTS = ("ok", "margin", "ng")

RESULT_FIELDS = (
    "index",          # 트레이 인덱스 (0-based)
    "break_loose_n",  # ① 정지마찰 극복 피크
    "glide_mean_n",   # ② 등속 구간 평균
    "ripple_pp_n",    # ③ 등속 구간 peak-to-peak
    "verdict",        # ok / margin / ng
    "reasons",        # 어느 지표가 걸렸는지 (리스트)
    "limits",         # 판정에 쓴 관리한계. 기준이 바뀌어도 과거 판정을 재현하려면 필요
    "csv_path",       # 곡선 원본
)

#: 있으면 저장·표시하고 없으면 넘어가는 필드. 필수로 올리면 기존 호출부가 깨진다.
RESULT_OPTIONAL = (
    "contact_z_mm",   # 이 검사의 변위 원점이 된 접촉 Z. pack_contact 의 z_mm 과 같다
    "elapsed_s",
    "label",
)


def pack_result(**kw):
    missing = set(RESULT_FIELDS) - set(kw)
    assert not missing, f"결과 필드 누락: {missing}"
    return json.dumps(kw, ensure_ascii=False)


# ── CSV ───────────────────────────────────────────────────────────────
# 측정 스크립트가 쓰고 리플레이 노드가 읽는다. 둘이 같은 함수를 쓴다.
CSV_HEADER = list(SAMPLE_FIELDS)
CSV_META_PREFIX = "#"


def write_csv(path, samples, meta=None):
    """샘플을 CSV 로 저장한다. meta 는 `# key=value` 주석 줄로 앞에 붙는다."""
    with open(path, "w", newline="", encoding="utf-8") as fp:
        for k, v in (meta or {}).items():
            fp.write(f"{CSV_META_PREFIX} {k}={v}\n")
        w = csv.writer(fp)
        w.writerow(CSV_HEADER)
        for s in samples:
            w.writerow([f"{s[S_T]:.4f}", f"{s[S_DISP]:.4f}", f"{s[S_FORCE]:.4f}"])


def read_csv(path):
    """CSV → (samples, meta). samples 는 pack_sample 과 같은 리스트의 리스트."""
    meta, rows = {}, []
    with open(path, newline="", encoding="utf-8") as fp:
        lines = []
        for line in fp:
            if line.startswith(CSV_META_PREFIX):
                body = line[len(CSV_META_PREFIX):].strip()
                if "=" in body:
                    k, v = body.split("=", 1)
                    meta[k.strip()] = v.strip()
            else:
                lines.append(line)
        for row in csv.DictReader(lines):
            rows.append(
                pack_sample(row["t_s"], row["disp_mm"], row["force_n"])
            )
    return rows, meta
