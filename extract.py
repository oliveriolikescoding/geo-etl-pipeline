# -*- coding: utf-8 -*-
"""
extract.py —— 第 1 段：把 raw/ 里的 Overpass 原始件拍平成一张统一长表。

原始件一律只读，不做任何修改。输出两样东西：
  build/elements.csv          每行一个原始要素（含 tags 原文与几何原文）
  build/elements_manifest.csv 每个原始文件的要素数、快照时间、版权

要素统一字段：
  dataset       facilities（core_*.json） / units（res_*.json）
  osm_type      node / way
  osm_id
  lat, lon      node 用自身坐标；way 用 Overpass 给的 center（res 用 bounds 中心占位，
                真实质心在 clean 段按面几何重算）
  name_raw      tags 里的 name 原值（没有就是空串）
  tags_json     整个 tags 字典的 JSON 原文
  geom_json     面要素的经纬度点串（[lon,lat] 数组）；点要素为空
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
RAW = BASE / "raw"
BUILD = BASE / "build"
BUILD.mkdir(exist_ok=True)

FIELDS = ["dataset", "source_file", "osm_type", "osm_id", "lat", "lon",
          "name_raw", "tags_json", "geom_json"]


def read_one(path: Path, dataset: str) -> tuple[list[dict], dict]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    meta = {
        "file": path.name,
        "dataset": dataset,
        "n_elements": len(doc.get("elements", [])),
        "timestamp_osm_base": doc.get("osm3s", {}).get("timestamp_osm_base", ""),
        "generator": doc.get("generator", ""),
        "copyright": doc.get("osm3s", {}).get("copyright", ""),
    }
    rows = []
    for el in doc.get("elements", []):
        tags = el.get("tags", {}) or {}
        lat = el.get("lat")
        lon = el.get("lon")
        if lat is None or lon is None:
            center = el.get("center") or {}
            lat, lon = center.get("lat"), center.get("lon")
        if lat is None or lon is None:
            bounds = el.get("bounds") or {}
            if bounds:
                lat = (bounds.get("minlat", 0) + bounds.get("maxlat", 0)) / 2
                lon = (bounds.get("minlon", 0) + bounds.get("maxlon", 0)) / 2
        geom = el.get("geometry")
        geom_str = json.dumps([[p.get("lon"), p.get("lat")] for p in geom], ensure_ascii=False) if geom else ""
        rows.append({
            "dataset": dataset,
            "source_file": path.name,
            "osm_type": el.get("type", ""),
            "osm_id": el.get("id", ""),
            "lat": lat,
            "lon": lon,
            "name_raw": (tags.get("name") or "").strip(),
            "tags_json": json.dumps(tags, ensure_ascii=False, sort_keys=True),
            "geom_json": geom_str,
        })
    return rows, meta


def main() -> None:
    rows, metas = [], []
    for path in sorted(RAW.glob("core_*.json")):
        r, m = read_one(path, "facilities")
        rows += r
        metas.append(m)
        print(f"{path.name:<16} {m['n_elements']:>5} 要素  {m['timestamp_osm_base']}")
    for path in sorted(RAW.glob("res_*.json")):
        r, m = read_one(path, "units")
        rows += r
        metas.append(m)
        print(f"{path.name:<16} {m['n_elements']:>5} 要素  {m['timestamp_osm_base']}")

    df = pd.DataFrame(rows, columns=FIELDS)
    df.to_csv(BUILD / "elements.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(metas).to_csv(BUILD / "elements_manifest.csv", index=False, encoding="utf-8-sig")

    n_fac = int((df["dataset"] == "facilities").sum())
    n_unit = int((df["dataset"] == "units").sum())
    print()
    print(f"总量 {len(df)} 行 = 设施侧 {n_fac} + 住宅面 {n_unit}")
    print(f"类型：{df['osm_type'].value_counts().to_dict()}")
    print(f"无 name 的要素 {int((df['name_raw'] == '').sum())} 条")
    print(f"多块重复的 osm_id {int(df.duplicated(['dataset', 'osm_id']).sum())} 条")
    print(f"输出：build/elements.csv（{len(df)} 行）、build/elements_manifest.csv（{len(metas)} 个原始件）")


if __name__ == "__main__":
    main()
