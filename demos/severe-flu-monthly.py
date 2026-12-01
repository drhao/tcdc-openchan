#!/usr/bin/env python3
"""全國流感併發重症每月確定病例數（依發病日），近五年趨勢折線圖。

執行前先下載資料（tcdc = python3 .claude/skills/tcdc-opendata/scripts/tcdc.py）：
    tcdc fetch aagstable-influenza

樣式：疫情資料視覺化指引 epidemic-dataviz（Pattern A 單一主序列折線圖）。
色票模組不隨本專案散布，從指引的 clone 匯入：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide

用法：
    python3 demos/severe-flu-monthly.py [輸出 PNG 路徑]
    （預設輸出到 repo 根目錄下的 docs/demos/severe-flu-monthly.png）
環境變數（選用）：
    TCDC_CACHE_DIR   tcdc 快取根目錄（預設 ~/.cache/tcdc-opendata）
    EPI_PALETTE_DIR  epidemic_palette.py 所在目錄
"""
import json
import math
import os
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
from matplotlib.ticker import FuncFormatter  # noqa: E402

from epidemic_palette import NEUTRAL, PRIMARY_DARK, PRIMARY_LIGHT, apply_style  # noqa: E402

CACHE = os.environ.get("TCDC_CACHE_DIR", os.path.expanduser("~/.cache/tcdc-opendata"))
CSV = os.path.join(CACHE, "od.cdc.gov.tw", "eic", "Age_County_Gender_487a.csv")
if not os.path.exists(CSV):
    sys.exit(f"找不到資料檔：{CSV}（請先執行 tcdc fetch aagstable-influenza）")
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    ROOT, "docs", "demos", "severe-flu-monthly.png"
)

# 示範圖共用的版面：10 × 6 吋、200 dpi，輸出 2000 × 1200 px
FIG_W, FIG_H, DPI = 10, 6, 200


def file_updated(path):
    """tcdc fetch 記錄的 file last-modified，換算成台灣時間的日期。"""
    try:
        with open(path + ".meta.json", encoding="utf-8") as f:
            stamp = parsedate_to_datetime(json.load(f)["last_modified"])
        return stamp.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    except (OSError, KeyError, TypeError, ValueError):
        return date.fromtimestamp(os.path.getmtime(path)).isoformat()


def ym(p):
    return f"{p.year}年{p.month}月"


# ---------- 資料 ----------
df = pd.read_csv(CSV, dtype=str, encoding="utf-8-sig")
for col in ["發病年份", "發病月份", "確定病例數"]:
    df[col] = pd.to_numeric(df[col])
df["ym"] = pd.PeriodIndex.from_fields(
    year=df["發病年份"], month=df["發病月份"], freq="M"
)
# 近五年 = 截至資料最新月份往前 60 個月
END = df["ym"].max()
START = END - 59
FILE_UPDATED = file_updated(CSV)
# 確定病例表沒有 0 的列：用 reindex 把沒有病例的月份補成 0
monthly = (
    df.groupby("ym")["確定病例數"].sum()
    .reindex(pd.period_range(START, END, freq="M"), fill_value=0)
)
periods = list(monthly.index)
dates = [date(p.year, p.month, 1) for p in periods]
values = [int(v) for v in monthly]
n = len(values)

# 各波高峰：完整月份中，每個日曆年病例最多的月份（年高峰低於 50 例的年份不標）
complete = monthly.iloc[:-1]
peaks = []
for year, s in complete.groupby(complete.index.year):
    if s.max() >= 50:
        peaks.append(periods.index(s.idxmax()))
# 開頭幾乎沒有病例的期間：到第一個有病例的月份之前
first_case = next(i for i, v in enumerate(values) if v > 0)
low_end = first_case - 1

print(monthly.to_string())
print("window:", START, "..", END, "| total:", sum(values), "| file updated:", FILE_UPDATED)
print("peaks:", [(str(periods[i]), values[i]) for i in peaks])
print("by year:", monthly.groupby(monthly.index.year).sum().to_dict())

# ---------- 繪圖 ----------
apply_style()
plt.rcParams["savefig.bbox"] = "standard"   # 指引預設 tight 會改變輸出尺寸；示範圖要固定像素
fig, ax = plt.subplots(figsize=(FIG_W, FIG_H))

# 完整月份用實線；最新一個月（尚在回補）另外用細虛線接上、空心點標示
ax.plot(dates[:-1], values[:-1], color=PRIMARY_DARK, linewidth=2.5,
        solid_capstyle="round", solid_joinstyle="round", zorder=3)
ax.plot(dates[-2:], values[-2:], color=PRIMARY_DARK, linewidth=1.8,
        linestyle=(0, (2, 2)), zorder=3)
ax.fill_between(dates[:-1], values[:-1], color=PRIMARY_LIGHT, alpha=0.18,
                linewidth=0, zorder=1)

# 只標關鍵點：起點、各波高峰、終點
for i in peaks:
    near_end = i >= n - 6          # 靠近右端的高峰，標籤往左靠以免壓到終點標註
    ax.plot(dates[i], values[i], marker="o", markersize=5.5, color=PRIMARY_DARK,
            markeredgecolor="white", markeredgewidth=1.2, zorder=4)
    ax.annotate(f"{ym(periods[i])}\n{values[i]:,}", xy=(dates[i], values[i]),
                xytext=(-8, 8) if near_end else (0, 10),
                textcoords="offset points", ha="right" if near_end else "center",
                va="bottom", fontsize=10, fontweight="medium",
                color=NEUTRAL["800"], linespacing=1.25)

# 起點
ax.plot(dates[0], values[0], marker="o", markersize=5, color=PRIMARY_DARK,
        markeredgecolor="white", markeredgewidth=1.2, zorder=4, clip_on=False)
# 終點（空心 = 未完整）
ax.plot(dates[-1], values[-1], marker="o", markersize=6.5, color="white",
        markeredgecolor=PRIMARY_DARK, markeredgewidth=1.8, zorder=4)
ax.annotate(f"{ym(END)}\n{values[-1]:,}\n尚未完整\n後續會回補",
            xy=(dates[-1], values[-1]), xytext=(10, 0),
            textcoords="offset points", ha="left", va="center",
            fontsize=10, color=NEUTRAL["700"], linespacing=1.3,
            annotation_clip=False)

# 幾乎沒有病例的期間（由資料算出）
if low_end >= 2:
    low_total = sum(values[: low_end + 1])
    ax.annotate(f"{ym(START)}至{ym(periods[low_end])}\n"
                f"{low_end + 1} 個月合計 {low_total} 例",
                xy=(dates[1], 0), xytext=(0, 14),
                textcoords="offset points", ha="left", va="bottom",
                fontsize=10, color=NEUTRAL["700"], linespacing=1.3)

# 座標軸：折線圖仍從 0 起算
y_top = math.ceil(max(values) * 1.15 / 100) * 100
ax.set_ylim(0, y_top)
ax.set_yticks(range(0, y_top + 1, 100))
ax.set_ylabel("每月確定病例數（例）")
ax.set_xlim(dates[0] - timedelta(days=21), dates[-1] + timedelta(days=19))
ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))


def _fmt(x, pos=None):
    d = mdates.num2date(x)
    return f"{d.month}月\n{d.year}" if d.month == 1 else f"{d.month}月"


ax.xaxis.set_major_formatter(FuncFormatter(_fmt))
# 每年 1 月畫一條淡的垂直線，方便辨識年度
for y in range(dates[0].year + 1, dates[-1].year + 1):
    ax.axvline(date(y, 1, 1), color=NEUTRAL["200"], linewidth=0.8, zorder=0)

# 標題、副標、來源
fig.suptitle("全國流感併發重症每月確定病例數",
             x=0.013, y=1 - 0.08 / FIG_H, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 1 - 0.52 / FIG_H,
         f"{ym(START)}至{ym(END)}，共 {n} 個月｜依發病日統計｜含本土與境外移入病例",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
fig.text(0.013, 0.07 / FIG_H,
         "資料來源：衛生福利部疾病管制署開放資料，資料集 aagstable-influenza，"
         f"檔案更新於 {FILE_UPDATED}\n"
         "註：確定病例依發病月份歸屬；最近數月的數字仍會回補修正，"
         f"{ym(END)}尚未完整",
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"],
         linespacing=1.45)

fig.subplots_adjust(left=0.075, right=0.895, top=1 - 0.95 / FIG_H, bottom=1.10 / FIG_H)
os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
fig.savefig(OUT, dpi=DPI)
print("saved:", OUT)
