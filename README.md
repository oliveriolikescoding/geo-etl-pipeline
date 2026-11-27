# geo-etl-pipeline · 成都生活设施空间 ETL

从 OpenStreetMap 原始导出出发，一条命令生成两份数据库文件与两张专题图，并记录每一步的要素损耗。

## 一、数据与输出

| 项 | 内容 |
|---|---|
| 输入 | 8 份 Overpass 原始件，共 4 789 个要素（设施侧 3 042 + 住宅面 1 747），快照 2026-11-25T07:09—07:14Z（UTC） |
| 抓取范围 | 东经 103.98—104.18、北纬 30.56—30.79，按四象限分块查询 |
| 输出 | `data/chengdu.db`（SQLite，4 表 2 视图）、`data/chengdu.gpkg`（GeoPackage，4 图层）、`docs/fig_*.png`（2 张专题图）、`build/clean_log.json`（清洗台账） |
| 运行 | `python run_pipeline.py`，四段全跑约 35 s，结束时执行计数一致性校验 |
| 许可 | 设施与住宅面 © OpenStreetMap contributors，ODbL 1.0；区县界来自高德开放平台，仅用于本次演示 |

要素计数：原始设施 3 042 → 干净设施 846；原始住宅面 1 747 → 住宅单元 1 334；区县 20 个；地铁站点 308 个。

## 二、解决的问题

非标准化的原始地理数据在进入分析前需要固定三段工作：把多份导出件拼成一张长表，把每一步丢弃的要素记成可复算的台账，把结果落到两套各自可用的容器里（SQLite 供非 GIS 读者查询，GeoPackage 供 QGIS 直接打开）。本仓库把这三段写成脚本，使每次重跑得到相同的行数与相同的图。

## 三、运行方式

```bash
pip install -r requirements.txt

python run_pipeline.py                 # 抽取 → 清洗 → 入库 → 出图
python run_pipeline.py --skip-figures  # 只到入库
python run_pipeline.py --stages clean,load
```

四段也可单独运行：`extract.py`、`clean.py`、`load.py`、`figures.py`。

数据血缘：

```
raw/core_*.json (4)  ─┐
                      ├─→ build/elements.csv (4 789 行, 统一长表)
raw/res_*.json  (4)  ─┘          │
                                 ├─→ build/facilities_clean.csv (846)
                                 │        └─→ data/chengdu.db / .gpkg ─→ docs/fig_*.png
                                 └─→ build/units_clean.geojson (1 334)
                                          │
raw/districts_*.json ─────────────────────┘（区县面，用于面积与归属）
raw/stations_*.csv   ─────────────────────┘（地铁点集，308 站）
```

## 四、设计与取舍

| 取舍 | 采用 | 未采用 | 原因 |
|---|---|---|---|
| 原始层 | `raw/` 只读，所有改动写入 `build/` | 在内存中改写原始字典 | 保留原始件，便于逐条复核 |
| 清洗记录 | 每步写入 `clean_log.json`（进/出/丢/理由） | 仅打印汇总行 | 损耗可按步骤复算 |
| 去重键 | `osm_type + osm_id`，同名重复用「类别 + 名称」 | 以名称为主键 | 同一名称在成都市域内可重复出现上百次 |
| 类别映射 | 外置 `config/category_map.csv`（17 条） | 写死在函数内 | 增补类别只需改 CSV |
| 未命中类别 | 归入 `other` 并计数 | 静默跳过 | 未命中数量与构成需留痕 |
| 双库 | 同时输出 SQLite 与 GeoPackage | 只输出 GeoPackage | 无 GIS 环境的使用者仍可查询 |
| 面积 | 投影到 EPSG:32648 后计算 km² | 直接用经纬度计算 | 以度为单位计算面积存在系统性偏差 |
| 图 1 分级 | 固定阈值 0.5 / 1 / 1.5 / 2 个每 km² | 分位数分级 | 固定阈值可跨项目比较 |
| 无覆盖区县 | 灰底斜线填充并单列图例 | 填 0 归入最低档 | 无数据与低密度是两种状态 |

## 五、两张图

图 1 为区县五类生活设施密度（个/km²），图 2 为区县 15 分钟生活圈缺口占比。两图均为 2026-11-25 快照的结果，采用 UTM 48N（EPSG:32648）投影，比例尺按实地米数换算，图题与图注置于图下。

![设施密度](docs/fig_district_density.png)

![缺口排行](docs/fig_gap_rank.png)

## 六、库结构

```sql
-- SQLite：data/chengdu.db
SELECT "区县", "设施数", "密度_个每km2" FROM v_district_stats ORDER BY "设施数" DESC LIMIT 5;
SELECT "区县", "单元数", "完备度均值", "缺口占比_%" FROM v_gap_rank;
```

| 表 / 视图 | 内容 |
|---|---|
| `facilities` | 846 点：`osm_type`、`osm_id`、`名称`、`类别`、`经度`、`纬度`、`name_src`、`区县` |
| `units` | 1 334 单元：`单元名`、`面积_㎡`、`质心经度/纬度`、`完备度`、`dist_医疗`…`dist_地铁`、`区县` |
| `districts` | 20 区县：`adcode`、`区县`、`area_km2`、中心经纬度 |
| `stations` | 308 个地铁站点 |
| `v_district_stats` | 区县 × 五类设施计数、面积与密度 |
| `v_gap_rank` | 区县完备度均值、缺口单元数与占比、到地铁平均距离 |

GeoPackage 含同名四图层（`districts`、`facilities`、`units`、`stations`），CRS 为 WGS 84。

## 七、局限

1. 覆盖范围为主城窗口（103.98—104.18°E / 30.56—30.79°N），20 个区县中 7 个有设施、8 个有住宅单元，其余无覆盖。
2. 设施点取自 OSM，覆盖率低于现实供给，缺口占比高的区县反映数据缺失而非配套缺失。
3. 同名同类合并 437 条，同一片区内多家同品牌门店只保留一点，连锁密度被低估。
4. 完备度只判断 1 000 m 内有无该类设施，未引入人口、容量与需求强度。
5. 数据为单次快照，无更新机制。

## 八、校验

- 清洗逐条可复算，见 [`docs/data_quality_report.md`](docs/data_quality_report.md) 与 [`docs/清洗规则.md`](docs/清洗规则.md)
- 原始件清单与脏数据类型，见 [`docs/raw_manifest.md`](docs/raw_manifest.md)
- 计数一致性：CSV 846 = SQLite 846 = GeoPackage 846；1 334 个单元的完备度与既有成果逐条一致
- 台账中的损耗：设施侧剔除坐标缺失 0、越界 0、跨块重复 55、住宅面混入 1 704、同名同类重复 437；住宅侧跨块重复 43

## English summary

One command reads eight raw Overpass exports (4,789 elements), flattens them into a single long table, cleans them with logged rules, writes a SQLite database and a GeoPackage, and renders two thematic maps. Every dropped element is counted and attributed in `build/clean_log.json`. The pipeline reproduces a previously computed accessibility score for all 1,334 residential units. Selection criteria and trade-offs are listed in sections four and seven.
