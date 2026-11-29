"""휠체어 네비게이션 웹 화면(web/nav)이 읽는 데이터 한 파일을 만든다.

    python -m scripts.build_wheelchair_nav        # → web/nav/nav-data.js

칸(노드): 10m 격자 칸 중 휠체어가 실제로 지나간 칸.
  - 11/27 관측(3차 재질 모델 + 바퀴 앞 영역): 재질 다수결과 비율
  - 경사(scripts.build_slope_cells): 11/19·11/20·11/25·11/27 2초 창, 날마다 편향 보정, 크기 |g|
  - 편안함(data/campus/comfort.geojson): 2초 창 편안함 비용의 칸 중앙값 (1 = 11/27 실험 전체 보통)
  편안함이 없는 칸은 같은 재질 칸들의 편안함 중앙값으로 채우고 'comfort_from'에 '재질 추정'이라고 남긴다.
간선: 변이나 꼭짓점을 맞댄 두 칸의 중심을 잇는다 (기존 격자 길찾기와 같음).
출입구: data/campus/entrances.geojson. 가장 가까운 칸(칸 경계까지 거리)을 도착 칸으로 쓴다.
경로 비용은 화면에서 계산한다 (무게를 바꿔 볼 수 있도록).
"""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from app.graph.geo import haversine_m
from app.map.campus_grid import load_campus_grid

ROOT = Path(__file__).resolve().parents[1]
OBS = ROOT / "data/campus/observations_2026-11-27_v3_wheel_ahead.csv"
SLOPE = ROOT / "data/campus/slope_cells.json"
COMFORT = ROOT / "data/campus/comfort.geojson"
ENTRANCES = ROOT / "data/campus/entrances.geojson"
OUT = ROOT / "web/nav/nav-data.js"
SURFACE_KO = {"blocks": "보도블록", "asphalt": "아스팔트(빨간 길 포함)", "cement": "시멘트", "urethane": "우레탄",
              "soil_stone": "흙·돌", "other": "판석 등 기타"}


def main() -> int:
    grid = load_campus_grid(); grid.init_grid()
    cell_of = lambda lat, lon: grid.grid[grid.get_grid(lat, lon)]["grid_id"]
    pos = {c["grid_id"]: ij for ij, c in grid.grid.items()}

    surf = defaultdict(Counter)
    for r in csv.DictReader(OBS.open(encoding="utf-8-sig")):
        if not r["latitude"]:
            continue
        try:
            surf[cell_of(float(r["latitude"]), float(r["longitude"]))][r["surface_label"] or "unknown"] += 1
        except ValueError:
            pass
    slope = {int(k): v for k, v in json.loads(SLOPE.read_text())["cells"].items()}
    comfort = defaultdict(list)
    for f in json.loads(COMFORT.read_text())["features"]:
        lon, lat = f["geometry"]["coordinates"][:2]
        try:
            comfort[cell_of(lat, lon)].append(f["properties"]["comfort_cost"])
        except ValueError:
            pass

    nodes = {}
    for gid in sorted(set(surf) | set(slope)):
        i, j = pos[gid]
        corners = grid.get_cell_corners(i, j)
        node = {"id": gid, "r": i, "c": j,
                "center": [round(float(np.mean([p[0] for p in corners])), 7), round(float(np.mean([p[1] for p in corners])), 7)],
                "corners": [[round(a, 7), round(b, 7)] for a, b in corners]}
        known = Counter({k: v for k, v in surf[gid].items() if k != "unknown"})
        if known:
            label, n = known.most_common(1)[0]
            node.update(surface=label, surface_share=round(n / sum(surf[gid].values()), 2), obs=sum(surf[gid].values()))
        if gid in slope:
            s = slope[gid]
            node.update(slope=s["slope_abs_median_pct"], slope_p90=s["slope_abs_p90_pct"], slope_n=s["slope_n"])
        if comfort[gid]:
            node.update(comfort=round(float(np.median(comfort[gid])), 3), comfort_n=len(comfort[gid]), comfort_from="측정")
        nodes[gid] = node
    by_surface = defaultdict(list)
    for n in nodes.values():
        if "comfort" in n and "surface" in n:
            by_surface[n["surface"]].append(n["comfort"])
    surface_comfort = {k: round(float(np.median(v)), 3) for k, v in by_surface.items()}
    for n in nodes.values():
        if "comfort" not in n and n.get("surface") in surface_comfort:
            n.update(comfort=surface_comfort[n["surface"]], comfort_from="재질 추정")

    edges = []
    at = {(n["r"], n["c"]): n for n in nodes.values()}
    for (r, c), n in at.items():
        for dr, dc in ((0, 1), (1, -1), (1, 0), (1, 1)):
            m = at.get((r + dr, c + dc))
            if m:
                edges.append([n["id"], m["id"], round(haversine_m(n["center"][1], n["center"][0], m["center"][1], m["center"][0]), 2)])

    entrances = []
    for f in json.loads(ENTRANCES.read_text())["features"]:
        p = f["properties"]; lon, lat = f["geometry"]["coordinates"][:2]
        down, across = grid.to_grid_offsets(lat, lon)
        best = None
        for n in nodes.values():
            i, j = n["r"], n["c"]
            near = grid.to_geographic(min(max(down, grid.row_edge(i)), grid.row_edge(i + 1)),
                                      min(max(across, grid.column_edge(j)), grid.column_edge(j + 1)))
            d = haversine_m(lon, lat, near[1], near[0])
            if best is None or d < best[0]:
                best = (d, n["id"])
        w = p.get("wheelchair") or {}
        entrances.append({"id": p["id"], "kind": p.get("kind"), "building": p.get("building_name"),
                          "name": p.get("entrance_name") or p.get("name") or "", "lat": lat, "lon": lon,
                          "recommended": w.get("recommended"), "reasons": w.get("reasons") or [],
                          "ramp": p.get("ramp"), "stairs": (p.get("stairs") or {}).get("state"),
                          "threshold_cm": (p.get("threshold_cm") or {}).get("amount"),
                          "door": p.get("door_type"), "hours": p.get("opening_hours"), "note": p.get("note"),
                          "photo": p.get("photo_url"), "target": best[1], "target_m": round(best[0], 1)})
    data = {"generated_from": {"observations": OBS.name, "slope": SLOPE.name, "comfort": COMFORT.name, "entrances": ENTRANCES.name},
            "surface_ko": SURFACE_KO, "surface_comfort": surface_comfort,
            "nodes": list(nodes.values()), "edges": edges, "entrances": entrances}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("window.NAV_DATA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    cnt = Counter("surface" in n for n in nodes.values())
    print(f"칸 {len(nodes)}개 (재질 있음 {cnt[True]}), 간선 {len(edges)}개, 출입구 {len(entrances)}곳")
    print("경사 있음", sum("slope" in n for n in nodes.values()), "편안함 측정", sum(n.get('comfort_from') == '측정' for n in nodes.values()),
          "재질 추정", sum(n.get('comfort_from') == '재질 추정' for n in nodes.values()), "재질별 편안함", surface_comfort)
    print("출입구 도착 칸까지 거리(m) 중앙값", round(float(np.median([e['target_m'] for e in entrances])), 1),
          "최대", max(e['target_m'] for e in entrances))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
