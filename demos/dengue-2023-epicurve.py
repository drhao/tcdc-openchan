#!/usr/bin/env python3
"""2023 年登革熱本土疫情流行曲線：每週本土確定病例數（依發病週），台南市／高雄市／其他縣市堆疊直條。

執行前先下載資料（tcdc = python3 .claude/skills/tcdc-opendata/scripts/tcdc.py）：
    tcdc fetch aagstable-weekly-dengue

週別換算呼叫同一支腳本的 `tcdc week`（不連網），橫軸是換算出的週起始日。
樣式：疫情資料視覺化指引 epidemic-dataviz（堆疊直條：類別色依序由下往上，「其他」用中性灰放最上層）。
色票模組不隨本專案散布，從指引的 clone 匯入：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide

用法：
    python3 demos/dengue-2023-epicurve.py [輸出 PNG 路徑]
    （預設輸出到 repo 根目錄下的 docs/demos/dengue-2023-epicurve.png）
環境變數（選用）：
    TCDC_CACHE_DIR   tcdc 快取根目錄（預設 ~/.cache/tcdc-opendata）
    TCDC_PY          tcdc.py 的路徑（預設為本 repo 內的 skill）
    EPI_PALETTE_DIR  epidemic_palette.py 所在目錄
"""
import json
import math
import os
import re
import subprocess
import sys
from datetime import date, timedelta, timezone
from email.utils import parsedate_to_datetime

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PALETTE_DIR = os.environ.get(
    "EPI_PALETTE_DIR",
    os.path.expanduser("~/.cache/epi-dataviz-styleguide/skill/scripts"),
)
if not os.path.exists(os.path.join(PALETTE_DIR, "epidemic_palette.py")):
    sys.exit(f"找不到色票模組：{PALETTE_DIR}/epidemic_palette.py（請先 clone 樣式指引，見檔頭說明）")
sys.path.insert(0, PALETTE_DIR)

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from epidemic_palette import CATEGORICAL, NEUTRAL, apply_style  # noqa: E402

DATASET = "aagstable-weekly-dengue"
CACHE = os.environ.get("TCDC_CACHE_DIR", os.path.expanduser("~/.cache/tcdc-opendata"))
CSV = os.path.join(CACHE, "od.cdc.gov.tw", "eic", "Weekly_Age_County_Gender_061.csv")
if not os.path.exists(CSV):
    sys.exit(f"找不到資料檔：{CSV}（請先執行 tcdc fetch {DATASET}）")
TCDC_PY = os.environ.get(
    "TCDC_PY", os.path.join(ROOT, ".claude", "skills", "tcdc-opendata", "scripts", "tcdc.py")
)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    ROOT, "docs", "demos", "dengue-2023-epicurve.png"
)

# 示範圖共用的版面：10 × 6 吋、200 dpi，輸出 2000 × 1200 px
FIG_W, FIG_H, DPI = 10, 6, 200

# 呈現期間：2023 年第 23 週（6 月初）到 2024 年第 9 週（3 月初）
SPANS = [(2023, 23, 52), (2024, 1, 9)]
GROUPS = ["台南市", "高雄市", "其他縣市"]          # 堆疊由下往上
COLORS = [CATEGORICAL[0], CATEGORICAL[1], NEUTRAL["300"]]


def file_updated(path):
    """tcdc fetch 記錄的 file last-modified，換算成台灣時間的日期。"""
    try:
        with open(path + ".meta.json", encoding="utf-8") as f:
            stamp = parsedate_to_datetime(json.load(f)["last_modified"])
        return stamp.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    except (OSError, KeyError, TypeError, ValueError):
        return date.fromtimestamp(os.path.getmtime(path)).isoformat()


def epi_weeks(year, first, last):
    """用 `tcdc week` 把流行病學週換成 {週: (起始日, 結束日)}；不要用 ISO 週自己算。"""
    out = subprocess.run(
        [sys.executable, TCDC_PY, "week", str(year), f"{first}-{last}"],
        capture_output=True, text=True, check=True,
    ).stdout
    found = re.findall(
        r"^\d{4}-W(\d{2}) = (\d{4}-\d{2}-\d{2}) \(\w+\) \.\. (\d{4}-\d{2}-\d{2})", out, re.M
    )
    return {int(w): (date.fromisoformat(a), date.fromisoformat(b)) for w, a, b in found}


def md(d):
    return f"{d.month}/{d.day}"


# ---------- 資料 ----------
df = pd.read_csv(CSV, dtype=str, encoding="utf-8-sig")
for col in ["發病年份", "發病週別", "是否為境外移入", "確定病例數"]:
    df[col] = pd.to_numeric(df[col])
FILE_UPDATED = file_updated(CSV)

# 週別 → 日期（依序呼叫 tcdc week）
calendar = {}
for year, first, last in SPANS:
    for week, span in epi_weeks(year, first, last).items():
        calendar[(year, week)] = span
index = pd.MultiIndex.from_tuples(sorted(calendar), names=["發病年份", "發病週別"])

local = df[df["是否為境外移入"] == 0].copy()          # 只計本土病例
local["分組"] = local["縣市"].where(local["縣市"].isin(GROUPS[:2]), GROUPS[2])
# 確定病例表沒有 0 的列：pivot 後用 reindex 把沒有病例的週補成 0
table = (
    local.pivot_table(index=["發病年份", "發病週別"], columns="分組",
                      values="確定病例數", aggfunc="sum", fill_value=0)
    .reindex(index=index, columns=GROUPS, fill_value=0)
)
table["合計"] = table[GROUPS].sum(axis=1)
starts = [calendar[k][0] for k in table.index]
ends = [calendar[k][1] for k in table.index]

total = int(table["合計"].sum())
sums = {g: int(table[g].sum()) for g in GROUPS}
peak_key = table["合計"].idxmax()
khh_key = table["高雄市"].idxmax()
year_2023 = local[local["發病年份"] == 2023]
print(table.to_string())
print("file updated:", FILE_UPDATED)
print(f"window {starts[0]} .. {ends[-1]} ({len(table)} weeks): total {total:,};",
      {g: f"{v:,} ({v / total:.1%})" for g, v in sums.items()})
print(f"national peak {peak_key} {calendar[peak_key]}: {int(table.loc[peak_key, '合計']):,}"
      f" (台南市 {int(table.loc[peak_key, '台南市']):,})")
print(f"高雄市 peak {khh_key} {calendar[khh_key]}: {int(table.loc[khh_key, '高雄市']):,}")
print(f"2023 全年本土: {int(year_2023['確定病例數'].sum()):,};",
      year_2023.groupby("分組")["確定病例數"].sum().to_dict())
print("weeks with >= 1,000 cases:", int((table["合計"] >= 1000).sum()),
      [k for k in table.index[table["合計"] >= 1000]][::len(table)][:1], "..",
      [k for k in table.index[table["合計"] >= 1000]][-1])

# ---------- 繪圖 ----------
apply_style()
plt.rcParams["savefig.bbox"] = "standard"   # 指引預設 tight 會改變輸出尺寸；示範圖要固定像素
fig, ax = plt.subplots(figsize=(FIG_W, FIG_H))

BAR_DAYS = 7 * 0.75                         # 密集時序直條：佔每格 0.75
centers = [mdates.date2num(d) + 3.5 for d in starts]   # 直條置於該週（週日至週六）正中
bottom = [0] * len(table)
for group, color in zip(GROUPS, COLORS):
    vals = table[group].tolist()
    ax.bar(centers, vals, width=BAR_DAYS, bottom=bottom, color=color,
           linewidth=0, zorder=3)
    bottom = [b + v for b, v in zip(bottom, vals)]

# 圖例：由上至下對應堆疊由上至下，並附期間合計
handles = [Patch(facecolor=c, edgecolor="none") for c in COLORS][::-1]
labels = [f"{g}　{sums[g]:,} 例（{sums[g] / total:.0%}）" for g in GROUPS][::-1]
legend = ax.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.012, 0.97),
                   title=f"居住縣市｜期間合計 {total:,} 例", alignment="left",
                   handlelength=1.1, handleheight=1.1, labelspacing=0.55,
                   borderaxespad=0, fontsize=10.5, title_fontsize=10.5)
legend.get_frame().set(visible=True, facecolor="white", edgecolor="none", alpha=1)  # 蓋住後方格線
legend.get_title().set_color(NEUTRAL["700"])
for text in legend.get_texts():
    text.set_color(NEUTRAL["800"])

y_top = math.ceil(table["合計"].max() * 1.12 / 500) * 500

# 關鍵點標註：全國高峰、高雄市高峰
LABEL = dict(textcoords="offset points", fontsize=10, linespacing=1.3)
i = table.index.get_loc(peak_key)
ax.annotate(f"全國高峰 {peak_key[0]}年第{peak_key[1]}週（{md(starts[i])}–{md(ends[i])}）\n"
            f"{int(table['合計'].iloc[i]):,} 例，其中台南市 {int(table['台南市'].iloc[i]):,} 例",
            xy=(centers[i], table["合計"].iloc[i]), xytext=(10, 4), ha="left", va="bottom",
            color=NEUTRAL["800"], fontweight="medium", **LABEL)
j = table.index.get_loc(khh_key)
ax.annotate(f"高雄市高峰 第{khh_key[1]}週\n"
            f"{md(starts[j])}–{md(ends[j])}，{int(table['高雄市'].iloc[j]):,} 例\n"
            f"比全國高峰晚 {j - i} 週",
            xy=(centers[j] + BAR_DAYS / 2,
                table["台南市"].iloc[j] + table["高雄市"].iloc[j] / 2),   # 指向高雄市那一段
            xytext=(mdates.date2num(date(ends[-1].year, 1, 1)) + 3, y_top * 0.42),
            ha="left", va="center", color=NEUTRAL["800"],
            **{**LABEL, "textcoords": "data"},
            arrowprops=dict(arrowstyle="-", color=NEUTRAL["400"], linewidth=0.8,
                            shrinkA=4, shrinkB=1))

# 座標軸：直條圖 Y 軸必從 0 起算
ax.set_ylim(0, y_top)
ax.set_yticks(range(0, y_top + 1, 500))
ax.yaxis.set_major_formatter(FuncFormatter(lambda v, pos=None: f"{int(v):,}"))
ax.set_ylabel("每週本土確定病例數（例）")
ax.set_xlim(mdates.date2num(starts[0]) - 5, mdates.date2num(ends[-1]) + 5)
ax.xaxis.set_major_locator(mdates.MonthLocator())
first_tick_month = (starts[0].year, starts[0].month)


def _fmt(x, pos=None):
    d = mdates.num2date(x)
    if d.month == 1 or (d.year, d.month) == first_tick_month:
        return f"{d.month}月\n{d.year}"
    return f"{d.month}月"


ax.xaxis.set_major_formatter(FuncFormatter(_fmt))
ax.axvline(date(ends[-1].year, 1, 1), color=NEUTRAL["200"], linewidth=0.8, zorder=0)

# 標題、副標、來源
fig.suptitle("2023 年登革熱本土疫情流行曲線",
             x=0.013, y=1 - 0.08 / FIG_H, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 1 - 0.52 / FIG_H,
         f"{starts[0].year}年{starts[0].month}月至{ends[-1].year}年{ends[-1].month}月初，"
         f"共 {len(table)} 週｜每週本土確定病例數｜依發病日統計",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
fig.text(0.013, 0.07 / FIG_H,
         f"資料來源：衛生福利部疾病管制署開放資料，資料集 {DATASET}，"
         f"檔案更新於 {FILE_UPDATED}\n"
         "註：只計本土病例，不含境外移入；縣市依居住地。每根直條是一個流行病學週，"
         "週日起算，橫軸為換算後的日期。",
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"],
         linespacing=1.45)

fig.subplots_adjust(left=0.075, right=0.975, top=1 - 0.95 / FIG_H, bottom=1.10 / FIG_H)
os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
fig.savefig(OUT, dpi=DPI)
print("saved:", OUT)
