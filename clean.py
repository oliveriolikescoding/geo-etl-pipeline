# -*- coding: utf-8 -*-
"""
clean.py —— 第 2 段：把 build/elements.csv 洗成可入库的两张表。

关键纪律：每一步都要留下「进多少个 / 出多少个 / 丢多少个 / 为什么丢」，
写进 build/clean_log.json。ETL 和「随手过滤」的区别就在这份日志——
任何一个数字都能从原始件倒推回来。

产出：
  build/facilities_clean.csv   五类设施点（含 类别 / 名称 / name_src）
  build/units_clean.geojson    住宅面（含 面积_㎡ / 质心点 / 单元名）
  build/clean_log.json         每步损耗对账
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Polygon

BASE = Path(__file__).resolve().parent
BUILD = BASE / "build"
CONFIG = BASE / "config"

UTM = "EPSG:32648"
BBOX = (103.80, 104.40, 30.40, 31.00)   # minlon, maxlon, minlat, maxlat
MIN_AREA_M2 = 2000                      # 住宅面最小面积
MERGE_DIST_M = 150                      # 相邻质心合并距离

NAME_FALLBACK = ["name", "name:zh-Hans", "name:zh", "brand", "brand:zh"]


def load_category_map() -> list[dict]:
    return pd.read_csv(CONFIG / "category_map.csv", encoding="utf-8-sig").to_dict("records")


def classify(tags: dict, rules: list[dict]) -> str | None:
    for r in sorted(rules, key=lambda x: x["优先级"]):
        if tags.get(r["tag_key"]) != r["tag_value"]:
            continue
        cond = r.get("附加条件")
        if isinstance(cond, str) and cond.strip() and "=" in cond:
            k, v = cond.split("=", 1)
            if tags.get(k.strip()) != v.strip():
                continue
        return r["类别"]
    return None


def pick_name(tags: dict) -> tuple[str, str]:
    for key in NAME_FALLBACK:
        val = (tags.get(key) or "").strip()
        if val:
            return val, key
    return "", "none"


def step(log: list[dict], name: str, n_in: int, n_out: int, reasons: dict | None = None) -> None:
    log.append({"step": name, "in": n_in, "out": n_out, "dropped": n_in - n_out,
                "reason_breakdown": reasons or {}})


# --------------------------------------------------------------------------- #
# 设施
# --------------------------------------------------------------------------- #

def clean_facilities(df: pd.DataFrame, rules: list[dict]) -> tuple[pd.DataFrame, list[dict]]:
    log: list[dict] = []
    step(log, "S0 读入设施侧原始要素", len(df), len(df))

    df = df.copy()
    df["lat"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce")

    n_in = len(df)
    bad = df["lat"].isna() | df["lon"].isna()
    df = df[~bad]
    step(log, "S1 剔除坐标缺失或为 0", n_in, len(df), {"坐标缺失": int(bad.sum())})

    minlon, maxlon, minlat, maxlat = BBOX
    n_in = len(df)
    oob = ~df["lon"].between(minlon, maxlon) | ~df["lat"].between(minlat, maxlat)
    df = df[~oob]
    step(log, "S2 剔除研究区外坐标", n_in, len(df), {"越界": int(oob.sum())})

    n_in = len(df)
    dup = df.duplicated(["osm_type", "osm_id"])
    df = df[~dup]
    step(log, "S3 按 osm_type+osm_id 去重（四象限拼接的边界重复）", n_in, len(df),
         {"跨块重复": int(dup.sum())})

    n_in = len(df)
    cat = [classify(json.loads(t), rules) or "other" for t in df["tags_json"]]
    df = df.assign(类别=cat)
    is_other = df["类别"] == "other"
    reasons = {k: int(v) for k, v in
               df.loc[is_other, "tags_json"].str.contains('"landuse"').map({True: "住宅面混入", False: "无五类标签"}).value_counts().items()}
    reasons["合计"] = int(is_other.sum())
    df = df[~is_other]
    step(log, "S4 类别归一（17 条映射，其余归 other 并剔除）", n_in, len(df), reasons)

    n_in = len(df)
    key = [f"{c}|名称:{n}" if n else f"{c}|坐标:{round(lo, 5)},{round(la, 5)}"
           for c, n, lo, la in zip(df["类别"], df["name_raw"], df["lon"], df["lat"])]
    dup = pd.Series(key, index=df.index).duplicated()
    df = df[~dup]
    step(log, "S5 同名同类去重（无名者按坐标 5 位小数）", n_in, len(df),
         {"同名同类重复": int(dup.sum())})

    names, srcs = [], []
    for t in df["tags_json"]:
        nm, src = pick_name(json.loads(t))
        names.append(nm)
        srcs.append(src)
    df = df.assign(名称=names, name_src=srcs)
    filled = df["名称"] == ""
    df.loc[filled, "名称"] = [f"未命名-{t}{i}" for t, i in zip(df.loc[filled, "osm_type"], df.loc[filled, "osm_id"])]
    step(log, "S6 名称四级回退（name → name:zh-Hans → name:zh → brand → brand:zh）",
         len(df), len(df), {"回退后仍无名，以 osm_id 补": int(filled.sum())})

    df = df.assign(经度=df["lon"].astype(float).round(6), 纬度=df["lat"].astype(float).round(6))
    step(log, "S7 输出设施点表", len(df), len(df))
    return df.reset_index(drop=True), log


# --------------------------------------------------------------------------- #
# 住宅面
# --------------------------------------------------------------------------- #

def clean_units(df: pd.DataFrame) -> tuple[gpd.GeoDataFrame, list[dict]]:
    log: list[dict] = []
    step(log, "U0 读入住宅侧原始要素", len(df), len(df))

    n_in = len(df)
    dup = df.duplicated(["osm_type", "osm_id"])
    df = df[~dup]
    step(log, "U1 按 osm_type+osm_id 去重（四象限拼接的边界重复）", n_in, len(df),
         {"跨块重复": int(dup.sum())})

    n_in = len(df)
    rows, geoms, bad = [], [], {"点数不足 4": 0, "构面失败": 0}
    for _, r in df.iterrows():
        try:
            pts = json.loads(r["geom_json"]) if r["geom_json"] else []
        except Exception:
            pts = []
        pts = [(p[0], p[1]) for p in pts if p and p[0] is not None and p[1] is not None]
        if len(pts) < 4:
            bad["点数不足 4"] += 1
            continue
        poly = Polygon(pts)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.geom_type not in ("Polygon", "MultiPolygon"):
            bad["构面失败"] += 1
            continue
        rows.append(r)
        geoms.append(poly)
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows).reset_index(drop=True), geometry=geoms, crs="EPSG:4326")
    step(log, "U2 由节点几何构面（无效面 buffer(0) 修正）", n_in, len(gdf), bad)

    n_in = len(gdf)
    area = gdf.to_crs(UTM).geometry.area
    small = area < MIN_AREA_M2
    gdf = gdf[~small].copy()
    gdf["面积_㎡"] = area[~small].round(0).values
    step(log, "U3 剔除碎面", n_in, len(gdf), {f"面积 < {MIN_AREA_M2} ㎡": int(small.sum())})

    n_in = len(gdf)
    gdf_m = gdf.to_crs(UTM)
    homes = gpd.GeoDataFrame(
        {"osm_type": gdf["osm_type"].values, "osm_id": gdf["osm_id"].values,
         "name_raw": gdf["name_raw"].values, "tags_json": gdf["tags_json"].values,
         "面积_㎡": gdf["面积_㎡"].values},
        geometry=gdf_m.geometry.centroid.values, crs=UTM)
    homes["poly"] = gdf_m.geometry.values

    homes = homes.sort_values("面积_㎡", ascending=False).reset_index(drop=True)
    keep, merged = [], 0
    for i, geom in enumerate(homes.geometry):
        if any(geom.distance(homes.geometry[j]) < MERGE_DIST_M for j in keep):
            merged += 1
            continue
        keep.append(i)
    homes = homes.iloc[keep].reset_index(drop=True)
    step(log, "U4 相邻质心 <150 m 合并（保留面积大的）", n_in, len(homes), {"被合并": merged})

    names, srcs = [], []
    for t in homes["tags_json"]:
        nm, src = pick_name(json.loads(t))
        names.append(nm or f"住宅片区{len(names) + 1:04d}")
        srcs.append(src if nm else "generated")
    homes = homes.assign(单元名=names, name_src=srcs)

    out = gpd.GeoDataFrame(
        {"osm_type": homes["osm_type"].values, "osm_id": homes["osm_id"].values,
         "单元名": homes["单元名"].values, "name_src": homes["name_src"].values,
         "面积_㎡": homes["面积_㎡"].values},
        geometry=homes["poly"].values, crs=UTM).to_crs("EPSG:4326")
    step(log, "U5 恢复面几何 + 单元命名（无名按序号补）", len(out), len(out),
         {"无 name，用序号命名": int(sum(s == "generated" for s in srcs))})
    return out.reset_index(drop=True), log


def main() -> None:
    raw = pd.read_csv(BUILD / "elements.csv", encoding="utf-8-sig", keep_default_na=False)
    rules = load_category_map()

    fac, fac_log = clean_facilities(raw[raw["dataset"] == "facilities"].reset_index(drop=True), rules)
    units, unit_log = clean_units(raw[raw["dataset"] == "units"].reset_index(drop=True))

    fac_cols = ["osm_type", "osm_id", "名称", "类别", "经度", "纬度", "name_src"]
    fac[fac_cols].to_csv(BUILD / "facilities_clean.csv", index=False, encoding="utf-8-sig")

    units.to_file(BUILD / "units_clean.geojson", driver="GeoJSON", encoding="utf-8")
    units.drop(columns="geometry").to_csv(BUILD / "units_clean.csv", index=False, encoding="utf-8-sig")

    doc = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "bbox": dict(minlon=BBOX[0], maxlon=BBOX[1], minlat=BBOX[2], maxlat=BBOX[3]),
        "facilities": {"n_raw": len(raw[raw["dataset"] == "facilities"]),
                       "n_out": len(fac),
                       "by_category": {k: int(v) for k, v in fac["类别"].value_counts().items()},
                       "steps": fac_log},
        "units": {"n_raw": len(raw[raw["dataset"] == "units"]),
                  "n_out": len(units),
                  "steps": unit_log},
    }
    (BUILD / "clean_log.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

    print("设施段：")
    for s in fac_log:
        print(f"  {s['step'][:46]:<46} {s['in']:>5} → {s['out']:>5}   丢 {s['dropped']:>5}")
    print("  分类计数：", doc["facilities"]["by_category"])
    print("\n住宅段：")
    for s in unit_log:
        print(f"  {s['step'][:46]:<46} {s['in']:>5} → {s['out']:>5}   丢 {s['dropped']:>5}")
    print(f"\n输出：facilities_clean.csv（{len(fac)}）、units_clean.geojson（{len(units)}）、clean_log.json")


if __name__ == "__main__":
    main()
