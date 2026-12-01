#!/usr/bin/env python3
"""2023 年本土登革熱確定病例的年齡 × 性別金字塔（全國、依發病日）。

先下載資料（tcdc-opendata skill 的腳本，下載到 ~/.cache/tcdc-opendata）：
    python3 .claude/skills/tcdc-opendata/scripts/tcdc.py fetch aagstable-dengue

配色與樣式來自疫情資料視覺化指引 epidemic-dataviz 的色票模組，不隨本專案散布：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide
（放在別處時以環境變數 EPI_PALETTE_DIR 指向它的 skill/scripts 目錄）

用法：
    python3 demos/dengue-2023-age-sex-pyramid.py [輸出 PNG 路徑]
    預設輸出到 docs/demos/dengue-2023-age-sex-pyramid.png
"""
import json
import os
import sys
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import numpy as np
import pandas as pd

NAME = "dengue-2023-age-sex-pyramid"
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

from epidemic_palette import (  # noqa: E402
    CATEGORICAL, NEUTRAL, PRIMARY, PRIMARY_DARK, SLATE_SCALE, apply_style,
)

CACHE = Path(os.environ.get("TCDC_CACHE_DIR", Path.home() / ".cache" / "tcdc-opendata"))
CSV = CACHE / "od.cdc.gov.tw" / "eic" / "Age_County_Gender_061.csv"
if not CSV.exists():
    sys.exit(f"找不到資料檔：{CSV}（先執行檔頭的 tcdc.py fetch 指令）")

YEAR = 2023
BANDS = ["0~4", "5~9", "10~14", "15~19", "20~24", "25~29", "30~34", "35~39",
         "40~44", "45~49", "50~54", "55~59", "60~64", "65~69", "70+"]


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
for col in ["發病年份", "是否為境外移入", "確定病例數"]:
    df[col] = pd.to_numeric(df[col])
year = df[df["發病年份"] == YEAR]
imported = int(year.loc[year["是否為境外移入"] == 1, "確定病例數"].sum())
local = year[year["是否為境外移入"] == 0].copy()
total = int(local["確定病例數"].sum())
unknown_sex = int(local.loc[~local["性別"].isin(["M", "F"]), "確定病例數"].sum())

# 原始資料 0–4 歲是單歲一層，合併成 0~4 才能與其他 5 歲一組的年齡層比較
local["band"] = local["年齡層"].where(~local["年齡層"].isin(list("01234")), "0~4")
unexpected = sorted(set(local["band"]) - set(BANDS))
if unexpected:
    sys.exit(f"資料出現未預期的年齡層：{unexpected}")
# 確定病例表沒有 0 的列：用 reindex 補齊所有年齡層
tab = (local[local["性別"].isin(["M", "F"])]
       .pivot_table(index="band", columns="性別", values="確定病例數",
                    aggfunc="sum", fill_value=0)
       .reindex(index=BANDS, columns=["M", "F"], fill_value=0))
male, female = tab["M"].to_numpy(), tab["F"].to_numpy()
m_total, f_total = int(male.sum()), int(female.sum())

print(tab.assign(合計=tab.sum(axis=1)).to_string())
print(f"本土 {total:,}（男 {m_total:,} / 女 {f_total:,} / 性別不詳 {unknown_sex}）；"
      f"境外移入 {imported:,}")
print(f"男性占 {m_total / (m_total + f_total):.1%}；"
      f"70+ {int(tab.loc['70+'].sum()):,}（{tab.loc['70+'].sum() / total:.1%}）；"
      f"60 歲以上 {int(tab.loc[['60~64', '65~69', '70+']].to_numpy().sum()):,}；"
      f"15~49 歲 男 {int(tab.loc['15~19':'45~49', 'M'].sum()):,} "
      f"女 {int(tab.loc['15~19':'45~49', 'F'].sum()):,}")

# ---------- 繪圖 ----------
apply_style()
fig, ax = plt.subplots(figsize=(10, 6))
y = np.arange(len(BANDS))
SLATE_TEXT = SLATE_SCALE[6]  # 類別第二色的 600 級，文字對比足夠

ax.barh(y, -male, color=PRIMARY, height=0.75, edgecolor="white", linewidth=0.5)
ax.barh(y, female, color=CATEGORICAL[1], height=0.75, edgecolor="white", linewidth=0.5)
ax.axvline(0, color=NEUTRAL["400"], linewidth=1)

# 每一條都標數值（對外圖表，方便引用）
for yi, (m, f) in enumerate(zip(male, female)):
    ax.annotate(f"{m:,}", xy=(-m, yi), xytext=(-5, 0), textcoords="offset points",
                ha="right", va="center", fontsize=9.5, color=NEUTRAL["700"])
    ax.annotate(f"{f:,}", xy=(f, yi), xytext=(5, 0), textcoords="offset points",
                ha="left", va="center", fontsize=9.5, color=NEUTRAL["700"])

# 左右兩側同一尺度，刻度顯示絕對值
step = 500
top = int(np.ceil(max(male.max(), female.max()) / step) * step)
lim = top * 1.14
ticks = np.arange(-top, top + 1, step)
ax.set_xticks(ticks)
ax.set_xticklabels([f"{abs(t):,}" for t in ticks])
ax.set_xlim(-lim, lim)
ax.set_ylim(-0.6, len(BANDS) - 0.4)
ax.set_yticks(y)
ax.set_yticklabels(BANDS)
ax.set_ylabel("年齡層（歲）")
ax.set_xlabel("確定病例數（例）", labelpad=8)
ax.grid(False)
ax.grid(True, axis="x")
ax.spines["left"].set_visible(False)

# 左右側標籤取代圖例
side = dict(transform=ax.get_xaxis_transform(), va="top", fontsize=11.5,
            fontweight="bold")
ax.text(-lim * 0.56, -0.083, f"←  男性 {m_total:,} 例（{m_total / (m_total + f_total):.1%}）",
        ha="center", color=PRIMARY_DARK, **side)
ax.text(lim * 0.56, -0.083, f"女性 {f_total:,} 例（{f_total / (m_total + f_total):.1%}）  →",
        ha="center", color=SLATE_TEXT, **side)

# 標題、副標、來源（與圖庫其他圖一致的版面）
fig.suptitle(f"{YEAR} 年本土登革熱確定病例的年齡與性別分布",
             x=0.013, y=0.9867, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 0.9133,
         f"{YEAR} 年發病、全國合計 {total:,} 例｜依發病日統計｜不含境外移入 {imported:,} 例",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
note = ("註：原始資料 0 至 4 歲為單歲分層，圖中合併為 0~4 歲以便與其他 5 歲一組的年齡層比較；"
        "70+ 為開放年齡層，涵蓋範圍較寬")
if unknown_sex:
    note += f"；另有性別不詳 {unknown_sex} 例未列入"
fig.text(0.013, 0.0117,
         "資料來源：衛生福利部疾病管制署開放資料，資料集 aagstable-dengue，"
         f"檔案更新於 {file_updated(CSV)}\n" + note,
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"], linespacing=1.45)

fig.subplots_adjust(left=0.085, right=0.985, top=0.855, bottom=0.215)
OUT.parent.mkdir(parents=True, exist_ok=True)
# apply_style() 把 savefig.bbox 設成 tight；改回 standard 才會輸出固定的 2000 × 1200 像素
plt.rcParams["savefig.bbox"] = "standard"
fig.savefig(OUT, dpi=200)
print("saved:", OUT)
