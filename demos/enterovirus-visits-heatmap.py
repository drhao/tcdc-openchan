#!/usr/bin/env python3
"""全國腸病毒健保門診每週就診人次熱力圖（列 = 年，欄 = 流行病學週）。

先下載資料（tcdc-opendata skill 的腳本，下載到 ~/.cache/tcdc-opendata；兩個指令依序執行）：
    python3 .claude/skills/tcdc-opendata/scripts/tcdc.py fetch hi-outpatient-emergency-visit-enteroviral-infection
    python3 .claude/skills/tcdc-opendata/scripts/tcdc.py fetch https://nidss.cdc.gov.tw/config/DIM_CAL.csv
第二個檔是疾管署的年週對照表，用來判斷每年有幾週、各週的起訖日與月份位置。

配色與樣式來自疫情資料視覺化指引 epidemic-dataviz 的色票模組，不隨本專案散布：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide
（放在別處時以環境變數 EPI_PALETTE_DIR 指向它的 skill/scripts 目錄）

用法：
    python3 demos/enterovirus-visits-heatmap.py [輸出 PNG 路徑]
    預設輸出到 docs/demos/enterovirus-visits-heatmap.png
"""
import json
import os
import sys
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import numpy as np
import pandas as pd

NAME = "enterovirus-visits-heatmap"
REPO = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "docs" / "demos" / f"{NAME}.png"

PALETTE_DIR = Path(os.environ.get(
    "EPI_PALETTE_DIR",
    Path.home() / ".cache" / "epi-dataviz-styleguide" / "skill" / "scripts"))
if not (PALETTE_DIR / "epidemic_palette.py").exists():
    sys.exit(f"找不到色票模組：{PALETTE_DIR}/epidemic_palette.py（見檔頭說明的 git clone）")
sys.path.insert(0, str(PALETTE_DIR))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

from epidemic_palette import NEUTRAL, SEQUENTIAL, apply_style  # noqa: E402

CACHE = Path(os.environ.get("TCDC_CACHE_DIR", Path.home() / ".cache" / "tcdc-opendata"))
CSV = CACHE / "od.cdc.gov.tw" / "eic" / "NHI_EnteroviralInfection.csv"
CAL = CACHE / "nidss.cdc.gov.tw" / "config" / "DIM_CAL.csv"
for needed in (CSV, CAL):
    if not needed.exists():
        sys.exit(f"找不到資料檔：{needed}（先執行檔頭的 tcdc.py fetch 指令）")

Y0, Y1 = 2016, 2026
VALUE = "腸病毒健保就診人次"
DENOM = "健保就診總人次"
# 7 級離散色階的分界。整數級距，為便於閱讀而定，不是官方閾值
LEVELS = [0, 1000, 3000, 6000, 10000, 15000, 20000]


def file_updated(csv):
    """tcdc fetch 存下的檔案最後修改時間，換算成台灣時間的日期。"""
    try:
        meta = json.loads(Path(str(csv) + ".meta.json").read_text())
        dt = parsedate_to_datetime(meta["last_modified"])
        return dt.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    except (OSError, KeyError, ValueError, TypeError):
        return "不詳"


# ---------- 資料 ----------
df = pd.read_csv(CSV, dtype=str, encoding="utf-8-sig")
for col in ["年", "週", VALUE, DENOM]:
    df[col] = pd.to_numeric(df[col])
# 就診類別只有「門診」與「住院」；這張圖用門診（開放資料未說明門診是否含急診）
opd = df[(df["就診類別"] == "門診") & df["年"].between(Y0, Y1)]
weekly = opd.groupby(["年", "週"])[[VALUE, DENOM]].sum()

# 疾管署年週對照表：CAL_YEAR / CAL_WEEK 是流行病學年與週（不是 ISO 週）
cal = pd.read_csv(CAL, dtype=str, encoding="utf-8-sig")
cal["date"] = pd.to_datetime(cal["CAL_YMD"], format="%Y%m%d")
cal["y"] = pd.to_numeric(cal["CAL_YEAR"])
cal["w"] = pd.to_numeric(cal["CAL_WEEK"])
cal = cal[cal["y"].between(Y0, Y1)]
weeks_in_year = cal.groupby("y")["w"].max()
missing_years = [y for y in range(Y0, Y1 + 1) if y not in weeks_in_year.index]
if missing_years:
    sys.exit(f"年週對照表沒有涵蓋：{missing_years}")
# 每個月 1 日落在第幾週（各年的中位數），當作上方月份標記的大致位置
first_days = cal[cal["date"].dt.day == 1]
month_week = first_days.groupby(first_days["date"].dt.month)["w"].median().round().astype(int)
month_week[1] = 1  # 1 月 1 日有些年份屬於前一年的最後一週

years = list(range(Y0, Y1 + 1))
NW = 53
grid = np.full((len(years), NW), np.nan)
for (y, w), v in weekly[VALUE].items():
    grid[years.index(y), w - 1] = v
exists = np.array([[w <= weeks_in_year[y] for w in range(1, NW + 1)] for y in years])
no_week = ~exists                    # 該年沒有這一週（52 週的年份沒有第 53 週）
no_data = exists & np.isnan(grid)    # 有這一週，但檔案裡還沒有資料
if np.any(~exists & ~np.isnan(grid)):
    sys.exit("資料裡有年週對照表不存在的週，請檢查")

last_y, last_w = weekly.index.max()
last_dates = cal[(cal["y"] == last_y) & (cal["w"] == last_w)]["date"]
last_span = f"{last_dates.min():%m/%d} 至 {last_dates.max():%m/%d}"
last_val = int(weekly.loc[(last_y, last_w), VALUE])
denom_recent = weekly[DENOM].iloc[-5:]
years_53 = [y for y in years if weeks_in_year[y] == 53]

peaks = {y: (int(np.nanargmax(grid[i])) + 1, int(np.nanmax(grid[i]))) for i, y in enumerate(years)}
flat = weekly[VALUE].sort_values(ascending=False)
print("各年最高週：", peaks)
print("最高的 3 週：", [(y, w, int(v)) for (y, w), v in flat.head(3).items()])
print(f"最新一週 {last_y}-W{last_w}（{last_span}）= {last_val:,}；"
      f"近 5 週分母 {[int(v) for v in denom_recent]}")
print("有第 53 週的年份：", years_53, "；尚無資料的格數：", int(no_data.sum()),
      "；不存在的週：", int(no_week.sum()))
for y in (2020, 2021, 2022, 2023):
    row = grid[years.index(y)]
    print(y, "低於 1,000 的週數", int(np.nansum(row < 1000)),
          "最低", int(np.nanmin(row)), "最高", int(np.nanmax(row)),
          "全年合計", int(np.nansum(row)))

# 連續低於最低一級分界（1,000 人次）最久的一段，直接標在圖上
LOW = LEVELS[1]
series = weekly[VALUE]
run_id = (series >= LOW).cumsum()[series < LOW]
low_run = None
if len(run_id):
    longest = run_id.value_counts().idxmax()
    idx = run_id[run_id == longest].index
    low_run = (tuple(map(int, idx[0])), tuple(map(int, idx[-1])), len(idx))
    print(f"連續低於 {LOW:,} 最久：{low_run[0]} 至 {low_run[1]}，共 {len(idx)} 週，"
          f"期間最低 {int(series.loc[idx].min())}")

# ---------- 繪圖 ----------
apply_style()
plt.rcParams["hatch.linewidth"] = 0.7
fig = plt.figure(figsize=(10, 6))
ax = fig.add_axes([0.062, 0.305, 0.790, 0.505])

cmap = ListedColormap(SEQUENTIAL)
norm = BoundaryNorm(LEVELS + [max(np.nanmax(grid) + 1, LEVELS[-1] + 1)], cmap.N)
GAP = dict(edgecolor="white", linewidth=0.8)  # 格與格之間留白線，不畫外框
ax.pcolormesh(np.arange(0.5, NW + 1), np.arange(-0.5, len(years)),
              np.ma.masked_invalid(grid), cmap=cmap, norm=norm, **GAP)

NO_DATA_COLOR = NEUTRAL["300"]   # 無資料不可留白，用中性灰
for i, j in zip(*np.where(no_data)):
    ax.add_patch(Rectangle((j + 0.5, i - 0.5), 1, 1, facecolor=NO_DATA_COLOR, **GAP))
for i, j in zip(*np.where(no_week)):   # 不存在的週：淺底加斜線，和「尚無資料」區分
    ax.add_patch(Rectangle((j + 0.5, i - 0.5), 1, 1, facecolor=NEUTRAL["100"],
                           edgecolor=NEUTRAL["400"], hatch="/////", linewidth=0))
    ax.add_patch(Rectangle((j + 0.5, i - 0.5), 1, 1, facecolor="none", **GAP))

# 各年最高週：格內一個小圓點，數值列在右側
for i, y in enumerate(years):
    w, v = peaks[y]
    dark = norm(v) >= 3
    ax.plot(w, i, marker="o", markersize=3.6, linestyle="none",
            color="white" if dark else NEUTRAL["800"])
    partial = "" if not no_data[i].any() else "*"
    ax.text(NW + 1.3, i, f"第 {w} 週", ha="left", va="center", fontsize=9.5,
            color=NEUTRAL["700"], clip_on=False)
    ax.text(NW + 8.9, i, f"{v:,}", ha="right", va="center", fontsize=9.5,
            color=NEUTRAL["800"], clip_on=False)
    ax.text(NW + 9.0, i, partial, ha="left", va="center", fontsize=9.5,
            color=NEUTRAL["800"], clip_on=False)
ax.plot(NW + 1.75, -1.02, marker="o", markersize=3.6, color=NEUTRAL["800"],
        linestyle="none", clip_on=False)
ax.text(NW + 2.5, -1.0, "各年最高週與人次", ha="left", va="center", fontsize=9.5,
        color=NEUTRAL["600"], clip_on=False)

# 最淺一級接近白色：把最長的低值期間寫在格子上，免得被看成沒有資料
if low_run:
    (ya, wa), (yb, wb), n = low_run
    ax.text((1 + NW) / 2 - 2, years.index(yb),
            f"{ya} 年第 {wa} 週至 {yb} 年第 {wb} 週，連續 {n} 週低於 {LOW:,} 人次",
            ha="center", va="center", fontsize=9.5, color=NEUTRAL["700"])

# 最新一週：外框標示，仍可能回補
li, lj = years.index(last_y), last_w - 1
ax.add_patch(Rectangle((lj + 0.5, li - 0.5), 1, 1, facecolor="none",
                       edgecolor=NEUTRAL["900"], linewidth=1.5, zorder=5))

# 上方：月份的大致位置
for m, w in month_week.items():
    ax.text(w, -1.0, f"{m}月", ha="center", va="center", fontsize=9.5,
            color=NEUTRAL["600"])

ax.set_xlim(0.5, NW + 0.5)
ax.set_ylim(len(years) - 0.5, -0.5)   # 2016 在最上面，依時序往下
ax.set_xticks([1] + list(range(5, 51, 5)) + [53])
ax.set_yticks(range(len(years)))
ax.set_yticklabels([str(y) for y in years])
ax.tick_params(axis="y", labelsize=10.5, labelcolor=NEUTRAL["800"], pad=4)
ax.set_xlabel("流行病學週（週日至週六；上方月份為各年的大致位置）", labelpad=6)
ax.grid(False)
for s in ax.spines.values():
    s.set_visible(False)

# 圖例：離散色階 + 無資料 / 不存在的週 / 最新一週
lax = fig.add_axes([0.062, 0.128, 0.925, 0.07])
lax.set_xlim(0, 100)
lax.set_ylim(0, 1)
lax.axis("off")
LT = dict(fontsize=9.5, color=NEUTRAL["700"], va="center")
SW_Y, SW_H = 0.50, 0.42
lax.text(0, SW_Y + SW_H / 2, "每週就診人次", ha="left", **LT)
x0, sw = 10.2, 5.4
for k, color in enumerate(SEQUENTIAL):
    lax.add_patch(Rectangle((x0 + k * sw, SW_Y), sw, SW_H, facecolor=color,
                            edgecolor="white", linewidth=0.8))
    lax.text(x0 + k * sw, 0.2, f"{LEVELS[k]:,}", ha="center", **LT)
lax.text(x0 + len(SEQUENTIAL) * sw, 0.2, "以上", ha="center", **LT)
# 最淺一級接近白色，加一條細框線讓圖例看得出範圍
lax.add_patch(Rectangle((x0, SW_Y), sw * len(SEQUENTIAL), SW_H, facecolor="none",
                        edgecolor=NEUTRAL["300"], linewidth=0.6))

bx, bw = 53.5, 2.3
lax.add_patch(Rectangle((bx, SW_Y), bw, SW_H, facecolor=NO_DATA_COLOR, edgecolor="none"))
lax.text(bx + bw + 0.8, SW_Y + SW_H / 2, "尚無資料", ha="left", **LT)
bx = 65.0
lax.add_patch(Rectangle((bx, SW_Y), bw, SW_H, facecolor=NEUTRAL["100"],
                        edgecolor=NEUTRAL["400"], hatch="/////", linewidth=0))
lax.text(bx + bw + 0.8, SW_Y + SW_H / 2, "該年沒有第 53 週", ha="left", **LT)
bx = 82.0
lax.add_patch(Rectangle((bx, SW_Y), bw, SW_H, facecolor="none",
                        edgecolor=NEUTRAL["900"], linewidth=1.5))
lax.text(bx + bw + 0.8, SW_Y + SW_H / 2, "最新一週，可能回補", ha="left", **LT)

# 標題、副標、來源（與圖庫其他圖一致的版面）
fig.suptitle("全國腸病毒健保門診每週就診人次",
             x=0.013, y=0.9867, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 0.9133,
         f"{Y0} 年第 1 週至 {last_y} 年第 {last_w} 週｜全國合計｜"
         "依診斷碼統計的就診人次，不是確定病例",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
y53 = "、".join(str(y) for y in years_53)
fig.text(0.013, 0.0117,
         "資料來源：衛生福利部疾病管制署開放資料，資料集 "
         "hi-outpatient-emergency-visit-enteroviral-infection，"
         f"檔案更新於 {file_updated(CSV)}\n"
         "註：就診類別取「門診」（開放資料未說明是否含急診）；同一人多次就診會重複計算。"
         "色階分界是便於閱讀的整數級距，不是官方閾值\n"
         f"　　春節當週診所休診，門診人次會驟降；{y53} 年有第 53 週；"
         f"*{last_y} 年資料到第 {last_w} 週，即 {last_span} 當週，仍可能回補",
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"], linespacing=1.45)

OUT.parent.mkdir(parents=True, exist_ok=True)
# apply_style() 把 savefig.bbox 設成 tight；改回 standard 才會輸出固定的 2000 × 1200 像素
plt.rcParams["savefig.bbox"] = "standard"
fig.savefig(OUT, dpi=200)
print("saved:", OUT)
