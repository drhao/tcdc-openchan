# tcdc-opendata

讓 Claude Code 使用台灣衛生福利部疾病管制署（Taiwan CDC）開放資料的 Skill：在 [data.cdc.gov.tw](https://data.cdc.gov.tw) 目錄中搜尋資料集、取得 [od.cdc.gov.tw](https://od.cdc.gov.tw) 的檔案網址、下載到本地快取並輸出欄位 schema，再交給 pandas 分析。

非疾管署官方專案。

## 安裝

Skill 位於 `.claude/skills/tcdc-opendata/`。

- **在這個 repo 內使用**：clone 後在此資料夾開啟 Claude Code 即可。
- **所有專案都能用（建議）**：clone 後建立連結到個人的 skills 目錄，之後更新只要 `git pull`。

```bash
git clone https://github.com/drhao/tcdc-openchan ~/tcdc-openchan
```

```bash
mkdir -p ~/.claude/skills && ln -s ~/tcdc-openchan/.claude/skills/tcdc-opendata ~/.claude/skills/tcdc-opendata
```

- **只想複製一份**：`cp -r .claude/skills/tcdc-opendata ~/.claude/skills/`。這種方式不會自動更新，需要自己留意新版。

需要 Python 3.8 以上；腳本只用標準函式庫。分析階段建議安裝 pandas。

## 使用

安裝後直接用自然語言提問，例如：

- 今年高雄本土登革熱幾例？
- 畫出 2024–2026 類流感就診人次的趨勢圖
- 疾管署有沒有抗生素抗藥性的開放資料？
- 給我新冠併發重症週資料的 CSV 下載網址和欄位說明

也可以直接執行腳本：

```bash
python3 .claude/skills/tcdc-opendata/scripts/tcdc.py search 登革熱
```

```bash
python3 .claude/skills/tcdc-opendata/scripts/tcdc.py show aagstable-dengue
```

```bash
python3 .claude/skills/tcdc-opendata/scripts/tcdc.py fetch aagstable-dengue
```

| 指令 | 作用 |
|---|---|
| `search` | 搜尋資料集，可加 `--group`、`--org`、`--format` |
| `topics` | 列出主題群組、業管單位、格式與資料集數 |
| `show` | 資料集說明、欄位清單、每個檔案的網址與大小 |
| `fetch` | 下載到快取，輸出列數、涵蓋期間、欄位型別、樣本列與 pandas 載入片段 |
| `inspect` | 對本地檔案輸出同樣的 schema |
| `week` | 疾管署流行病學週與日期互換 |
| `cache` | 列出已快取的檔案 |
| `version` | 顯示版本；加 `--check` 檢查是否有新版 |

快取位置預設為 `~/.cache/tcdc-opendata`，可用環境變數 `TCDC_CACHE_DIR` 更改。

## 更新

怎麼知道有新版：

- 執行檢查指令，它會比對你安裝的版本與 GitHub 上的版本，並告訴你怎麼更新。也可以直接問 Claude「tcdc-opendata 是最新版嗎」。

```bash
python3 ~/.claude/skills/tcdc-opendata/scripts/tcdc.py version --check
```

- 在 GitHub 上對這個 repo 按 Watch → Custom → Releases，有新版本發布時會收到通知。
- 每一版改了什麼記在 [CHANGELOG.md](CHANGELOG.md)。

怎麼更新：用連結方式安裝的人在 clone 的資料夾執行 `git pull`；用複製方式安裝的人重新複製一次資料夾。更新後開新的 Claude Code session 才會載入新版。

## 圖表樣式

需要畫圖而沒有指定樣式時，這個 skill 會依 [epi-dataviz-styleguide](https://github.com/drhao/epi-dataviz-styleguide/tree/main/skill) 的 `epidemic-dataviz` skill 繪製。建議一併安裝該 skill（安裝方式見該 repo 的說明）；未安裝時 agent 會從該 repo 取得指引。

## 內容

```
.claude/skills/tcdc-opendata/
├── SKILL.md                  給 agent 的工作流程與資料特性
├── VERSION                   版本號
├── scripts/tcdc.py           搜尋、顯示、下載、檢視
├── references/datasets.md    各類資料集的欄位、涵蓋期間與已知陷阱
├── references/api-notes.md   CKAN API 回應格式與本站特有欄位
└── evals/                    7 個測試情境與檢核條件
```

## 測試

`evals/` 下每個資料夾是一個測試情境（使用者提問、預期結果、檢核條件）。Claude Code v2.1.269 以上可在 skill 目錄下執行，這會實際呼叫模型並計費：

```bash
claude plugin eval . --allow-tools Write,Edit,Bash
```

## 資料來源與授權

資料來自衛生福利部疾病管制署資料開放平台，各資料集的授權以平台標示為準（多為 CC BY 4.0 或 CC0），使用時請標示出處。資料為監測統計，近期數字仍可能回補修正。
