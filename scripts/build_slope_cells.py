"""여러 날 2초 창 경사를 격자 칸별 경사로 모은다.

    python -m scripts.build_slope_cells                       # data/campus/slope_windows.csv → data/campus/slope_cells.json

입력 slope_windows.csv (한 행 = 2초 창): day, session, utc, lat, lon, slope_raw_pct, speed_mps
  11/19, 11/20  Supabase 기록의 slope_percent (Pi 실시간 계산)
  11/25         record_replay 기록의 roll/pitch를 Pi와 같은 식(자세 경사, EMA 0.25초, 창 평균)으로 계산
  11/27         frames 기록 imu.csv의 smoothed_slope_deg 창 평균 (Pi와 같은 식)

편향: 날마다 센서 장착 기울기가 달라 날마다 따로 뺀다. 평지가 대부분이므로 중앙값 근처(±2%)만
남겨 중앙값을 다시 구하는 방식(app/analysis/ramp_segments.estimate_bias와 같음). 세션마다 빼면
경사로만 지나간 세션의 경사가 지워지므로 세션 단위로는 빼지 않는다.

칸 값: 편향을 뺀 경사의 크기 |g|. 같은 경사로를 오르내리면 부호가 반대라 크기로 모은다.
  slope_abs_median_pct  중앙값 (경로 비용에 씀)
  slope_abs_p90_pct     90번째 백분위 (가장 가파른 부분 표시용)
  slope_n, slope_days   창 수, 날짜 수
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from app.map.campus_grid import load_campus_grid

ROOT = Path(__file__).resolve().parents[1]


def estimate_bias(values: np.ndarray, band: float = 2.0, rounds: int = 3) -> float:
    b = float(np.median(values))
    for _ in range(rounds):
        near = values[np.abs(values - b) < band]
        if near.size == 0:
            break
        b = float(np.median(near))
    return b


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--windows", type=Path, default=ROOT / "data/campus/slope_windows.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "data/campus/slope_cells.json")
    a = ap.parse_args(argv)
    rows = list(csv.DictReader(a.windows.open(encoding="utf-8-sig")))
    by_day = defaultdict(list)
    for r in rows:
        by_day[r["day"]].append(float(r["slope_raw_pct"]))
    bias = {day: estimate_bias(np.array(v)) for day, v in by_day.items()}
    grid = load_campus_grid(); grid.init_grid()
    cells = defaultdict(lambda: {"g": [], "days": set()})
    outside = 0
    for r in rows:
        try:
            i, j = grid.get_grid(float(r["lat"]), float(r["lon"]))
        except ValueError:
            outside += 1
            continue
        cell = cells[grid.grid[(i, j)]["grid_id"]]
        cell["g"].append(float(r["slope_raw_pct"]) - bias[r["day"]])
        cell["days"].add(r["day"])
    out = {}
    for grid_id, c in sorted(cells.items()):
        g = np.abs(np.array(c["g"]))
        out[str(grid_id)] = {"slope_abs_median_pct": round(float(np.median(g)), 2),
                             "slope_abs_p90_pct": round(float(np.percentile(g, 90)), 2),
                             "slope_n": int(g.size), "slope_days": sorted(c["days"])}
    payload = {"bias_pct_by_day": {d: round(b, 2) for d, b in bias.items()},
               "windows": len(rows), "outside_grid": outside, "cells": out}
    a.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"창 {len(rows)}개 (격자 밖 {outside}), 칸 {len(out)}개, 날짜별 편향 {payload['bias_pct_by_day']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
