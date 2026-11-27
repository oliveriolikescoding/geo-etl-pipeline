# -*- coding: utf-8 -*-
"""
figures.py —— 第 4 段：从库里出两张静态专题图。

图 1 区县五类设施密度（个/km²）     —— 回答「哪里设施密、哪里根本没数据」
图 2 区县生活圈缺口排行（横条）     —— 回答「哪些区县的住宅最缺配套设施」

字体：中文宋体 + 西文 Times New Roman（规则库 RV-01 默认基准）。
配色：密度用冷色单色相递进（有序变量）；缺口用暖色单色相递进（差/不达标用暖色，RV-05）。
八件套：图名 / 图号 / 比例尺 / 投影 / 数据来源 / 制图日期 / 方法声明 / 合规声明。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import patheffects
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch, Rectangle

import _caption as C

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
BUILD = BASE / "build"
DOCS = BASE / "docs"
DOCS.mkdir(exist_ok=True)

UTM = "EPSG:32648"
TODAY = date.today().isoformat()

matplotlib.rcParams["font.family"] = ["Times New Roman", "SimSun"]
matplotlib.rcParams["axes.unicode_minus"] = False

COOL = ["#EDF4FB", "#C7DFF2", "#8FBEDF", "#4E92C4", "#1B5A88"]
WARM = ["#FBE9E1", "#F2C4AE", "#E39B79", "#C56A45", "#8E3A1C"]
GREY = "#F2F2F2"


def load_all():
    districts = gpd.read_file(DATA / "chengdu.gpkg", layer="districts").to_crs(UTM)
    summary = json.loads((BUILD / "load_summary.json").read_text(encoding="utf-8"))
    stats = {r["区县"]: r for r in summary["district_stats"]}
    gaps = {r["区县"]: r for r in summary["gap_rank"]}
    return districts, stats, gaps


def scalebar(ax, length_m: float = 10000, label: str = "10 km", xspan_m: float = 182000) -> None:
    """比例尺按真实米数换算到轴宽，不写死像素。"""
    frac = length_m / xspan_m
    x0, y0 = 0.035, 0.055
    ax.add_patch(Rectangle((x0, y0), frac / 2, 0.006, transform=ax.transAxes,
                           fc="#333333", ec="none", zorder=6))
    ax.add_patch(Rectangle((x0 + frac / 2, y0), frac / 2, 0.006, transform=ax.transAxes,
                           fc="white", ec="#333333", lw=0.6, zorder=6))
    ax.text(x0, y0 + 0.012, "0", fontsize=7, ha="center", va="bottom", transform=ax.transAxes)
    ax.text(x0 + frac, y0 + 0.012, label, fontsize=7, ha="center", va="bottom", transform=ax.transAxes)


def north_arrow(ax) -> None:
    ax.annotate("N", xy=(0.94, 0.955), xytext=(0.94, 0.90), xycoords=ax.transAxes, textcoords=ax.transAxes,
                arrowprops=dict(arrowstyle="-|>", color="#333333", lw=1.2),
                ha="center", va="center", fontsize=9, color="#333333")


# --------------------------------------------------------------------------- #

def fig_density(districts, stats) -> Path:
    dens = [stats.get(n, {}).get("密度_个每km2", 0.0) or 0.0 for n in districts["区县"]]
    counts = [stats.get(n, {}).get("设施数", 0) or 0 for n in districts["区县"]]
    covered = np.array([c > 0 for c in counts])

    # 固定分级（个/km²），不按分位数——阈值本身可解释，跨项目可比
    edges = [0, 0.5, 1.0, 1.5, 2.0, 3.0]
    labels = ["≤0.5", "0.5–1", "1–1.5", "1.5–2", ">2"]
    cmap = ListedColormap(COOL)
    norm = BoundaryNorm(edges, cmap.N)

    # 画幅按研究区外接矩形比例定，避免等距投影留下大片空白
    bx0, by0, bx1, by1 = districts.total_bounds
    w_in = 9.6
    h_map = w_in * 0.98 * (by1 - by0) / (bx1 - bx0)
    h_fig = h_map + 1.55
    fig, ax = plt.subplots(figsize=(w_in, h_fig), dpi=250)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.04)

    districts.plot(ax=ax, facecolor=GREY, edgecolor="#BFBFBF", lw=0.5, hatch="////", zorder=1)
    d_cov = districts[covered].copy()
    d_cov["_fc"] = [cmap(norm(stats.get(n, {}).get("密度_个每km2", 0.0) or 0.0)) for n in d_cov["区县"]]
    d_cov.plot(ax=ax, color=d_cov["_fc"], edgecolor="#54728C", lw=0.6, zorder=2)
    # 研究区范围（抓取 bbox），经纬度定义后投影到米
    from shapely.geometry import Polygon as SPoly
    bbox_geom = gpd.GeoSeries(
        [SPoly([(103.98, 30.56), (104.18, 30.56), (104.18, 30.79), (103.98, 30.79)])],
        crs="EPSG:4326",).to_crs(UTM).iloc[0]
    ax.add_patch(plt.Polygon(np.array(bbox_geom.exterior.coords), fill=False,
                             ec="#B4573F", lw=1.4, ls=(0, (6, 3)), zorder=4))
    bx0, _, bx1, by0 = bbox_geom.bounds
    ax.text(bx1 - 2000, by0 + 1500, "抓取范围", fontsize=7.6, color="#B4573F", ha="right", va="bottom", zorder=7,
            path_effects=[patheffects.withStroke(linewidth=2.2, foreground="white")])

    # 中心五区标签互相压，给它们加引线外推（RV-08 注记避让）
    offs = {"青羊区": (-7000, -2500), "金牛区": (-6000, 4500), "成华区": (8000, 5200),
            "锦江区": (4500, -6200), "武侯区": (-1200, -7500),
            "新都区": (-3000, 4500), "龙泉驿区": (8000, -1000)}
    for _, r in districts.iterrows():
        name = r["区县"]
        c = r.geometry.centroid
        has = stats.get(name, {}).get("设施数", 0) or 0
        lab = f"{name}\n{stats[name]['密度_个每km2']:.2f}" if has else name
        dx, dy = offs.get(name, (0, 0))
        if (dx, dy) != (0, 0):
            ax.annotate(lab, xy=(c.x, c.y), xytext=(c.x + dx, c.y + dy), fontsize=7.6, ha="center",
                        va="center", color="#20303C" if has else "#5E6A72", zorder=7,
                        arrowprops=dict(arrowstyle="-", color="#7A8B96", lw=0.7, shrinkA=2, shrinkB=2),
                        path_effects=[patheffects.withStroke(linewidth=2.4, foreground="white")])
        else:
            ax.annotate(lab, xy=(c.x, c.y), fontsize=7.6, ha="center", va="center",
                        color="#20303C" if has else "#5E6A72", zorder=7,
                        path_effects=[patheffects.withStroke(linewidth=2.2, foreground="white")])

    ax.set_aspect("equal")
    ax.set_axis_off()
    scalebar(ax)
    north_arrow(ax)

    handles = [Patch(facecolor=cmap(i), edgecolor="#54728C", lw=0.5, label=labels[i]) for i in range(cmap.N)]
    handles.append(Patch(facecolor=GREY, edgecolor="#BFBFBF", hatch="////", label="无数据覆盖（设施数 0）"))
    ax.legend(handles=handles, title="设施密度（个/km²）", loc="upper left", fontsize=7.8,
              title_fontsize=8.2, frameon=True, framealpha=0.96, borderpad=0.7)

    cov = int(covered.sum())
    tot = int(np.sum(counts))
    C.add_caption(
        fig, 1, "成都区县五类生活设施密度",
        ["据 OpenStreetMap（Overpass API，快照 2026-11-25T07:09—07:11Z，ODbL 1.0）与高德开放平台 adcode 区县界绘制",
         f"密度为区县内设施点数除以投影后区县面积，五类为医疗、教育、购物、公园、地铁，去重后共 {tot} 个设施点",
         f"20 个区县中 {cov} 个落在抓取范围，其余 {20 - cov} 个无设施记录，以斜线填充标注为无覆盖且不参与分级",
         "新都区、龙泉驿区仅部分落入抓取范围，密度被全区面积摊薄，不与中心五区横向比较",
         "分级阈值为 0.5、1、1.5、2 个/km²，投影为 WGS 84 / UTM zone 48N（EPSG:32648），制图日期 2026-11-27"],
        lb=0.02, rb=0.99)
    fig.subplots_adjust(bottom=fig.subplotpars.bottom + 0.04 / fig.get_figheight())

    out = DOCS / "fig_district_density.png"
    fig.savefig(out, dpi=250, bbox_inches=None, facecolor="white")
    plt.close(fig)
    return out


def fig_gap(gaps) -> Path:
    rows = [r for r in gaps.values() if (r["单元数"] or 0) > 0]
    rows = sorted(rows, key=lambda r: (r["缺口占比_%"] if r["缺口占比_%"] is not None else -1), reverse=True)
    names = [r["区县"] for r in rows]
    ratio = [r["缺口占比_%"] or 0 for r in rows]
    mean = [r["完备度均值"] or 0 for r in rows]
    n = [r["单元数"] for r in rows]

    vals = np.array(ratio)
    edges = [0, 10, 20, 50, 100]
    labels = ["≤10", "10–20", "20–50", "50–100"]
    cmap = ListedColormap(WARM[: len(labels)])
    norm = BoundaryNorm(edges, cmap.N)

    fig, ax = plt.subplots(figsize=(11.5, max(4.6, 0.42 * len(rows) + 2.6)), dpi=250)
    fig.subplots_adjust(left=0.13, right=0.92, top=0.97, bottom=0.10)

    y = np.arange(len(rows))[::-1]
    ax.barh(y, ratio, color=[cmap(norm(v)) for v in ratio], edgecolor="#8A5A44", lw=0.5, height=0.62)
    for yi, r, m_, n_ in zip(y, ratio, mean, n):
        ax.text(r + 1.2, yi, f"{r:.1f}%（完备度均值 {m_:.2f}，{n_} 个单元）", va="center", fontsize=8, color="#3A3A3A")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{a}（{b}）" for a, b in zip(names, n)], fontsize=8.6)
    ax.set_xlabel("完备度低于 3 的单元占比（%）", fontsize=9)
    ax.set_xlim(0, max(max(ratio) * 1.42, 30))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="x", ls=":", lw=0.6, color="#CCCCCC", zorder=0)

    handles = [Patch(facecolor=cmap(i), edgecolor="#8A5A44", lw=0.5, label=labels[i]) for i in range(cmap.N)]
    ax.legend(handles=handles, title="缺口占比（%）", loc="lower right", fontsize=7.4, title_fontsize=7.8,
              frameon=True, framealpha=0.95)

    C.add_caption(
        fig, 2, "成都区县 15 分钟生活圈缺口占比",
        ["据 OpenStreetMap / Overpass 住宅面（快照 2026-11-25T07:12—07:14Z，ODbL 1.0）、同批五类设施点与高德 adcode 区县界绘制",
         "完备度为住宅单元周边 1 000 m 内达标的设施类数，取值 0 至 5；完备度低于 3 的单元计为缺口单元",
         "缺口占比为区县内缺口单元数除以该区县参与统计的住宅单元数，括号内为单元数",
         "距离为单元质心到各类设施最近点的平面距离，采用 KD 树在 EPSG:32648 下计算，制图日期 2026-11-27",
         "新都区、郫都区、龙泉驿区仅部分落入抓取范围，单元数偏少，缺口占比主要反映 OSM 覆盖不足"],
        lb=0.035, rb=0.95)
    fig.subplots_adjust(bottom=fig.subplotpars.bottom + 0.62 / fig.get_figheight())

    out = DOCS / "fig_gap_rank.png"
    fig.savefig(out, dpi=250, bbox_inches=None, facecolor="white")
    plt.close(fig)
    return out


def main() -> None:
    districts, stats, gaps = load_all()
    f1 = fig_density(districts, stats)
    f2 = fig_gap(gaps)
    print(f"输出：{f1.name}（{f1.stat().st_size / 1024:.0f} KB）、{f2.name}（{f2.stat().st_size / 1024:.0f} KB）")


if __name__ == "__main__":
    main()





