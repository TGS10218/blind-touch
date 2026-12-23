#!/usr/bin/env python3
"""5대 품질 판정 시나리오별 샘플 CSV 파일 생성 스크립트."""

import os
from m0609_syringe_inspection import curves


def main():
    pkg_dir = os.path.dirname(os.path.abspath(__file__))
    sample_dir = os.path.join(pkg_dir, "sample_data")
    print(f"5대 시나리오별 가상 곡선 CSV 생성 중... (경로: {sample_dir})")

    file_map = curves.generate_scenario_csvs(sample_dir)
    print("생성 완료:")
    for name, path in file_map.items():
        print(f"  - [{name}]: {path}")


if __name__ == "__main__":
    main()
