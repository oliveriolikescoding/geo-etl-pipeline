# -*- coding: utf-8 -*-
"""
run_pipeline.py —— 一条命令跑完四段：抽取 → 清洗 → 入库 → 出图。

用法：
  python run_pipeline.py                 # 全跑
  python run_pipeline.py --skip-figures  # 只到入库
  python run_pipeline.py --stages extract,clean

删掉 build/ 和 data/ 之后重跑，结果应完全一致（同一份 raw 快照）。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
PY = sys.executable

STAGES = {
    "extract": ["extract.py"],
    "clean": ["clean.py"],
    "load": ["load.py"],
    "figures": ["figures.py"],
}


def run(stage: str) -> None:
    print(f"\n{'=' * 70}\n[{stage}] python {STAGES[stage][0]}\n{'=' * 70}")
    t0 = time.time()
    r = subprocess.run([PY] + STAGES[stage], cwd=str(BASE))
    if r.returncode != 0:
        raise SystemExit(f"{stage} 段失败（退出码 {r.returncode}），后续段不执行")
    print(f"[{stage}] 用时 {time.time() - t0:.1f}s")


def check() -> None:
    """收口三查：行数、计数一致性、产物齐全。"""
    import json
    import sqlite3

    import pandas as pd

    ele = pd.read_csv(BASE / "build" / "elements.csv", encoding="utf-8-sig")
    fac = pd.read_csv(BASE / "build" / "facilities_clean.csv", encoding="utf-8-sig")
    log = json.loads((BASE / "build" / "clean_log.json").read_text(encoding="utf-8"))
    con = sqlite3.connect(BASE / "data" / "chengdu.db")
    n_db_fac = con.execute('SELECT COUNT(*) FROM facilities').fetchone()[0]
    n_db_unit = con.execute('SELECT COUNT(*) FROM units').fetchone()[0]
    con.close()
    import geopandas as gpd
    gp = gpd.read_file(BASE / "data" / "chengdu.gpkg", layer="facilities")

    print("\n" + "─" * 70)
    print(f"原始要素      {len(ele):>5}（设施侧 {int((ele['dataset'] == 'facilities').sum())} + 住宅面 {int((ele['dataset'] == 'units').sum())}）")
    print(f"清洗后设施     {len(fac):>5}")
    print(f"清洗后单元     {log['units']['n_out']:>5}")
    print(f"SQLite 设施    {n_db_fac:>5}   与 CSV {'一致 ✓' if n_db_fac == len(fac) else '不一致 ✗'}")
    print(f"SQLite 单元    {n_db_unit:>5}   与日志 {'一致 ✓' if n_db_unit == log['units']['n_out'] else '不一致 ✗'}")
    print(f"GeoPackage 设施 {len(gp):>4}   与 SQLite {'一致 ✓' if len(gp) == n_db_fac else '不一致 ✗'}")
    ok = n_db_fac == len(fac) == len(gp) and n_db_unit == log["units"]["n_out"]
    print(f"结论：三处计数{'一致 ✓' if ok else '不一致 ✗'}")
    for p in ("docs/fig_district_density.png", "docs/fig_gap_rank.png",
              "build/clean_log.json", "build/load_summary.json"):
        path = BASE / p
        print(f"{'✓' if path.exists() else '✗'} {p}")
    if not ok:
        raise SystemExit("计数不一致，交付前必须查 clean_log.json 与入库脚本")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-figures", action="store_true")
    ap.add_argument("--stages", default="extract,clean,load,figures")
    args = ap.parse_args()

    order = [s.strip() for s in args.stages.split(",") if s.strip()]
    if args.skip_figures:
        order = [s for s in order if s != "figures"]

    t0 = time.time()
    for s in order:
        if s not in STAGES:
            raise SystemExit(f"未知段：{s}（可选 {list(STAGES)}）")
        run(s)
    check()
    print(f"\n全部完成，总用时 {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
