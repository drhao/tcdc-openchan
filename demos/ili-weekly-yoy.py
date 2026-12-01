#!/usr/bin/env python3
"""全國類流感健保門診就診人次：2024、2025、2026 年逐週同期比較折線圖。

執行前先下載資料（tcdc = python3 .claude/skills/tcdc-opendata/scripts/tcdc.py）：
    tcdc fetch hi-outpatient-emergency-visit-influenza-like-illness

週別換算呼叫同一支腳本的 `tcdc week`（不連網）。
樣式：疫情資料視覺化指引 epidemic-dataviz（Pattern A：焦點年用主色，往年退為中性灰）。
色票模組不隨本專案散布，從指引的 clone 匯入：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide

用法：
    python3 demos/ili-weekly-yoy.py [輸出 PNG 路徑]
    （預設輸出到 repo 根目錄下的 docs/demos/ili-weekly-yoy.png）
環境變數（選用）：
    TCDC_CACHE_DIR   tcdc 快取根目錄（預設 ~/.cache/tcdc-opendata）
    TCDC_PY          tcdc.py 的路徑（預設為本 repo 內的 skill）
    EPI_PALETTE_DIR  epidemic_palette.py 所在目錄
"""
import json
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
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from epidemic_palette import NEUTRAL, PRIMARY_DARK, PRIMARY_SCALE, apply_style  # noqa: E402

DATASET = "hi-outpatient-emergency-visit-influenza-like-illness"
CACHE = os.environ.get("TCDC_CACHE_DIR", os.path.expanduser("~/.cache/tcdc-opendata"))
CSV = os.path.join(CACHE, "od.cdc.gov.tw", "eic", "NHI_Influenza_like_illness.csv")
if not os.path.exists(CSV):
    sys.exit(f"找不到資料檔：{CSV}（請先執行 tcdc fetch {DATASET}）")
TCDC_PY = os.environ.get(
    "TCDC_PY", os.path.join(ROOT, ".claude", "skills", "tcdc-opendata", "scripts", "tcdc.py")
)
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    ROOT, "docs", "demos", "ili-weekly-yoy.png"
)

# 示範圖共用的版面：10 × 6 吋、200 dpi，輸出 2000 × 1200 px
FIG_W, FIG_H, DPI = 10, 6, 200

YEARS = [2024, 2025, 2026]
FOCUS = YEARS[-1]
VALUE, TOTAL = "類流感健保就診人次", "健保就診總人次"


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
for col in ["年", "週", VALUE, TOTAL]:
    df[col] = pd.to_numeric(df[col])
# 就診類別只有「門診」「住院」；這張圖用門診（開放資料未說明門診是否含急診）
op = df[(df["就診類別"] == "門診") & (df["年"].isin(YEARS))]
weekly = op.groupby(["年", "週"])[[VALUE, TOTAL]].sum()
series = {y: weekly.loc[y, VALUE] for y in YEARS}
FILE_UPDATED = file_updated(CSV)

latest_w = int(series[FOCUS].index.max())
latest_v = int(series[FOCUS].loc[latest_w])
weeks_focus = epi_weeks(FOCUS, 1, 52)
latest_span = weeks_focus[latest_w]
# 最新一週是否完整：分母（健保就診總人次）對前 4 週平均的比例
denom = weekly.loc[FOCUS, TOTAL]
denom_ratio = denom.loc[latest_w] / denom.loc[latest_w - 4:latest_w - 1].mean()
# 春節所在週：每年第 1–10 週裡健保就診總人次最低的一週（診所休診）
lny = {y: int(weekly.loc[y, TOTAL].loc[1:10].idxmin()) for y in YEARS}
# 各年高峰（春節週不算）
peak = {y: int(series[y].drop(lny[y]).idxmax()) for y in YEARS}
# 焦點年以外，另外標兩個點幫助辨識線條：去年下半年高峰、前年年中高峰
prev, prev2 = YEARS[1], YEARS[0]
prev_autumn = int(series[prev].loc[27:].idxmax())
prev2_mid = int(series[prev2].loc[14:40].idxmax())
# 同一週別在各年的日期差：比較各年第 1 週起始日相對於元旦的位移
w1 = {y: epi_weeks(y, 1, 1)[1][0] for y in YEARS}
shift = [(w1[y] - date(y, 1, 1)).days for y in YEARS]
max_shift = max(shift) - min(shift)

print(pd.DataFrame(series).tail(12).to_string())
print("file updated:", FILE_UPDATED)
print(f"latest: {FOCUS}-W{latest_w} {latest_span[0]}..{latest_span[1]} = {latest_v:,}; "
      f"denominator vs prior 4 wk = {denom_ratio:.3f}")
for y in YEARS:
    print(f"{y}: weeks {series[y].index.min()}-{series[y].index.max()}, "
          f"peak W{peak[y]} = {int(series[y].loc[peak[y]]):,}, "
          f"LNY W{lny[y]} = {int(series[y].loc[lny[y]]):,}, "
          f"same week W{latest_w} = {int(series[y].loc[latest_w]):,}, "
          f"W1-W{latest_w} total = {int(series[y].loc[1:latest_w].sum()):,}")
print(f"{prev} autumn peak W{prev_autumn} = {int(series[prev].loc[prev_autumn]):,}; "
      f"{prev2} mid-year peak W{prev2_mid} = {int(series[prev2].loc[prev2_mid]):,}; "
      f"focus trough W{int(series[FOCUS].loc[8:peak[FOCUS]].idxmin())} = "
      f"{int(series[FOCUS].loc[8:peak[FOCUS]].min()):,}")
print("W1 starts:", w1, "| max shift (days):", max_shift)

# ---------- 繪圖 ----------
apply_style()
plt.rcParams["savefig.bbox"] = "standard"   # 指引預設 tight 會改變輸出尺寸；示範圖要固定像素
fig, ax = plt.subplots(figsize=(FIG_W, FIG_H))

FOCUS_TEXT = PRIMARY_SCALE[7]     # 文字用再深一階，對比足夠
STYLE = {                          # 往年退為中性灰；顏色之外再用線型與點形區分
    prev2: dict(color=NEUTRAL["400"], linewidth=1.6, linestyle=(0, (5, 2.5)), marker="^"),
    prev:  dict(color=NEUTRAL["500"], linewidth=2.0, linestyle="-", marker="s"),
    FOCUS: dict(color=PRIMARY_DARK, linewidth=3.0, linestyle="-", marker="o"),
}


def dot(y, w, hollow=False, size=5.5):
    st = STYLE[y]
    ax.plot(w, series[y].loc[w], marker=st["marker"], markersize=size,
            color="white" if hollow else st["color"],
            markeredgecolor=st["color"] if hollow else "white",
            markeredgewidth=1.8 if hollow else 1.2, zorder=6, clip_on=False)


for y in (prev2, prev):
    s, st = series[y], STYLE[y]
    ax.plot(s.index, s.values, color=st["color"], linewidth=st["linewidth"],
            linestyle=st["linestyle"], solid_capstyle="round",
            solid_joinstyle="round", zorder=3)
    dot(y, int(s.index.max()), size=6.5)
    # 線條末端直接標籤，不用圖例
    ax.annotate(f"{y}年", xy=(s.index.max(), s.iloc[-1]), xytext=(9, 0),
                textcoords="offset points", ha="left", va="center", fontsize=10.5,
                fontweight="medium", color=NEUTRAL["600"], annotation_clip=False)

# 焦點年：完整週用實線，最新一週（可能回補）用細虛線接上、空心點標示
s, st = series[FOCUS], STYLE[FOCUS]
ax.plot(s.index[:-1], s.values[:-1], color=st["color"], linewidth=st["linewidth"],
        solid_capstyle="round", solid_joinstyle="round", zorder=5)
ax.plot(s.index[-2:], s.values[-2:], color=st["color"], linewidth=1.8,
        linestyle=(0, (2, 2)), zorder=5)
dot(FOCUS, 1, size=5)
dot(FOCUS, latest_w, hollow=True, size=6.5)

# 關鍵點標註
LABEL = dict(textcoords="offset points", fontsize=10, linespacing=1.3)
pw = peak[FOCUS]
dot(FOCUS, pw)
ax.annotate(f"{FOCUS}年 第{pw}週高峰\n{int(s.loc[pw]):,} 人次", xy=(pw, s.loc[pw]),
            xytext=(-8, 9), ha="right", va="bottom", color=FOCUS_TEXT,
            fontweight="semibold", **{**LABEL, "fontsize": 11})

pw = peak[prev]
dot(prev, pw, size=6.5)
ax.annotate(f"{prev}年 第{pw}週\n{int(series[prev].loc[pw]):,}", xy=(pw, series[prev].loc[pw]),
            xytext=(9, 2), ha="left", va="center", color=NEUTRAL["700"], **LABEL)
dot(prev, prev_autumn, size=6.5)
ax.annotate(f"{prev}年 第{prev_autumn}週\n{int(series[prev].loc[prev_autumn]):,}",
            xy=(prev_autumn, series[prev].loc[prev_autumn]),
            xytext=(9, 6), ha="left", va="bottom", color=NEUTRAL["700"], **LABEL)
dot(prev2, prev2_mid, size=7.5)
ax.annotate(f"{prev2}年 第{prev2_mid}週\n{int(series[prev2].loc[prev2_mid]):,}",
            xy=(prev2_mid, series[prev2].loc[prev2_mid]),
            xytext=(0, 9), ha="center", va="bottom", color=NEUTRAL["700"], **LABEL)

ax.annotate(f"{FOCUS}年 第{latest_w}週（{md(latest_span[0])}–{md(latest_span[1])}）\n"
            f"{latest_v:,} 人次\n最新一週，仍可能回補",
            xy=(latest_w, latest_v), xytext=(latest_w - 1.2, 40000), textcoords="data",
            ha="center", va="top", fontsize=10, linespacing=1.3, color=NEUTRAL["700"],
            arrowprops=dict(arrowstyle="-", color=NEUTRAL["400"], linewidth=0.8,
                            shrinkA=2, shrinkB=6))

# 春節所在週：圈起來並說明（就醫行為改變，不是疫情變化）
for y in YEARS:
    ax.plot(lny[y], series[y].loc[lny[y]], marker="o", markersize=11, color="none",
            markeredgecolor=NEUTRAL["700"], markeredgewidth=1.1, zorder=7)
lny_list = "、".join(f"{y}年第{lny[y]}週" for y in YEARS)
ax.plot(10.2, 30500, marker="o", markersize=11, color="none",
        markeredgecolor=NEUTRAL["700"], markeredgewidth=1.1, zorder=7)
ax.text(11.2, 30500, f"春節所在週（{lny_list}）\n診所休診使門診人次驟降，是就醫行為改變，不是疫情降溫",
        ha="left", va="center", fontsize=10, linespacing=1.4, color=NEUTRAL["700"])

# 座標軸
ax.set_ylim(0, 180000)
ax.set_yticks(range(0, 180001, 20000))
ax.yaxis.set_major_formatter(
    FuncFormatter(lambda v, pos=None: "0" if v == 0 else f"{v / 10000:g}萬"))
ax.set_ylabel("每週門診就診人次")
ax.set_xlim(0.2, 53.8)
ticks = list(range(1, 53, 4)) + [53]
ax.set_xticks(ticks)
ax.set_xticklabels(
    [f"{w}\n{md(weeks_focus[w][0])}" if w in weeks_focus else f"{w}\n" for w in ticks])
ax.set_xlabel(f"流行病學週別（下排為 {FOCUS} 年該週的起始日）", labelpad=6)

# 標題、副標、來源
fig.suptitle(f"全國類流感門診就診人次：{FOCUS} 年與前兩年逐週比較",
             x=0.013, y=1 - 0.08 / FIG_H, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 1 - 0.52 / FIG_H,
         f"健保門診每週就診人次｜依就診週別｜{FOCUS} 年資料至第 {latest_w} 週"
         f"（{md(latest_span[0])}–{md(latest_span[1])}）",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
fig.text(0.013, 0.07 / FIG_H,
         f"資料來源：衛生福利部疾病管制署開放資料，資料集 {DATASET}，"
         f"檔案更新於 {FILE_UPDATED}\n"
         "註：採計就診類別「門診」的人次（開放資料未說明是否含急診）；"
         "依診斷碼統計，不是確定病例，同一人多次就診會重複計算。\n"
         f"同一週別在各年的日期最多相差 {max_shift} 日，{prev} 年有第 53 週；"
         f"最新一週的健保就診總人次為前 4 週平均的 {denom_ratio:.0%}，之後仍可能回補。",
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"],
         linespacing=1.45)

fig.subplots_adjust(left=0.075, right=0.925, top=1 - 0.95 / FIG_H, bottom=1.50 / FIG_H)
os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
fig.savefig(OUT, dpi=DPI)
print("saved:", OUT)
