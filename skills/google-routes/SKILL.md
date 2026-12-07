---
name: google-routes
description: 使用 Google Routes API 查詢明確起點、終點、固定順序停靠點與未來出發時間的汽車或機車路線，並輸出穩定、最小化的總計或分段結果。當使用者需要單筆或批次 Route API 查詢、任意端點、多站路線、交通時間、距離、交通感知預測，或其他 Skill 需要路線查詢能力時使用；需要工作日展開、通勤設定檔的命名地點（Named Locations）、平均通勤或行程排序時改用 commute-analyzer。
---

# Google Routes

以帶版本的 JSON CLI 執行可重現的 Compute Routes 查詢。CLI 擁有輸入驗證、
Google request mapping、主動節流、有限重試與 response 正規化；Agent 不自行拼接
HTTP request，也不解析 Google 原始 response。

## 執行流程

1. 確認使用者提供每筆查詢的起點、終點、`DRIVE` 或 `TWO_WHEELER`，以及包含
   UTC offset 的未來 `departure_time`。位置可使用 `address` 或 `place_id`，優先沿用
   使用者已有的 Place ID。多站路線另確認依序排列的停靠點與每一點的非敏感 label。
   - 使用者沒給 UTC offset，或只說「明天」「下週一」這類相對日期時，問使用者確切日期與
     offset；不得從系統時區或目前日期推斷。
   - 時間已經過去時停止並請使用者提供新的時間，不自行改成下一個相同時刻。
2. 從本 Skill 目錄執行 `python scripts/google_routes.py capabilities`。Python 低於 3.11 時
   它以 exit `2` 結束，stderr 出現 `python_version_unsupported`；請使用者改用 3.11 以上的
   Python。contract、schema、mode 或 profile 不相容時，停止並說明不相容項目。
3. 執行 `python scripts/google_routes.py credentials check`。若 secret file 尚未建立，請使用者在
   自己的終端執行 `python scripts/google_routes.py credentials set`；不要要求使用者把 key 貼進
   對話、命令參數、Issue 或一般 log。格式、路徑與遷移方式見
   [`references/credentials.md`](references/credentials.md)。
4. 使用 [`schemas/query-v2.schema.json`](schemas/query-v2.schema.json) 與 `itinerary_summary`；
   直接起終點就是只有 2 個 points 的 v2。query v1（`summary`）已 deprecated，仍可執行但會在
   stderr 印出警告，最早 2027-02-02 起的 major 版本移除。
   query v2 每條路線必須有 2–12 個 ordered points，第一點是起點、最後一點是終點，
   中間最多 10 點且全部是固定順序 stopover。`rate_limit_qpm` 預設為 `60`。
   `request_id` 與 label 會出現在結果與 log 中，使用不含地址、人名的代號（例如 `r1`、`學校`）。
5. 在任何外部呼叫前顯示 request 數、交通模式、profile、每條路線的中途點數、最多兩次重試、
   推定 SKU 與本機 QPM。`DRIVE` 目前推定為 Compute Routes Pro，`TWO_WHEELER` 推定為
   Compute Routes Enterprise；仍以使用者當下的 Cloud Console 為準。
6. request 數不超過 20 時，在顯示預覽後執行。超過 20 時，程式要求 envelope 帶
   `confirmed_request_count`，且必須等於實際 request 數，否則 exit `2`、不呼叫 API。
   只有使用者看過這次的筆數、模式與推定 SKU，並明確同意後，才填入這個欄位；使用者
   只說「直接跑」時仍要先顯示筆數並等待同意。不得為了繞過上限而把批次拆成多個 20 筆以下的
   `query`。輸入改變後重新預覽與確認。
7. 將 UTF-8 JSON 由 stdin 傳給 `python scripts/google_routes.py query`。含地址或 Place ID 的
   request 檔放在私人工作目錄（Windows 為
   `%USERPROFILE%\.local\share\command1264-skills\google-routes\work\`，
   其他平台為 `~/.local/share/command1264-skills/google-routes/work/`），不得放在 repository、
   Skill 目錄或目前工作目錄；查詢完成且使用者不需要保留時刪除。一次只執行一個
   `query` 程序：本機節流只在單一程序內有效，多筆路線應合併成同一批次。保存 stdout 的
   JSON 時使用使用者指定的位置；未指定時不要在 repository 建立結果檔。
8. 依 exit code 與每筆 `request_id` 檢查結果。`degraded` 的 fallback 路線應保留並
   清楚標示，但不得描述成完整成功；批次中的成功項目不因其他項目失敗而丟棄。
   錯誤含 `http_status: 429` 時，告訴使用者 Google Cloud project 的 quota 不足，建議降低
   `rate_limit_qpm` 或到 Cloud Console 查看 Routes API quota；不要立即重跑同一批次。
   重試等待規則見 [`references/cli-contract.md`](references/cli-contract.md)。
9. 向使用者呈現距離、含交通時間、靜態時間、warnings、fallback 與 Place ID。
   `itinerary_summary` 另依 ordered point labels 呈現每段 leg。預設不重述完整地址，
   不輸出 API key 或 provider raw response。

完成條件：每個 request 都有同一 `request_id` 的結構化結果，成功、降級與失敗均已
分開說明，且所有付費呼叫都在已預覽的批次範圍內。

## CLI

從 Skill 根目錄執行：

```powershell
python scripts/google_routes.py capabilities
python scripts/google_routes.py credentials path
python scripts/google_routes.py credentials check
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$work = "$env:USERPROFILE\.local\share\command1264-skills\google-routes\work"
Get-Content -Raw -Encoding UTF8 "$work\request.json" | python scripts/google_routes.py query
```

Windows PowerShell 5.1 預設把 pipe 內容轉成 ASCII，中文會變成 `?` 且無法偵測，所以
pipe 前先設定 `$OutputEncoding`。跨平台 shell 可使用等價的 stdin pipe，例如
`python scripts/google_routes.py query < ~/.local/share/command1264-skills/google-routes/work/request.json`。完整欄位與 exit code 見
[`references/cli-contract.md`](references/cli-contract.md)，可從
[`examples/query.json`](examples/query.json) 或
[`examples/itinerary-query.json`](examples/itinerary-query.json) 建立輸入。

訊息預設為繁體中文。使用者用英文溝通時加上 `--locale en`（或設定環境變數
`COMMAND1264_SKILLS_LOCALE=en`）；只改變 `message` 與 stderr 的文字，`code`、`path`、JSON 欄位與
exit code 不變，所以判斷結果時一律看 `code`，不要比對訊息文字。
沒有指定語言時，stderr 會多一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文。看到通知時，依使用者溝通的語言建議用 `--locale` 或環境變數固定語言；不必每次都轉述通知。

## Google Cloud 前置

真實查詢需要使用者自己的 Google Cloud project：

- 已啟用 billing 與 Routes API。
- key 限制為 Routes API；適合時再加上來源 IP application restriction。
- key 只保存於 `google-routes` v2 的使用者層級 TOML secret file；不支援環境變數 fallback。
- 由 Cloud Console 檢查實際 quota、費用與告警；本 Skill 的 60 QPM 只是本機上限。

首次發布或 provider contract 疑似改變時，先依
[`references/provider-contract.md`](references/provider-contract.md) 重新查閱官方文件，
不要把本文件記錄的 quota 或欄位當成永久不變。

維護者發布用的真實 API smoke 見 [`references/smoke-test.md`](references/smoke-test.md)；
一般查詢不使用 smoke runner。

## 停止條件

- 輸入缺欄位、型別錯誤、未知欄位、重複 `request_id` 或 schema 不相容。
- itinerary 少於 2 點、超過 12 點，或要求自動最佳化、pass-through `via` 或其他未支援
  waypoint modifier。
- `departure_time` 不是含明確 offset 的未來時間。
- secret file 缺少、無效、權限不安全、仍存在舊 `GOOGLE_MAPS_API_KEY`，或 endpoint 不是
  本 Skill 固定的 Google Routes HTTPS endpoint。
- 超過 20 筆但尚未取得使用者對相同批次筆數的明確確認，或 `confirmed_request_count`
  與實際 request 數不同。
