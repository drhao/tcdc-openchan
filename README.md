# tcdc-opendata

讓 AI agent 使用台灣衛生福利部疾病管制署（Taiwan CDC）開放資料的 Agent Skill，適用於支援 Agent Skills 格式的工具（Claude Code 等）：在 [data.cdc.gov.tw](https://data.cdc.gov.tw) 目錄中搜尋資料集、取得 [od.cdc.gov.tw](https://od.cdc.gov.tw) 的檔案網址、下載到本地快取並輸出欄位 schema，再交給 pandas 分析。

介紹與示範圖表：<https://drhao.github.io/tcdc-openchan/>

非疾管署官方專案。

## 安裝

Skill 位於 `.claude/skills/tcdc-opendata/`。

以下以 Claude Code 為例；其他支援 Agent Skills 格式的工具，把 `.claude/skills/tcdc-opendata` 這個資料夾放到（或連結到）該工具的 skills 目錄即可。目前只在 Claude Code 上實測過。

- **在這個 repo 內使用**：clone 後在此資料夾開啟 Claude Code 即可。
- **所有專案都能用（建議）**：clone 後建立連結到個人的 skills 目錄，之後更新只要 `git pull`。

```bash
git clone https://github.com/drhao/tcdc-openchan ~/tcdc-openchan
```

```bash
mkdir -p ~/.claude/skills && ln -s ~/tcdc-openchan/.claude/skills/tcdc-opendata ~/.claude/skills/tcdc-opendata
```

- **只想複製一份**：`cp -r .claude/skills/tcdc-opendata ~/.claude/skills/`。這種方式不會自動更新，需要自己留意新版。

需要一個能在本機執行指令的 agent 工具與 Python 3.8 以上；腳本只用標準函式庫，也可以不透過 agent、直接在終端機使用。分析階段建議安裝 pandas。

疾管署的開放資料主機不接受部分境外網路的連線（實測美國的雲端機器連不上），所以這個 skill 要在能連到 `data.cdc.gov.tw` 的網路環境使用，例如在台灣的電腦上；在境外的雲端環境執行會逾時。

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
| `feedback` | 顯示回報問題的網址與需要附上的版本資訊 |

快取位置預設為 `~/.cache/tcdc-opendata`，可用環境變數 `TCDC_CACHE_DIR` 更改。

## 更新

怎麼知道有新版：

- 執行檢查指令，它會比對你安裝的版本與 GitHub 上的版本，並告訴你怎麼更新。也可以直接問 agent「tcdc-opendata 是最新版嗎」。

```bash
python3 ~/.claude/skills/tcdc-opendata/scripts/tcdc.py version --check
```

- 在 GitHub 上對這個 repo 按 Watch → Custom → Releases，有新版本發布時會收到通知。
- 每一版改了什麼記在 [CHANGELOG.md](CHANGELOG.md)。

怎麼更新：用連結方式安裝的人在 clone 的資料夾執行 `git pull`；用複製方式安裝的人重新複製一次資料夾。更新後要開新的 session 才會載入新版。

## 回報問題與建議

發現腳本出錯、數字不對、說明與資料不符，或有想加的功能，請到 [Issues](https://github.com/drhao/tcdc-openchan/issues/new/choose) 選擇表單回報。回報時請附上版本資訊：

```bash
python3 ~/.claude/skills/tcdc-opendata/scripts/tcdc.py feedback
```

Agent 在使用這個 skill 的過程中如果發現 skill 本身的問題，會在回覆最後告訴你，並擬好一則不含你的提問與資料的回報內容；經你同意後才會以你的 GitHub 帳號送出（標籤 `agent-feedback`），不會自動回傳任何資訊。也歡迎直接送 pull request（條款見 [LICENSE](LICENSE)）。

## 圖表樣式

需要畫圖而沒有指定樣式時，這個 skill 會依 [epi-dataviz-styleguide](https://github.com/drhao/epi-dataviz-styleguide/tree/main/skill) 的 `epidemic-dataviz` skill 繪製。建議一併安裝該 skill（安裝方式見該 repo 的說明）；未安裝時 agent 會從該 repo 取得指引。

## 示範

`demos/` 有六支繪圖程式，各自產生 `docs/demos/` 下的一張圖：流感併發重症每月趨勢、類流感就診人次同期比較、2023 年登革熱流行曲線、縣市排名、年齡性別金字塔、腸病毒就診人次熱力圖。每支程式開頭寫明要先執行哪個 `tcdc.py fetch` 指令。色票來自圖表樣式指引的 clone（見上一節），不隨本專案散布。

## 內容

```
.claude/skills/tcdc-opendata/     skill 本體（安裝時只需要這個資料夾）
├── SKILL.md                      給 agent 的工作流程與資料特性
├── VERSION                       版本號
├── scripts/tcdc.py               搜尋、顯示、下載、檢視、週別換算
├── references/datasets.md        各類資料集的欄位、涵蓋期間與已知陷阱
├── references/all-datasets.md    自動產生的全部資料集索引
├── references/api-notes.md       CKAN API 回應格式與本站特有欄位
└── evals/                        20 個測試情境與檢核條件
demos/                            示範圖表的繪圖程式
docs/                             介紹網頁（GitHub Pages）與示範圖
tools/check_upstream.py           檢查疾管署網站是否有會影響 skill 的變動
tools/baseline.json               上述檢查的比對基準
tools/build_site.py               重新產生 docs/index.html
tools/sweep_datasets.py           全部資料集的機械檢查，並產生資料集索引
.github/workflows/                上游檢查的 workflow（手動觸發；排程見「維護」）
```

## 維護：檢查上游變動

開放資料網站隨時可能增刪資料集、改欄位或停止更新某個檔案。`tools/check_upstream.py` 會把現況與基準比對並印出報告，不呼叫模型、只連到 `*.cdc.gov.tw`：

```bash
python3 tools/check_upstream.py
```

它檢查：目錄是否正常回應、資料集與檔案的增減、每個 CSV 的欄位名稱（只抓檔頭，不下載整個檔案）、幾個代表性檔案的類別值（新代碼、新年齡分組、地名寫法）、每日更新的檔案是否仍在更新、週別換算是否仍與官方年週對照表一致、搜尋行為是否改變。結束碼 0 表示沒有需要處理的變動，1 表示有，2 表示檢查本身無法執行。

這項檢查要從台灣的網路執行。實測（2026-12-01）GitHub 代管的機器（位於美國）連不上 `data.cdc.gov.tw` 與 `od.cdc.gov.tw`，所以 `.github/workflows/upstream-check.yml` 的每週排程目前是關閉的，只保留手動觸發；若有在台灣的 self-hosted runner，把檔案裡註解掉的排程還原即可，它會在有變動時開一個標籤為 `upstream-change` 的 issue。

要在台灣的電腦上定期執行，可用 `tools/run_weekly_check.sh`：它執行檢查、把結果記到 `~/Library/Logs/tcdc-upstream-check.log`，有需要處理的變動時用 GitHub CLI 開（或更新）一個標籤為 `upstream-change` 的 issue。在 macOS 上用 launchd 排程時，專案要放在「文件」「桌面」「下載」以外的位置（例如另外 clone 一份到 `~/Library/Application Support/`），否則系統的隱私保護會擋下背景工作讀取腳本。

`tools/sweep_datasets.py` 是更完整的版本：用 skill 自己的腳本把目錄裡每個資料集的 CSV 都下載檢視一遍，列出解析失敗或異常的檔案，並重新產生 `references/all-datasets.md`（全部資料集的列數、涵蓋期間與欄位索引）。需要幾分鐘。

```bash
python3 tools/sweep_datasets.py
```

依報告更新 skill 之後，重建基準並提交：

```bash
python3 tools/check_upstream.py --update-baseline
```

示範圖或說明文字更新後，重新產生網頁：

```bash
python3 tools/build_site.py
```

## 測試

`evals/` 下每個資料夾是一個測試情境（使用者提問、預期結果、檢核條件）。Claude Code v2.1.269 以上可在 skill 目錄下執行，這會實際呼叫模型並計費：

```bash
claude plugin eval . --allow-tools Write,Edit,Bash
```

## 授權

可以免費下載、安裝、使用，也可以原封不動地分享；為了自己使用而修改也可以。**未經同意不得散布修改過的版本**。想修正或改進，請用 issue 或 pull request 提出。完整條款見 [LICENSE](LICENSE)。

## 資料來源與授權

資料來自衛生福利部疾病管制署資料開放平台，各資料集的授權以平台標示為準（多為 CC BY 4.0 或 CC0），使用時請標示出處。資料為監測統計，近期數字仍可能回補修正。
