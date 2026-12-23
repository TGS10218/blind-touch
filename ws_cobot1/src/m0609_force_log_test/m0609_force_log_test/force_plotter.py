#!/usr/bin/env python3
"""저장된 두산 M0609 외력 CSV 로그를 분석하여 고해상도 그래프(PNG)로 시각화하는 도구."""

import argparse
import csv
import glob
import os
import sys

import matplotlib.pyplot as plt

# ── m0609_syringe_inspection 판정 연동 ──
# 관리한계·yaml 로더는 inspection_bridge 한 곳에만 둡니다 (사본 금지).
from m0609_force_log_test import inspection_bridge as bridge


def find_latest_csv_file(search_dirs=None):
    """가장 최근에 생성된 외력 CSV 로그 파일을 찾는다."""
    if search_dirs is None:
        search_dirs = [
            os.path.join(os.getcwd(), "data"),
            os.getcwd(),
            "/tmp",
        ]

    candidate_files = []
    for d in search_dirs:
        if os.path.exists(d):
            candidate_files.extend(glob.glob(os.path.join(d, "tool_force_*.csv")))

    if not candidate_files:
        return None

    # 가장 최근 수정된 파일 반환
    candidate_files.sort(key=os.path.getmtime, reverse=True)
    return candidate_files[0]


def load_force_csv(csv_path):
    """CSV 파일로부터 시간 및 6축 외력 데이터와 Z posx 위치를 로드한다."""
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {csv_path}")

    times = []
    fx, fy, fz = [], [], []
    tx, ty, tz = [], [], []
    f_mag, t_mag = [], []
    stop_z_posx = None

    with open(csv_path, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                times.append(float(row["elapsed_time"]))
                fx.append(float(row["fx"]))
                fy.append(float(row["fy"]))
                fz.append(float(row["fz"]))
                tx.append(float(row["tx"]))
                ty.append(float(row["ty"]))
                tz.append(float(row["tz"]))
                f_mag.append(float(row["f_mag"]))
                t_mag.append(float(row["t_mag"]))

                if "z_posx" in row and row["z_posx"].strip():
                    try:
                        stop_z_posx = float(row["z_posx"].strip())
                    except ValueError:
                        pass
            except (ValueError, KeyError):
                continue

    return {
        "time": times,
        "fx": fx,
        "fy": fy,
        "fz": fz,
        "tx": tx,
        "ty": ty,
        "tz": tz,
        "f_mag": f_mag,
        "t_mag": t_mag,
        "stop_z_posx": stop_z_posx,
    }


def _use_korean_font():
    """판정 사유(한글)를 그래프 제목에 쓰므로 한글 글꼴을 물린다.

    안 물리면 matplotlib 이 "Glyph ... missing from current font" 경고를 내고
    **제목이 네모(두부)로 렌더링된다.** 판정 결과를 그림으로 남기는 게 이
    도구의 용도라 제목이 안 읽히면 의미가 없다.
    설치된 한글 글꼴이 없으면 조용히 기본 글꼴을 쓴다 (경고만 나고 그래프는 뜬다).
    """
    from matplotlib import font_manager, rcParams

    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP",
                 "Malgun Gothic", "AppleGothic", "UnDotum"):
        if name in installed:
            rcParams["font.family"] = name
            rcParams["axes.unicode_minus"] = False   # 한글 글꼴은 마이너스가 깨진다
            return name
    return None


def plot_and_save(csv_path, show_gui=True, save_png=True):
    data = load_force_csv(csv_path)
    times = data["time"]

    if not times:
        print(f"[오류] 데이터가 비어있습니다: {csv_path}")
        return

    n_samples = len(times)
    total_duration = times[-1] - times[0] if n_samples > 1 else 0.0
    avg_hz = (n_samples / total_duration) if total_duration > 0 else 0.0

    max_f_idx = data["f_mag"].index(max(data["f_mag"]))
    max_t_idx = data["t_mag"].index(max(data["t_mag"]))
    stop_z = data.get("stop_z_posx")

    # 5대 판정 — **원본 외력 CSV 에서 곡선을 되만들지 않습니다.**
    #
    # 예전에는 여기서 `[t, t*PRESS_SPEED, abs(fz - fz[0])]` 로 곡선을 재구성했는데,
    # 그러면 노드가 실제로 판정한 곡선과 세 군데가 어긋났습니다:
    #   · disp 원점 — 이 CSV 의 elapsed_time 은 `start_recording` 이 0 이고,
    #     노드/로거의 t 는 `amovel` 직후가 0 이다. 그 사이 안정화 1.0초 + tare +
    #     compliance ON 이 들어가므로 20mm/s 에서 20mm 넘게 밀린다. metrics 의
    #     break-loose(0.2~4.0mm) · glide(4.0~18.0mm) 창이 통째로 다른 구간을 본다
    #   · tare 기준 — 녹화 첫 행은 진동 안정화 **전** 값이다
    #   · 구간 범위 — 이 CSV 는 복귀 movej 까지 포함해서, 복귀 힘이 max_force 에
    #     섞여 force_damage_limit(32N)을 칠 수 있다
    #
    # 그래서 로거가 판정에 쓴 곡선을 그대로 남긴 curve_*.csv 를 읽습니다.
    # 같은 파일을 replay_node 로도 재생할 수 있습니다.
    judgment_res = None
    judgment_stop_z = None
    curve_path = bridge.curve_path_for(csv_path)

    if not bridge.HAVE_JUDGMENT:
        print(f"[안내] m0609_syringe_inspection import 실패 — 판정을 건너뜁니다 ({bridge.IMPORT_ERROR})")
    elif not os.path.exists(curve_path):
        print(f"[안내] 판정용 곡선 파일이 없어 판정을 건너뜁니다: {os.path.basename(curve_path)}")
        print("       (곡선은 force_publisher_logger 가 Run 마다 함께 저장합니다)")
    else:
        try:
            curve_samples, curve_meta = bridge.load_curve_csv(curve_path)
            if curve_meta.get("aborted_stale") == "1":
                print("[안내] 외력 수신이 끊겨 중단된 Run 입니다 — 지표가 실측이 아니라 판정하지 않습니다.")
            elif curve_meta.get("timed_out") == "1":
                print("[안내] 하강이 타임아웃으로 중단된 Run 입니다 — 판정하지 않습니다.")
            elif not curve_meta.get("stop_z_mm"):
                # 절대 Z 를 대신 넣으면 항상 Code 3 이 된다. 추측하지 않는다.
                print("[안내] 곡선에 stop_z(상대 변위)가 없어 판정하지 않습니다.")
            else:
                judgment_stop_z = float(curve_meta["stop_z_mm"])
                judgment_res = bridge.judge(curve_samples, judgment_stop_z)
        except Exception as exc:
            print(f"[경고] 판정 알고리즘 실행 실패: {exc}")

    print("=" * 65)
    print(f"로그 파일: {os.path.basename(csv_path)}")
    print(f"총 샘플 수 : {n_samples:,} 개")
    print(f"측정 시간  : {total_duration:.2f} 초 (평균 {avg_hz:.1f} Hz)")
    print(f"최대 합성력 (Max |F|)  : {data['f_mag'][max_f_idx]:.2f} N (t = {times[max_f_idx]:.2f}s)")
    print(f"최대 합성토크 (Max |T|): {data['t_mag'][max_t_idx]:.2f} Nm (t = {times[max_t_idx]:.2f}s)")
    if stop_z is not None:
        print(f"복귀 시작 위치 (Z posx) : {stop_z:.3f} mm (절대 base Z — 판정 기준이 아닙니다)")

    if judgment_res is not None:
        print("-" * 65)
        print(bridge.format_verdict(judgment_res, judgment_stop_z))
        warning = bridge.diagnose_metric_windows(curve_samples)
        if warning:
            print(warning)

    print("=" * 65)

    # 스타일 설정
    plt.style.use("seaborn-v0_8-whitegrid" if "seaborn-v0_8-whitegrid" in plt.style.available else "default")
    _use_korean_font()
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)

    # --- 1. Forces Plot ---
    ax1.plot(times, data["fx"], label="Fx", color="#e74c3c", lw=1.5, alpha=0.9)
    ax1.plot(times, data["fy"], label="Fy", color="#2ecc71", lw=1.5, alpha=0.9)
    ax1.plot(times, data["fz"], label="Fz", color="#3498db", lw=1.5, alpha=0.9)
    ax1.plot(times, data["f_mag"], label="|F| Magnitude", color="#e67e22", lw=2.2, ls="--")

    # 최대 피크 마킹
    ax1.scatter(
        [times[max_f_idx]],
        [data["f_mag"][max_f_idx]],
        color="#c0392b",
        s=80,
        zorder=5,
        label=f"Max Peak: {data['f_mag'][max_f_idx]:.2f} N",
    )
    ax1.annotate(
        f"Peak {data['f_mag'][max_f_idx]:.2f} N\n(t={times[max_f_idx]:.2f}s)",
        xy=(times[max_f_idx], data["f_mag"][max_f_idx]),
        xytext=(times[max_f_idx] + total_duration * 0.03, data["f_mag"][max_f_idx] + 2),
        arrowprops=dict(facecolor="#c0392b", shrink=0.05, width=1.5, headwidth=6),
        fontsize=9,
        fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="#fadbd8", alpha=0.9),
    )

    # 판정 결과 배너 표시
    if judgment_res is not None:
        code, desc, _, verdict_msg = judgment_res
        if code == 0:
            box_col, text_col = "#e8f8f5", "#1e8449"
        elif code in (1, 2):
            box_col, text_col = "#fef9e7", "#b7950b"
        else:
            box_col, text_col = "#fadbd8", "#922b21"

        title_text = f"Doosan M0609 Tool Forces - [Code {code}: {desc}] {verdict_msg}"
        ax1.set_title(title_text, fontsize=12, fontweight="bold", color=text_col)
    else:
        ax1.set_title(
            f"Doosan M0609 Tool Forces (ref: DR_TOOL) - {os.path.basename(csv_path)}",
            fontsize=13,
            fontweight="bold",
        )
    ax1.set_ylabel("Force [N]", fontsize=11)
    ax1.legend(loc="upper right", framealpha=0.9)
    ax1.grid(True, linestyle=":", alpha=0.6)

    # --- 2. Torques Plot ---
    ax2.plot(times, data["tx"], label="Tx", color="#9b59b6", lw=1.5, alpha=0.9)
    ax2.plot(times, data["ty"], label="Ty", color="#1abc9c", lw=1.5, alpha=0.9)
    ax2.plot(times, data["tz"], label="Tz", color="#f39c12", lw=1.5, alpha=0.9)
    ax2.plot(times, data["t_mag"], label="|T| Magnitude", color="#d35400", lw=2.2, ls="--")

    ax2.scatter(
        [times[max_t_idx]],
        [data["t_mag"][max_t_idx]],
        color="#8e44ad",
        s=80,
        zorder=5,
        label=f"Max Peak: {data['t_mag'][max_t_idx]:.2f} Nm",
    )

    ax2.set_title("Tool Torques / Moments (ref: DR_TOOL)", fontsize=13, fontweight="bold")
    ax2.set_xlabel("Elapsed Time [s]", fontsize=11)
    ax2.set_ylabel("Torque [Nm]", fontsize=11)
    ax2.legend(loc="upper right", framealpha=0.9)
    ax2.grid(True, linestyle=":", alpha=0.6)

    # Z posx 값이 존재할 경우 그래프 하단에 눈에 띄는 배너로 표시
    if stop_z is not None:
        fig.tight_layout(rect=[0, 0.05, 1, 0.98])
        fig.text(
            0.5,
            0.012,
            f"📍 Return Start Position: Z = {stop_z:.3f} mm",
            ha="center",
            va="bottom",
            fontsize=10.5,
            fontweight="bold",
            color="#0e6251",
            bbox=dict(boxstyle="round,pad=0.45", facecolor="#e8f8f5", edgecolor="#1abc9c", lw=1.5, alpha=0.95),
        )
    else:
        fig.tight_layout()

    # PNG 저장
    png_path = None
    if save_png:
        png_path = os.path.splitext(csv_path)[0] + ".png"
        fig.savefig(png_path, dpi=300)
        print(f"[저장 완료] 그래프 이미지: {png_path}")

    # GUI 창 표시
    if show_gui:
        plt.show()

    return png_path


def main():
    parser = argparse.ArgumentParser(description="두산 M0609 외력 CSV 로그 시각화 도구")
    parser.add_argument(
        "--file",
        "-f",
        type=str,
        default=None,
        help="분석할 CSV 파일 경로 (기본값: 최신 파일 자동 검색)",
    )
    parser.add_argument(
        "--no-gui",
        action="store_true",
        help="GUI 창을 띄우지 않고 PNG 이미지 파일만 저장",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="PNG 이미지 파일을 저장하지 않음",
    )

    args = parser.parse_args()

    target_file = args.file
    if not target_file:
        target_file = find_latest_csv_file()
        if not target_file:
            print("[오류] 검색 가능한 외력 로그 CSV 파일이 없습니다.")
            sys.exit(1)
        print(f"[안내] 최신 로그 파일 자동 선택: {target_file}")

    plot_and_save(
        target_file,
        show_gui=not args.no_gui,
        save_png=not args.no_save,
    )


if __name__ == "__main__":
    main()
