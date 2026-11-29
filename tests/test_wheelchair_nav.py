"""휠체어 길찾기 데이터 검사 (web/nav/nav-data.js, data/campus/slope_cells.json)."""
import json
from pathlib import Path

import numpy as np

from scripts.build_slope_cells import estimate_bias

ROOT = Path(__file__).resolve().parents[1]


def nav_data():
    text = (ROOT / "web/nav/nav-data.js").read_text(encoding="utf-8")
    return json.loads(text.split("=", 1)[1].strip().rstrip(";"))


def test_estimate_bias_ignores_ramps():
    flat = np.full(90, 6.0)
    ramps = np.full(10, 12.0)
    assert abs(estimate_bias(np.concatenate([flat, ramps])) - 6.0) < 1e-9


def test_nav_graph_is_consistent():
    d = nav_data()
    ids = {n["id"] for n in d["nodes"]}
    assert len(ids) == len(d["nodes"])
    for a, b, dist in d["edges"]:
        assert a in ids and b in ids and 0 < dist < 20      # 10m 칸 이웃(대각선 포함)
    for e in d["entrances"]:
        assert e["target"] in ids and e["target_m"] >= 0


def test_slope_cells_match_nav_nodes():
    cells = json.loads((ROOT / "data/campus/slope_cells.json").read_text())["cells"]
    d = nav_data()
    with_slope = [n for n in d["nodes"] if "slope" in n]
    assert len(with_slope) == len(cells)
    for n in with_slope:
        assert n["slope"] == cells[str(n["id"])]["slope_abs_median_pct"]
