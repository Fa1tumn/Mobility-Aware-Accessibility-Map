"""주행 기록에서 경사 2초 창 표(data/campus/slope_windows.csv)를 만든다. 편향 보정은 build_slope_cells에서.

    python -m scripts.build_slope_windows \
        --supabase "11/19=observations_2026-11-19.csv" --supabase "11/20=observations_2026-11-20.csv" \
        --replay "11/25=recordings/campus_20261125T075508Z" \
        --frames "11/27=recordings/frames" \
        --out data/campus/slope_windows.csv

  --supabase  Supabase에서 내려받은 관측 CSV. Pi가 실시간 계산한 slope_percent를 그대로 쓴다.
  --replay    record_replay 기록 폴더(imu.csv의 roll_deg·pitch_deg, gps.csv). Pi와 같은 식으로 계산한다:
              자세에서 위 방향 → 진행 방향 경사각 → 지수 평활(0.25초) → 2초 창 평균 → 100·tan.
  --frames    frames_test 기록 폴더(<이름>/<시각>/imu.csv의 smoothed_slope_deg, gps.csv). 창 평균 → 100·tan.
창 조건: 샘플 160개 이상, 간격 0.1초 이하. 위치는 창 중앙 시각의 GPS 보간(가장 가까운 GPS가 2초 넘게 떨어지면 버림).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

FIELDS = ["day", "session", "utc", "lat", "lon", "slope_raw_pct", "speed_mps"]


def _pair(text):
    day, path = text.split("=", 1)
    return day.strip(), Path(path.strip()).expanduser()


def _gps(path):
    rows = list(csv.DictReader(open(path)))
    return (np.array([float(r["t_s"]) for r in rows]), np.array([float(r["latitude"]) for r in rows]),
            np.array([float(r["longitude"]) for r in rows]))


def _windows(day, session, start, t, angle_deg, gps):
    gt, la, lo = gps
    out = []
    if not len(gt):
        return out
    w0 = math.floor(t[0] / 2) * 2
    while w0 + 2 <= t[-1]:
        m = (t >= w0) & (t < w0 + 2); tc = w0 + 1
        if (m.sum() >= 160 and np.all(np.diff(t[m]) <= 0.1) and np.all(np.isfinite(angle_deg[m]))
                and np.min(np.abs(gt - tc)) <= 2):
            a1, b1 = np.interp([tc - 2, tc + 2], gt, la), np.interp([tc - 2, tc + 2], gt, lo)
            speed = math.hypot((a1[1] - a1[0]) * 111320, (b1[1] - b1[0]) * 111320 * math.cos(math.radians(37.38))) / 4
            out.append({"day": day, "session": session, "utc": (start + timedelta(seconds=tc)).isoformat(),
                        "lat": float(np.interp(tc, gt, la)), "lon": float(np.interp(tc, gt, lo)),
                        "slope_raw_pct": 100 * math.tan(math.radians(float(np.mean(angle_deg[m])))),
                        "speed_mps": round(speed, 3)})
        w0 += 2
    return out


def from_supabase(day, path):
    out = []
    for r in csv.DictReader(open(path, encoding="utf-8-sig")):
        if r["slope_percent"] in ("", "null") or r["latitude"] in ("", "null"):
            continue
        out.append({"day": day, "session": "supabase", "utc": r["record_time"], "lat": float(r["latitude"]),
                    "lon": float(r["longitude"]), "slope_raw_pct": float(r["slope_percent"]), "speed_mps": ""})
    return out


def from_replay(day, folder):
    start = datetime.fromisoformat(json.loads((folder / "session.json").read_text())["start_utc"])
    imu = list(csv.DictReader(open(folder / "imu.csv")))
    t = np.array([float(r["t_s"]) for r in imu])
    roll = np.radians([float(r["roll_deg"]) for r in imu]); pitch = np.radians([float(r["pitch_deg"]) for r in imu])
    up = np.stack([-np.sin(pitch), np.sin(roll) * np.cos(pitch), np.cos(roll) * np.cos(pitch)])
    angle = np.degrees(np.arctan2(up[0], np.hypot(up[1], up[2])))
    smooth = angle.copy()
    for k in range(1, len(t)):
        dt = t[k] - t[k - 1]
        smooth[k] = smooth[k - 1] + (-math.expm1(-dt / 0.25)) * (angle[k] - smooth[k - 1]) if 0 < dt <= 0.1 else angle[k]
    return _windows(day, folder.name, start, t, smooth, _gps(folder / "gps.csv"))


def from_frames(day, root):
    out = []
    for sess in sorted(root.glob("*/*/session.json")):
        folder = sess.parent
        if folder.parent.name == "test" or not (folder / "gps.csv").exists():
            continue
        start = datetime.fromisoformat(json.loads(sess.read_text())["start_utc"])
        imu = list(csv.DictReader(open(folder / "imu.csv")))
        t = np.array([float(r["t_s"]) for r in imu])
        a = np.array([float(r["smoothed_slope_deg"]) if r["smoothed_slope_deg"] not in ("", "None") else np.nan for r in imu])
        out += _windows(day, folder.parent.name, start, t, a, _gps(folder / "gps.csv"))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--supabase", action="append", default=[], type=_pair)
    ap.add_argument("--replay", action="append", default=[], type=_pair)
    ap.add_argument("--frames", action="append", default=[], type=_pair)
    ap.add_argument("--out", type=Path, default=Path("data/campus/slope_windows.csv"))
    a = ap.parse_args(argv)
    rows = []
    for day, p in a.supabase: rows += from_supabase(day, p)
    for day, p in a.replay: rows += from_replay(day, p)
    for day, p in a.frames: rows += from_frames(day, p)
    with a.out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS); w.writeheader(); w.writerows(rows)
    from collections import Counter
    print("날짜별 창", dict(Counter(r["day"] for r in rows)), "→", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
