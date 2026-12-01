#!/usr/bin/env python3
"""build_site.py - regenerate docs/index.html (the GitHub Pages site) from docs/demos/*.json.

  python3 tools/build_site.py

Standard library only. Each demo is docs/demos/<name>.png + <name>.json (+ demos/<name>.py,
the script that drew it). Edit ORDER below to change which demos appear and in what order.
"""

import datetime
import html
import json
import os
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMOS = os.path.join(ROOT, "docs", "demos")
REPO = "https://github.com/drhao/tcdc-openchan"
STYLEGUIDE = "https://github.com/drhao/epi-dataviz-styleguide"
ORDER = [
    "severe-flu-monthly",
    "ili-weekly-yoy",
    "dengue-2023-epicurve",
    "dengue-2023-county-ranking",
    "dengue-2023-age-sex-pyramid",
    "enterovirus-visits-heatmap",
]

PROMPTS = [
    "今年高雄本土登革熱幾例？",
    "最近四週腸病毒就診人次，跟去年同期比是增加還是減少？",
    "畫出近五年流感併發重症每月病例數的趨勢圖",
    "疾管署有沒有抗生素抗藥性的開放資料？有哪些欄位？",
    "給我新冠併發重症週資料的 CSV 下載網址和欄位說明",
    "2015 年登革熱流行高峰在第幾週？對應的日期是？",
]

STEPS = [
    ("找資料集", "在目錄約 300 個資料集中搜尋，分辨確定病例、健保就診、急診監測等不同來源。"),
    ("看檔案", "列出資料集說明、欄位與每個檔案的網址、大小、更新時間。"),
    ("下載與檢視", "下載到本機快取，只把列數、涵蓋期間、欄位型別與幾列樣本交給 agent，不把整包資料塞進對話。"),
    ("分析與畫圖", "用 pandas 在本機彙總，需要圖表時依疫情資料視覺化指引繪製。"),
]

KNOWS = [
    ("週別不是 ISO 週", "現行算法是週日到週六、包含 1 月 4 日的那週為第 1 週；2009 年以前是另一套。換算結果與官方年週對照表逐日一致。"),
    ("同一種病有好幾種數字", "確定病例、健保就診人次、急診就診人次量的是不同東西，選錯會差上千倍。"),
    ("定義會變", "COVID-19 前後有三種通報定義，不能接成同一條線。"),
    ("「沒有資料」有好幾種樣子", "只有表頭的檔案、空白樣板、久未更新的檔案，各自代表不同意思。"),
]

CSS = """
:root{--bg:#fbfcfb;--card:#fff;--ink:#22281f;--muted:#5d675b;--line:#e2e6e1;--accent:#4f6f4a;--accent-soft:#eef3ed;--code:#f3f5f2}
@media (prefers-color-scheme:dark){:root{--bg:#151815;--card:#1d211d;--ink:#e9ece8;--muted:#a3ad9f;--line:#2f352e;--accent:#9dbb97;--accent-soft:#232a22;--code:#232823}}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.75 "Noto Sans TC","PingFang TC","Microsoft JhengHei","Heiti TC",system-ui,sans-serif;-webkit-text-size-adjust:100%}
a{color:var(--accent)}
.wrap{max-width:1040px;margin:0 auto;padding:0 20px}
header.hero{padding:72px 0 44px;border-bottom:1px solid var(--line)}
.eyebrow{font-size:14px;letter-spacing:.08em;color:var(--muted);margin:0 0 10px}
h1{font-size:clamp(30px,5.2vw,46px);line-height:1.25;margin:0 0 16px;letter-spacing:.01em}
.lede{font-size:clamp(17px,2.2vw,20px);color:var(--muted);max-width:44em;margin:0 0 26px}
.actions{display:flex;flex-wrap:wrap;gap:12px}
.btn{display:inline-block;padding:10px 20px;border-radius:8px;text-decoration:none;font-weight:600;border:1px solid var(--accent)}
.btn.primary{background:var(--accent);color:var(--bg)}
.btn.ghost{color:var(--accent)}
section{padding:52px 0;border-bottom:1px solid var(--line)}
h2{font-size:clamp(22px,3vw,28px);margin:0 0 8px}
.sub{color:var(--muted);margin:0 0 26px;max-width:46em}
.grid{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(230px,1fr))}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px}
.tile h3{font-size:17px;margin:0 0 6px}
.tile p{margin:0;color:var(--muted);font-size:15.5px;line-height:1.7}
.num{display:inline-block;width:28px;height:28px;line-height:28px;text-align:center;border-radius:50%;background:var(--accent-soft);color:var(--accent);font-weight:700;font-size:14px;margin-bottom:8px}
ul.prompts{list-style:none;padding:0;margin:0;display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
ul.prompts li{background:var(--accent-soft);border-radius:14px 14px 14px 4px;padding:12px 16px;font-size:16px}
.demo{background:var(--card);border:1px solid var(--line);border-radius:14px;margin:0 0 28px;overflow:hidden}
.demo .ask{padding:18px 22px 4px}
.demo .ask span{display:inline-block;background:var(--accent-soft);border-radius:14px 14px 14px 4px;padding:9px 15px;font-size:16px}
.demo .ask small{display:block;color:var(--muted);font-size:13px;margin:0 0 6px}
.demo a.img{display:block;background:#fff;margin:14px 0 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.demo img{display:block;width:100%;height:auto}
.demo .body{padding:16px 22px 20px}
.demo h3{font-size:19px;margin:0 0 6px}
.demo p{margin:0 0 10px}
.meta{font-size:14px;color:var(--muted);margin:0 0 4px}
.meta code{font-size:13px}
pre{background:var(--code);border:1px solid var(--line);border-radius:10px;padding:14px 16px;overflow-x:auto;font-size:14.5px;line-height:1.6;margin:10px 0 18px}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:var(--code);padding:1px 5px;border-radius:4px;font-size:.9em}
pre code{background:none;padding:0}
.note{color:var(--muted);font-size:15.5px}
footer{padding:34px 0 60px;color:var(--muted);font-size:14.5px}
"""


def esc(text):
    return html.escape(str(text), quote=True)


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


CATALOG = "https://data.cdc.gov.tw/dataset/"


def csv_links():
    """{dataset name: [CSV file URLs]} from the upstream-check baseline."""
    path = os.path.join(ROOT, "tools", "baseline.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        datasets = json.load(f).get("datasets", {})
    return {name: [r.split(" ", 1)[1] for r in info.get("resources", []) if r.startswith("CSV ")]
            for name, info in datasets.items()}


def source_links(d, files):
    """Each dataset as a link to its catalog page plus the CSV file(s) the chart was drawn from."""
    parts = []
    for name in d.get("datasets", []):
        item = '<a href="%s%s"><code>%s</code></a>' % (CATALOG, esc(name), esc(name))
        urls = files.get(name, [])
        if len(urls) == 1:
            item += '（<a href="%s">CSV 檔</a>）' % esc(urls[0])
        parts.append(item)
    for extra in d.get("extra_sources", []):
        parts.append('<a href="%s">%s</a>' % (esc(extra["url"]), esc(extra["label"])))
    return "、".join(parts)


def demo_card(name, files):
    with open(os.path.join(DEMOS, name + ".json"), encoding="utf-8") as f:
        d = json.load(f)
    width, height = png_size(os.path.join(DEMOS, name + ".png"))
    datasets = source_links(d, files)
    script = "%s/blob/main/demos/%s.py" % (REPO, name)
    return """
<article class="demo" id="{name}">
  <div class="ask"><small>對 agent 說</small><span>{prompt}</span></div>
  <a class="img" href="demos/{name}.png"><img src="demos/{name}.png" width="{w}" height="{h}" loading="lazy" alt="{alt}"></a>
  <div class="body">
    <h3>{title}</h3>
    <p>{finding}</p>
    <p class="meta">使用的資料：{datasets}</p>
    <p class="meta">{basis}｜{through}｜<a href="{script}">繪圖程式</a></p>
  </div>
</article>""".format(name=esc(name), prompt=esc(d["prompt"]), w=width, h=height,
                    alt=esc(d["title"]), title=esc(d["title"]),
                    finding=esc(d["finding"]), datasets=datasets, basis=esc(d.get("date_basis", "")),
                    through=esc(d.get("data_through", "")), script=esc(script))


def main():
    with open(os.path.join(ROOT, ".claude", "skills", "tcdc-opendata", "VERSION")) as f:
        version = f.read().strip()
    names = [n for n in ORDER if os.path.exists(os.path.join(DEMOS, n + ".json"))
             and os.path.exists(os.path.join(DEMOS, n + ".png"))]
    built = datetime.date.today().isoformat()
    files = csv_links()
    tiles = "".join('<div class="tile"><h3>%s</h3><p>%s</p></div>' % (esc(t), esc(p)) for t, p in KNOWS)
    steps = "".join('<div class="tile"><span class="num">%d</span><h3>%s</h3><p>%s</p></div>'
                    % (i, esc(t), esc(p)) for i, (t, p) in enumerate(STEPS, 1))
    prompts = "".join("<li>%s</li>" % esc(p) for p in PROMPTS)
    page = """<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>tcdc-opendata：讓 AI agent 使用疾管署開放資料</title>
<meta name="description" content="一個 Agent Skill：搜尋台灣疾病管制署開放資料、下載並檢視資料檔、用 pandas 分析與繪圖。">
<meta property="og:title" content="tcdc-opendata：讓 AI agent 使用疾管署開放資料">
<meta property="og:description" content="用一句話問台灣的傳染病監測數據，agent 會找到正確的資料集、下載、分析並畫圖。">
<meta property="og:image" content="demos/{first}.png">
<style>{css}</style>
</head>
<body>
<header class="hero"><div class="wrap">
  <p class="eyebrow">AGENT SKILL</p>
  <h1>用一句話，問台灣的傳染病監測數據</h1>
  <p class="lede">tcdc-opendata 是一個 Agent Skill，適用於支援 Agent Skills 格式的工具（Claude Code 等），讓 AI agent 能使用衛生福利部疾病管制署的開放資料：找到正確的資料集、下載、分析，並畫出符合疫情資料視覺化指引的圖表。</p>
  <div class="actions">
    <a class="btn primary" href="#install">安裝</a>
    <a class="btn ghost" href="#demos">看示範</a>
    <a class="btn ghost" href="{repo}">GitHub</a>
  </div>
</div></header>

<section><div class="wrap">
  <h2>可以這樣問</h2>
  <p class="sub">安裝後直接用自然語言提問，不需要記資料集名稱或指令。</p>
  <ul class="prompts">{prompts}</ul>
</div></section>

<section id="demos"><div class="wrap">
  <h2>示範</h2>
  <p class="sub">以下每張圖都是由這個 skill 從開放資料產生的：一句提問、取得的圖，以及從資料讀出的重點。數字為製圖當時的資料，近期數字之後仍會回補修正。點圖可看原尺寸。</p>
  {cards}
</div></section>

<section><div class="wrap">
  <h2>它怎麼運作</h2>
  <p class="sub">資料留在你的電腦上，對話裡只放摘要。</p>
  <div class="grid">{steps}</div>
</div></section>

<section><div class="wrap">
  <h2>它知道哪些容易出錯的地方</h2>
  <p class="sub">開放資料的檔案本身不難讀，難的是讀對。這些是實測整理出來、寫進 skill 的知識。</p>
  <div class="grid">{tiles}</div>
</div></section>

<section id="install"><div class="wrap">
  <h2>安裝</h2>
  <p class="sub">需要一個支援 Agent Skills 格式、能在本機執行指令的 agent 工具（例如 Claude Code），以及 Python 3.8 以上；分析與繪圖建議安裝 pandas 與 matplotlib。電腦要能連到疾管署的開放資料主機，也就是要在台灣的網路環境使用。</p>
  <p>取得專案：</p>
  <pre><code>git clone {repo} ~/tcdc-openchan</code></pre>
  <p>連結到工具的 skills 目錄，之後更新只要在專案資料夾執行 <code>git pull</code>。以下以 Claude Code 為例，其他工具請換成該工具的 skills 目錄：</p>
  <pre><code>mkdir -p ~/.claude/skills &amp;&amp; ln -s ~/tcdc-openchan/.claude/skills/tcdc-opendata ~/.claude/skills/tcdc-opendata</code></pre>
  <p>確認是否為最新版：</p>
  <pre><code>python3 ~/.claude/skills/tcdc-opendata/scripts/tcdc.py version --check</code></pre>
  <p class="note">圖表樣式依 <a href="{styleguide}">epi-dataviz-styleguide</a> 的 <code>epidemic-dataviz</code> skill 繪製，建議一併安裝。</p>
</div></section>

<section><div class="wrap">
  <h2>回報問題與建議</h2>
  <p>發現數字不對、說明與資料不符、腳本出錯，或有想加的功能，請到 <a href="{repo}/issues/new/choose">GitHub Issues</a> 回報。Agent 在使用過程中發現 skill 本身的問題時，會擬好一則不含你的提問與資料的回報，經你同意才送出。</p>
</div></section>

<section><div class="wrap">
  <h2>資料來源與聲明</h2>
  <p>資料來自<a href="https://data.cdc.gov.tw">衛生福利部疾病管制署資料開放平台</a>，各資料集的授權以平台標示為準，使用時請標示出處。每張示範圖下方列有所用資料集的頁面與檔案連結。</p>
  <p>週別定義依疾管署<a href="https://nidss.cdc.gov.tw/Home/FAQContent">傳染病統計資料查詢系統常見問題</a>與官方<a href="https://nidss.cdc.gov.tw/config/DIM_CAL.csv">年週對照表</a>。</p>
  <p class="note">這是一個非官方的工具專案，不代表疾病管制署的立場。內容為監測統計，不能作為個人醫療建議的依據；正式數據與說明請以疾管署公布為準。</p>
</div></section>

<footer><div class="wrap">
  tcdc-opendata {version}｜頁面產生於 {built}｜<a href="{repo}">原始碼</a>｜<a href="{repo}/blob/main/CHANGELOG.md">更新紀錄</a>｜<a href="{repo}/blob/main/LICENSE">授權條款</a>（可使用與原樣分享，不得散布修改版）
</div></footer>
</body>
</html>
""".format(css=CSS, repo=REPO, styleguide=STYLEGUIDE, prompts=prompts,
           cards="".join(demo_card(n, files) for n in names), steps=steps, tiles=tiles,
           version=esc(version), built=built, first=esc(names[0]) if names else "")
    out = os.path.join(ROOT, "docs", "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    open(os.path.join(ROOT, "docs", ".nojekyll"), "w").close()
    print("wrote %s with %d demos: %s" % (out, len(names), ", ".join(names)))


if __name__ == "__main__":
    main()
