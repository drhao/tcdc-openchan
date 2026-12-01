# data.cdc.gov.tw API 筆記

以下內容是 2026-12-01 實際呼叫 API 驗證的結果。`scripts/tcdc.py` 已包好常用操作；只有在需要腳本沒提供的查詢時才直接打 API。直接呼叫時務必加 `rows=`/`fl=` 限制輸出，並用 `python3 -c` 或 `jq` 只取需要的欄位，不要把整包 JSON 印進 context（`package_search?rows=1000` 約 1.7 MB）。

## 站台

- CKAN 2.9.2（`/api/3/action/status_show`），預設語系 zh_TW，共 307 個資料集。
- 不需 API key。回應 `Content-Type: application/json;charset=utf-8`。
- 外掛含 `datastore`，但 777 個資源中只有 12 個 `datastore_active: true`，所以**不要依賴 `datastore_search`**，一律下載靜態檔。

## 回應外層

```json
{"help": "...", "success": true, "result": { ... }}
```

錯誤時 HTTP 狀態非 200（找不到是 404），內容為：

```json
{"help": "...", "success": false, "error": {"__type": "Not Found Error", "message": "找不到資料"}}
```

## package_search

`GET /api/3/action/package_search?q=登革熱&rows=20&start=0`

- `result` 的鍵：`count`、`results`（資料集陣列）、`sort`、`facets`、`search_facets`。
- `q` 是 Solr 查詢，空查詢用 `*:*`。空白分隔的多個詞是 AND（`流感 疫苗` 得 1 筆）。
- **中文是以相鄰兩字為單位索引、且彼此為 OR**：不加引號的 `流感疫苗` 會命中含「流感」或「疫苗」的 26 個資料集，`腸病毒` 會命中 80 個（含漢他病毒等）。加上雙引號變成詞組查詢才精確：`"腸病毒"` 得 12 個、`"新冠併發重症"` 得 11 個、`"流感疫苗"` 得 0 個。腳本的 `search` 預設就會把每個詞加引號再以 AND 串接；要傳原始 Solr 語法用 `search --raw`。
- 因為是兩字索引，單一個中文字的詞組（如 `"週"`）查不到任何東西。
- **後端在併發請求時偶爾會回傳 HTTP 200、`success: true` 但 `count: 0` 的空結果**（連 `q=*:*` 也是 0），稍後重試即恢復。直接打 API 得到 0 筆時，先用 `q=*:*&rows=0` 確認目錄總數不是 0 再下結論。腳本的 `search` 與 `topics` 已內建這個檢查。
- `q=c_title:流感` 這類指定自訂欄位的寫法**查不到**（自訂欄位未個別索引），用一般全文查詢即可。
- 篩選用 `fq`：`res_format:"CSV"`、`groups:"dengue"`、`organization:"eic"`，可用 `AND` 串接。
- 排序：`sort=metadata_modified desc`、`score desc`、`name asc`。
- Facet：`rows=0&facet.field=["groups","organization","res_format"]`，`result.search_facets.<field>.items[]` 內有 `name`、`display_name`、`count`。

## package_show

`GET /api/3/action/package_show?id=<name 或 id>`，`result` 即單一資料集物件，欄位與 `package_search` 的每個結果相同。

## 資料集物件：本站特有欄位

這個入口用 `scheming` 自訂了 schema，標準 CKAN 欄位很多是空的：

| 欄位 | 內容 |
|---|---|
| `name` | slug，例如 `aagstable-dengue`；也是資料集頁面 `/dataset/<name>` |
| `title` | **只是 slug 的重複，不是人類可讀標題** |
| `c_title` / `e_title` | 真正的中文 / 英文標題 |
| `cd_notes` / `ed_notes` | 中文 / 英文說明（標準的 `notes` 是 null） |
| `cm_notes` | 中文欄位清單（以「、」分隔） |
| `updated_freq` | `day`（252 個）、`year`、`month`、`week`、`once`、`non-scheduled` |
| `metadata_modified` | 目錄紀錄的修改時間，**不是資料檔更新時間** |
| `organization.name` / `.title` | 業管單位，如 `eic` / `01業務單位-疫情中心`（254 個資料集） |
| `groups[]` | 主題群組（`name`/`display_name`），約 1/3 的資料集沒有群組 |
| `tags[].name` | 標籤，中英混用 |
| `license_title` | 多為「創作共用，姓名標示(CC by 4.0)」 |
| `extras` | 只有少數資料集有，不要假設存在 |

## 資源物件

| 欄位 | 內容 |
|---|---|
| `url` | 檔案網址；723 個在 `od.cdc.gov.tw`，54 個在 `www.cdc.gov.tw/Uploads/`（一列全空的 JSON 樣板，不代表該資料集的 CSV 沒有資料） |
| `format` | `CSV`、`JSON`、`ZIP`、`GeoJSON`、`XML`；有一筆寫成「CSV UTF-8 (逗號分隔)(*.csv)檔」；部分標 ZIP 的其實是 `.7z` |
| `name` / `description` | 檔案標題與說明 |
| `size`、`last_modified`、`hash` | **大多為 null**；真實大小與時間要對 `url` 發 HEAD |
| `datastore_active` | 幾乎都是 false |

## od.cdc.gov.tw 靜態檔

- Apache 靜態檔，回應帶 `ETag`、`Last-Modified`、`Content-Length`、`Accept-Ranges: bytes`；`If-None-Match` 會正確回 304。
- 全部是 UTF-8。JSON 一律帶 BOM（`EF BB BF`）且為 CRLF 縮排格式；CSV 有的帶 BOM 有的沒有。
- JSON 是「物件陣列」，**所有值都是字串**（`"確定病例數": "1"`）；GeoJSON 是標準 `FeatureCollection`。
- `Last-Modified` 是 GMT；每日更新多在台灣時間早上 6–8 點，換算成台灣時間（UTC+8）後日期常會多一天。腳本顯示的都已換算。
- 同一資料 JSON 約為 CSV 的 6 倍大（登革熱月統計：CSV 1.4 MB / JSON 9.0 MB）。最大的 `Weekly_Age_County_Gender_19CoV.json` 約 224 MB。
- 部分路徑含中文與括號（如 `/as/01.疾病管制署公務預算(預算案)/105-預算案.zip`），請求前需對路徑做 percent-encoding。
- 傳染病統計表檔名規則（`<code>` 為疾病代碼，登革熱是 `061`）：
  - `eic/Age_County_Gender_<code>.csv|json` — 依發病日、月
  - `eic/Weekly_Age_County_Gender_<code>.csv|json` — 依發病日、週
  - `eic/Weekly_Confirmation_Age_County_Gender_<code>.csv|json` — 依個案研判日、週
  - 欄位：`確定病名, 發病年份, 發病月份(或發病週別), 縣市, 鄉鎮, 性別, 是否為境外移入, 年齡層, 確定病例數, 縣市別代碼, 鄉鎮別代碼`；少數疾病的欄位名稱不同（例如以 `建檔年份`、`非本國籍` 取代），以 `fetch` 印出的 schema 為準。
