#!/usr/bin/env python3
"""2023 年本土登革熱確定病例數的縣市排名（前十名與其餘縣市合計，依發病日）。

先下載資料（tcdc-opendata skill 的腳本，下載到 ~/.cache/tcdc-opendata）：
    python3 .claude/skills/tcdc-opendata/scripts/tcdc.py fetch aagstable-dengue

配色與樣式來自疫情資料視覺化指引 epidemic-dataviz 的色票模組，不隨本專案散布：
    git clone --depth 1 https://github.com/drhao/epi-dataviz-styleguide ~/.cache/epi-dataviz-styleguide
（放在別處時以環境變數 EPI_PALETTE_DIR 指向它的 skill/scripts 目錄）

用法：
    python3 demos/dengue-2023-county-ranking.py [輸出 PNG 路徑]
    預設輸出到 docs/demos/dengue-2023-county-ranking.png
"""
import json
import os
import sys
from datetime import timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import numpy as np
import pandas as pd

NAME = "dengue-2023-county-ranking"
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

from epidemic_palette import NEUTRAL, PRIMARY, apply_style  # noqa: E402

CACHE = Path(os.environ.get("TCDC_CACHE_DIR", Path.home() / ".cache" / "tcdc-opendata"))
CSV = CACHE / "od.cdc.gov.tw" / "eic" / "Age_County_Gender_061.csv"
if not CSV.exists():
    sys.exit(f"找不到資料檔：{CSV}（先執行檔頭的 tcdc.py fetch 指令）")

YEAR = 2023
TOP_N = 10
# 縣市合併升格前的殘餘紀錄，併入現行直轄市（見 skill 的 references/datasets.md 第 1 節）
OLD_NAMES = {
    "台南市(舊)": "台南市", "台南縣(舊)": "台南市",
    "高雄市(舊)": "高雄市", "高雄縣(舊)": "高雄市",
    "台中市(舊)": "台中市", "台中縣(舊)": "台中市",
}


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
leftover = sorted(n for n in df["縣市"].unique() if "(舊)" in n and n not in OLD_NAMES)
if leftover:
    sys.exit(f"資料出現未對應的舊縣市名稱：{leftover}")
df["county"] = df["縣市"].replace(OLD_NAMES)
all_counties = sorted(df["county"].unique())

local = df[(df["發病年份"] == YEAR) & (df["是否為境外移入"] == 0)]
old_rows = int(local.loc[local["縣市"].isin(list(OLD_NAMES)), "確定病例數"].sum())
# 確定病例表沒有 0 的列：用 reindex 把沒有病例的縣市補成 0
by_county = (local.groupby("county")["確定病例數"].sum()
             .reindex(all_counties, fill_value=0)
             .sort_values(ascending=False, kind="stable"))
total = int(by_county.sum())
top = by_county.head(TOP_N)
rest = by_county.iloc[TOP_N:]
rest_total = int(rest.sum())
zero_counties = list(rest[rest == 0].index)
top2 = int(top.iloc[:2].sum())

print(by_county.to_string())
print(f"全國本土 {total:,}；第一名 {top.index[0]} {top.iloc[0]:,}（{top.iloc[0] / total:.1%}）；"
      f"前二名合計 {top2:,}（{top2 / total:.1%}）；前十名合計 {int(top.sum()):,}"
      f"（{top.sum() / total:.1%}）")
print(f"其餘 {len(rest)} 縣市合計 {rest_total}；無病例：{zero_counties}；"
      f"舊縣市名稱的列 {old_rows} 例")

# ---------- 繪圖 ----------
apply_style()
fig, ax = plt.subplots(figsize=(10, 6))

rest_label = f"其餘 {len(rest)} 縣市合計"
ypos = np.arange(TOP_N)
rest_y = TOP_N + 0.35  # 與排名隔開一點，表示它不是第 11 名
ax.barh(ypos, top.to_numpy(), height=0.7, color=PRIMARY)
ax.barh(rest_y, rest_total, height=0.7, color=NEUTRAL["300"])  # 「其他」用中性色

for yi, v in zip(ypos, top.to_numpy()):
    ax.annotate(f"{v:,} 例（{v / total:.1%}）", xy=(v, yi), xytext=(6, 0),
                textcoords="offset points", ha="left", va="center",
                fontsize=10.5, color=NEUTRAL["800"])
rest_text = f"{rest_total:,} 例（{rest_total / total:.1%}）"
if zero_counties:  # 不接在全形括號後面，避免標點之間出現大空隙
    rest_text = (f"{rest_total:,} 例，占 {rest_total / total:.1%}；"
                 f"其中{'、'.join(zero_counties)}沒有病例")
ax.annotate(rest_text, xy=(rest_total, rest_y), xytext=(6, 0),
            textcoords="offset points", ha="left", va="center",
            fontsize=10.5, color=NEUTRAL["700"])

ax.set_yticks(list(ypos) + [rest_y])
ax.set_yticklabels([f"{i + 1}　{name}" for i, name in enumerate(top.index)] + [rest_label])
ax.tick_params(axis="y", labelsize=11, labelcolor=NEUTRAL["800"])
ax.get_yticklabels()[-1].set_color(NEUTRAL["600"])
ax.invert_yaxis()
ax.set_ylim(rest_y + 0.6, -0.6)
ax.set_xlim(0, top.iloc[0] * 1.2)  # 長條從 0 起算

# 每一條都已標數值：隱藏數值軸與格線
ax.tick_params(axis="x", bottom=False, labelbottom=False)
ax.spines["bottom"].set_visible(False)
ax.grid(False)

# 空白處交代集中程度（數字由資料算出）
ax.text(0.985, 0.50,
        f"{top.index[0]}與{top.index[1]}合計 {top2:,} 例\n占全國的 {top2 / total:.1%}",
        transform=ax.transAxes, ha="right", va="center", fontsize=13,
        color=NEUTRAL["800"], linespacing=1.5)
ax.text(0.985, 0.345,
        f"前十名合計 {int(top.sum()):,} 例（{top.sum() / total:.1%}）",
        transform=ax.transAxes, ha="right", va="center", fontsize=10.5,
        color=NEUTRAL["600"])

# 標題、副標、來源（與圖庫其他圖一致的版面）
fig.suptitle(f"{YEAR} 年本土登革熱確定病例數最多的十個縣市",
             x=0.013, y=0.9867, ha="left", va="top",
             fontsize=17, fontweight="semibold", color=NEUTRAL["900"])
fig.text(0.013, 0.9133,
         f"{YEAR} 年發病、全國合計 {total:,} 例｜依發病日與居住縣市統計｜不含境外移入",
         ha="left", va="top", fontsize=11.5, color=NEUTRAL["700"])
old_note = (f"其中 {YEAR} 年有 {old_rows} 例" if old_rows else f"{YEAR} 年沒有這類紀錄")
fig.text(0.013, 0.0117,
         "資料來源：衛生福利部疾病管制署開放資料，資料集 aagstable-dengue，"
         f"檔案更新於 {file_updated(CSV)}\n"
         "註：圖為病例數，未依人口標準化，開放資料目錄沒有人口數；"
         f"資料中標「(舊)」的縣市名稱已併入現行直轄市，{old_note}",
         ha="left", va="bottom", fontsize=9.5, color=NEUTRAL["600"], linespacing=1.45)

fig.subplots_adjust(left=0.155, right=0.985, top=0.855, bottom=0.125)
OUT.parent.mkdir(parents=True, exist_ok=True)
# apply_style() 把 savefig.bbox 設成 tight；改回 standard 才會輸出固定的 2000 × 1200 像素
plt.rcParams["savefig.bbox"] = "standard"
fig.savefig(OUT, dpi=200)
print("saved:", OUT)
