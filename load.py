# -*- coding: utf-8 -*-
"""
load.py —— 第 3 段：把清洗结果入两种库，并算出派生指标。

为什么入两种：
  SQLite（data/chengdu.db）  —— 给不用 GIS 软件的人看。一张表、几条视图、能直接查。
  GeoPackage（data/chengdu.gpkg） —— 给 QGIS 用。带空间索引、带 CRS、能直接叠底图。

派生指标都在这一步算，不写字面量：
  区县归属   点面叠置（点在哪个区县面里）
  区县面积   EPSG:32648 投影后算平方公里（不用度数算面积）
  完备度     每个住宅单元到五类设施各自的最近距离；≤1000 m 记为达标；达标数即完备度

产出：data/chengdu.db、data/chengdu.gpkg

用法：
  python load.py
  python load.py --reference path/to/life_circle_scores.geojson   # 与旧成果对账
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

BASE = Path(__file__).resolve().parent
BUILD = BASE / "build"
DATA = BASE / "data"
RAW = BASE / "raw"

UTM = "EPSG:32648"
CATS = ["医疗", "教育", "购物", "公园", "地铁"]
THRESHOLD_M = 1000.0
DATA.mkdir(exist_ok=True)


def load_districts() -> gpd.GeoDataFrame:
    gdf = gpd.read_file(RAW / "districts_chengdu_gaode.json", encoding="utf-8-sig")
    gdf = gdf.set_crs("EPSG:4326", allow_override=True)
    gdf["area_km2"] = (gdf.to_crs(UTM).geometry.area / 1e6).round(2)
    cent = gdf.geometry.to_crs(UTM).centroid.to_crs("EPSG:4326")
    gdf["中心经度"] = cent.x.round(6).values
    gdf["中心纬度"] = cent.y.round(6).values
    return gdf[["adcode", "name", "area_km2", "中心经度", "中心纬度", "geometry"]].rename(
        columns={"name": "区县"})


def assign_district(points: gpd.GeoDataFrame, districts: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """点面叠置：落在哪个区县面里就归哪个；落在空隙里的留空（不硬猜）。"""
    pts = points[["区县"]] if "区县" in points else points.assign(区县=None)
    res = gpd.sjoin(points.drop(columns=[c for c in ("区县", "index_right") if c in points], errors="ignore"),
                    districts[["区县", "geometry"]], how="left", predicate="within")
    res = res[~res.index.duplicated(keep="first")]
    return res


def compute_accessibility(units: gpd.GeoDataFrame, facilities: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """每个住宅单元到五类设施的最近距离（米）→ 达标数 → 完备度。"""
    u_m = units.to_crs(UTM)
    f_m = facilities.to_crs(UTM)
    uxy = np.c_[u_m.geometry.centroid.x, u_m.geometry.centroid.y]
    out = units.copy()
    hits = np.zeros(len(units), dtype=int)
    for cat in CATS:
        pts = f_m[f_m["类别"] == cat]
        if len(pts) == 0:
            out[f"dist_{cat}"] = np.nan
            continue
        fxy = np.c_[pts.geometry.x, pts.geometry.y]
        dist, _ = cKDTree(fxy).query(uxy, k=1)
        out[f"dist_{cat}"] = dist.round(1)
        hits += (dist <= THRESHOLD_M).astype(int)
    out["完备度"] = hits
    return out


def build_views(con: sqlite3.Connection) -> None:
    cat_cases = ",\n  ".join(
        [f'SUM(CASE WHEN f."类别" = \'{c}\' THEN 1 ELSE 0 END) AS "{c}"' for c in CATS])
    con.executescript(f"""
DROP VIEW IF EXISTS v_district_stats;
DROP VIEW IF EXISTS v_gap_rank;

CREATE VIEW v_district_stats AS
SELECT d."adcode", d."区县", d."area_km2",
  COUNT(f."osm_id") AS "设施数",
  {cat_cases},
  ROUND(COUNT(f."osm_id") * 1.0 / d."area_km2", 2) AS "密度_个每km2"
FROM districts d
LEFT JOIN facilities f ON f."区县" = d."区县"
GROUP BY d."adcode", d."区县", d."area_km2";

CREATE VIEW v_gap_rank AS
SELECT d."区县", d."area_km2",
  COUNT(u."osm_id") AS "单元数",
  ROUND(AVG(u."完备度"), 2) AS "完备度均值",
  SUM(CASE WHEN u."完备度" < 3 THEN 1 ELSE 0 END) AS "缺口单元数",
  CASE WHEN COUNT(u."osm_id") = 0 THEN NULL
       ELSE ROUND(100.0 * SUM(CASE WHEN u."完备度" < 3 THEN 1 ELSE 0 END) / COUNT(u."osm_id"), 1) END AS "缺口占比_%",
  ROUND(AVG(u."dist_地铁"), 0) AS "到地铁均距_m"
FROM districts d
LEFT JOIN units u ON u."区县" = d."区县"
GROUP BY d."区县", d."area_km2"
ORDER BY "缺口占比_%" DESC;
""")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", default=None, help="旧成果 GeoJSON，用于完备度对账")
    args = ap.parse_args()

    districts = load_districts()
    stations = pd.read_csv(RAW / "stations_chengdu.csv", encoding="utf-8-sig")
    facilities = pd.read_csv(BUILD / "facilities_clean.csv", encoding="utf-8-sig")
    units = gpd.read_file(BUILD / "units_clean.geojson")

    # --- 空间化 + 区县归属 ---
    fac = gpd.GeoDataFrame(facilities, geometry=gpd.points_from_xy(
        facilities["经度"], facilities["纬度"]), crs="EPSG:4326")
    fac = assign_district(fac, districts)[["osm_type", "osm_id", "名称", "类别", "经度", "纬度",
                                           "name_src", "区县", "geometry"]]
    st = gpd.GeoDataFrame(stations, geometry=gpd.points_from_xy(
        stations["经度"], stations["纬度"]), crs="EPSG:4326")
    st = assign_district(st, districts)[["名称", "经度", "纬度", "区县", "geometry"]]

    units = units.assign(
        质心经度=units.geometry.to_crs(UTM).centroid.to_crs("EPSG:4326").x.round(6).values,
        质心纬度=units.geometry.to_crs(UTM).centroid.to_crs("EPSG:4326").y.round(6).values)
    units = units.assign(区县=None)
    units_pt = gpd.GeoDataFrame(units.drop(columns="geometry"),
                                geometry=gpd.points_from_xy(units["质心经度"], units["质心纬度"]),
                                crs="EPSG:4326")
    units = assign_district(units_pt, districts).drop(columns="index_right", errors="ignore")
    units["geometry"] = gpd.GeoSeries(
        gpd.GeoDataFrame(units_pt).set_geometry(gpd.points_from_xy(
            units_pt["质心经度"], units_pt["质心纬度"]), crs="EPSG:4326").geometry).values

    # 面几何从 units_clean 里取回（上面按质心做了区县归属，面本身不能丢）
    poly = gpd.read_file(BUILD / "units_clean.geojson")[["osm_id", "geometry"]]
    units = units.drop(columns="geometry").merge(poly, on="osm_id", how="left")
    units = gpd.GeoDataFrame(units, geometry="geometry", crs="EPSG:4326")

    # --- 完备度 ---
    fac_geom = gpd.GeoDataFrame(fac, geometry="geometry", crs="EPSG:4326")
    units = compute_accessibility(units, fac_geom)

    # --- SQLite ---
    db = DATA / "chengdu.db"
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    districts.drop(columns="geometry").to_sql("districts", con, if_exists="replace", index=False)
    fac.drop(columns="geometry").to_sql("facilities", con, if_exists="replace", index=False)
    st.drop(columns="geometry").to_sql("stations", con, if_exists="replace", index=False)
    units.drop(columns="geometry").to_sql("units", con, if_exists="replace", index=False)
    con.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_fac ON facilities("osm_type", "osm_id")')
    con.execute('CREATE INDEX IF NOT EXISTS ix_dist ON districts("adcode")')
    build_views(con)
    con.commit()

    # --- GeoPackage ---
    gpkg = DATA / "chengdu.gpkg"
    if gpkg.exists():
        gpkg.unlink()
    districts.to_file(gpkg, layer="districts", driver="GPKG")
    fac_geom.to_file(gpkg, layer="facilities", driver="GPKG")
    units.to_file(gpkg, layer="units", driver="GPKG")
    st.to_file(gpkg, layer="stations", driver="GPKG")

    # --- 摘要 ---
    stats = pd.read_sql('SELECT * FROM v_district_stats', con).sort_values("设施数", ascending=False)
    gap = pd.read_sql('SELECT * FROM v_gap_rank', con)
    con.close()

    print(f"入库：facilities {len(fac)}、units {len(units)}、districts {len(districts)}、stations {len(st)}")
    print(f"区县归属为空：设施 {int(fac['区县'].isna().sum())}、单元 {int(units['区县'].isna().sum())}")
    print(f"完备度分布：{units['完备度'].value_counts().sort_index().to_dict()}")
    print("\n设施数前 8 区县：")
    print(stats.head(8)[["区县", "area_km2", "设施数", "密度_个每km2"]].to_string(index=False))
    print("\n缺口前 8 区县：")
    print(gap.head(8)[["区县", "单元数", "完备度均值", "缺口占比_%"]].to_string(index=False))

    # --- 与旧成果对账（可选）：旧成果没有 osm_id，用「最近邻 30 m 内的质心」配对 ---
    if args.reference:
        ref = gpd.read_file(args.reference).to_crs(UTM)
        u_m = units.to_crs(UTM)
        uxy = np.c_[u_m.geometry.centroid.x, u_m.geometry.centroid.y]
        rxy = np.c_[ref.geometry.centroid.x, ref.geometry.centroid.y]
        dist, idx = cKDTree(rxy).query(uxy, k=1)
        cmp = pd.DataFrame({
            "our": units["完备度"].values,
            "ref": ref["完备度"].values[idx],
            "dist": dist,
        })
        cmp = cmp[cmp["dist"] <= 30]
        same = int((cmp["our"] == cmp["ref"]).sum())
        print(f"\n对账（参考 {Path(args.reference).name}）：30 m 内配对成功 {len(cmp)} 个单元，"
              f"完备度逐条一致 {same} 个（{same / len(cmp) * 100:.1f}%）")
        print(f"  旧成果分布：{ref['完备度'].value_counts().sort_index().to_dict()}")
        print(f"  新管线分布：{units['完备度'].value_counts().sort_index().to_dict()}")

    doc = {
        "generated_at": pd.Timestamp.now().isoformat(timespec="seconds"),
        "counts": {"facilities": len(fac), "units": len(units),
                   "districts": len(districts), "stations": len(st)},
        "completeness_fill": {"facilities": int(fac["区县"].isna().sum()),
                              "units": int(units["区县"].isna().sum())},
        "completeness_dist": {str(k): int(v) for k, v in units["完备度"].value_counts().sort_index().items()},
        "district_stats": stats.to_dict("records"),
        "gap_rank": gap.to_dict("records"),
    }
    (BUILD / "load_summary.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n输出：data/chengdu.db（4 表 2 视图）、data/chengdu.gpkg（4 图层）、build/load_summary.json")


if __name__ == "__main__":
    main()
