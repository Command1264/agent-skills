# Google Routes CLI contract v2

## Commands

- `python scripts/google_routes.py capabilities`：不讀取 API key、不呼叫網路。
- `python scripts/google_routes.py credentials path`：只回報預設 secret file 路徑。
- `python scripts/google_routes.py credentials check`：離線驗證 secret file 與舊環境變數。
- `python scripts/google_routes.py credentials set`：從互動式隱藏輸入安全建立或更新 secret file。
- `python scripts/google_routes.py query`：由 stdin 讀取一個 UTF-8 query envelope（可含 BOM），
  stdout 僅輸出一個 JSON envelope，診斷只寫入 stderr。stdin 不是 UTF-8 時回傳 exit `2`、
  `invalid_input`、path `$`，不呼叫 Google API。

Credential commands 與 `capabilities` 都不呼叫 Google API。`credentials set` 不接受
`--api-key`、stdin key 欄位或自訂 credential path；完整契約見
[`credentials.md`](credentials.md)。

## Query envelope

直接起終點輸入遵循 [`../schemas/query-v1.schema.json`](../schemas/query-v1.schema.json)，
並使用 `summary` profile。多站輸入遵循
[`../schemas/query-v2.schema.json`](../schemas/query-v2.schema.json)，使用
`itinerary_summary` profile，以 2–12 個 ordered points 表示起點、0–10 個固定順序 stopovers
與終點。每個 location 必須且只能使用 `address` 或 `place_id`；label 只供本機結果對應，
不送給 Google。所有 object 都拒絕未知欄位。

`requests` 超過 20 筆時，envelope 必須帶 `confirmed_request_count`，值等於 `requests` 的筆數；
缺少、不是正整數或筆數不同時 exit `2`、`invalid_input`（`path` 為 `$.confirmed_request_count`），
不讀取 credential、不呼叫 API。20 筆以下可省略；有提供時同樣必須等於筆數。這個欄位只代表
呼叫者宣告使用者已確認該筆數，程式無法驗證使用者是否在場。`capabilities` 以
`unconfirmed_request_limit: 20` 與 `request_confirmation_field: "confirmed_request_count"` 公開此規則。

`DRIVE` 固定對應 `TRAFFIC_AWARE_OPTIMAL` 與 `BEST_GUESS`；`TWO_WHEELER` 固定對應
`TRAFFIC_AWARE`，不傳送 `trafficModel`。兩者都只請求主要建議路線。

## Result envelope

`summary` 輸出遵循 [`../schemas/result-v1.schema.json`](../schemas/result-v1.schema.json)；
`itinerary_summary` 遵循 [`../schemas/result-v2.schema.json`](../schemas/result-v2.schema.json)，
另提供不含地址的 point label／Place ID 與逐段 distance／duration。批次狀態：

- `success`：所有項目完整成功。
- `degraded`：沒有失敗，但至少一項含 Google `fallbackInfo`。
- `partial_success`：至少一項成功或降級，且至少一項失敗。
- `failure`：所有項目失敗。

每筆結果保留 `request_id`。兩個 profile 都不含 polyline、steps、viewport、route token、
完整地址或完整 provider response。

## Exit codes

| Code | 意義 |
| ---: | --- |
| `0` | 完整成功或 `capabilities` 成功 |
| `2` | CLI 用法、JSON、schema 或 credential 錯誤 |
| `3` | 降級或部分成功 |
| `4` | 所有 route requests 在有限重試後失敗 |

HTTP `429`、`5xx` 與網路錯誤最多重試兩次；其他 `4xx` 不重試。等待時間：

| 情況 | 第一次重試前 | 第二次重試前 |
| --- | ---: | ---: |
| `5xx`、網路錯誤 | 1 秒 | 2 秒 |
| `429` 且沒有 `Retry-After` | 30 秒 | 60 秒 |
| 回應含 `Retry-After` | 採用該值 | 採用該值 |

- `Retry-After` 超過 60 秒或不是有限數值時，不等待也不重試，直接回傳
  `retryable: true` 的錯誤，避免 CLI 看起來像卡住。負值視為 0。
- 同一批次中只要有一筆在重試後仍是 `429`，其後的 request 遇到 `429` 不再重試，
  每筆最多只送一次。
- 本機節流只限制單一 `query` 程序。不要平行或連續啟動多個 `query` 程序；需要多筆時
  合併成同一批次，並以 `rate_limit_qpm` 控制速度。`429` 代表 Google Cloud project 的
  實際 quota 低於目前速度，應降低 `rate_limit_qpm` 或到 Cloud Console 檢查 quota。
