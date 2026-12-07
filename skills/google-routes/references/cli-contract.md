# Google Routes CLI contract v2

## Commands

- `python scripts/google_routes.py capabilities`：不讀取 API key、不呼叫網路。
- `python scripts/google_routes.py credentials path`：只回報預設 secret file 路徑。
- `python scripts/google_routes.py credentials check`：離線驗證 secret file 與舊環境變數。
- `python scripts/google_routes.py credentials set`：從互動式隱藏輸入安全建立或更新 secret file。
- `python scripts/google_routes.py query`：由 stdin 讀取一個 UTF-8 query envelope（可含 BOM），
  stdout 僅輸出一個 JSON envelope，診斷只寫入 stderr。stdin 不是 UTF-8 時回傳 exit `2`、
  `invalid_input`、path `$`，不呼叫 Google API。

每個命令都可加上 `--locale <tag>`（位置不限，也可寫成 `--locale=<tag>`），見下方「訊息語言」。

Credential commands 與 `capabilities` 都不呼叫 Google API。`credentials set` 不接受
`--api-key`、stdin key 欄位或自訂 credential path；完整契約見
[`credentials.md`](credentials.md)。

## 訊息語言

人類可讀的文字（error envelope 與每筆結果的 `message`、warnings 的 `message`、stderr 診斷）依下列
順序選擇語言：

1. `--locale <tag>` 參數。
2. 環境變數 `COMMAND1264_SKILLS_LOCALE`（本 Skill 庫共用）。
3. 預設 `zh-TW`。google-routes 沒有一般設定檔，所以沒有 config 層級。

支援的語言列在 `capabilities` 的 `locales`（目前 `en`、`zh-TW`），預設值在 `default_locale`。
語言代碼不分大小寫，`_` 等同 `-`；沒有完全相同的代碼時改用主要語言（`en-US` → `en`）。
找不到對應語言或該語言的訊息檔無效時，在 stderr 警告並改用預設語言，命令照常執行。
`--locale` 沒有值時回 exit `2`、`usage_error`。不會偵測作業系統語言。

語言不影響 `code`、`path`、JSON 欄位、schema version 或 exit code。訊息檔位於 `locales/<tag>.json`，
只含訊息模板。

## Query envelope

直接起終點輸入遵循 [`../schemas/query-v1.schema.json`](../schemas/query-v1.schema.json)，
並使用 `summary` profile。query v1 已 deprecated：仍可執行，輸出不變，但 stderr 會多一行警告；
最早 2027-02-02 起的 major 版本移除，請改用 2 個 points 的 v2。多站輸入遵循
[`../schemas/query-v2.schema.json`](../schemas/query-v2.schema.json)，使用
`itinerary_summary` profile，以 2–12 個 ordered points 表示起點、0–10 個固定順序 stopovers
與終點。每個 location 必須且只能使用 `address` 或 `place_id`；label 只供本機結果對應，
不送給 Google。所有 object 都拒絕未知欄位。

`requests` 超過 20 筆時，envelope 必須帶 `confirmed_request_count`，值等於 `requests` 的筆數；
缺少、不是正整數或筆數不同時 exit `2`、`invalid_input`（`path` 為 `$.confirmed_request_count`），
不讀取 credential、不呼叫 API。20 筆以下可省略；有提供時同樣必須等於筆數。這個欄位只代表
呼叫者宣告使用者已確認該筆數，程式無法驗證使用者是否在場。`capabilities` 以
`unconfirmed_request_limit: 20` 與 `request_confirmation_field: "confirmed_request_count"` 公開此規則。

`departure_time` 必須是含 `Z` 或 `±HH:MM` offset 的 RFC 3339 日期時間（例如
`2099-01-07T08:00:00+08:00`），且晚於現在；空白分隔、ISO basic 格式、省略秒數或沒有 offset 都回
exit `2`、`invalid_input`。送給 Google 的是換算成 UTC 的 `Z` 字串（例如 `2099-01-07T00:00:00Z`），
小數秒原樣保留。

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

Google 依 proto3 JSON 規則省略值為 0 的欄位；route 或 leg 缺少 `distanceMeters` 時輸出
`distance_meters: 0`，其他非負整數以外的值仍是 `invalid_provider_response`。

每筆結果保留 `request_id`。兩個 profile 都不含 polyline、steps、viewport、route token、
完整地址或完整 provider response。

### 每筆結果的欄位

`results` 的每一項是路線結果或錯誤結果，順序與 `requests` 相同。

| 欄位 | 路線結果 | 錯誤結果 | 說明 |
| --- | :---: | :---: | --- |
| `request_id` | ✓ | ✓ | 與輸入相同 |
| `status` | `success`／`degraded` | `error` | `degraded` 代表 Google 回傳了 fallback 路線 |
| `travel_mode` | ✓ | ✓ | `DRIVE` 或 `TWO_WHEELER` |
| `attempts` | ✓ | ✓ | 實際送出的 HTTP 次數，1–3 |
| `distance_meters` | ✓ | | 整數；Google 省略時為 `0` |
| `duration_seconds` | ✓ | | 含交通狀況的時間 |
| `static_duration_seconds` | ✓ | | 不含交通狀況的時間 |
| `warnings` | ✓ | | Google 回傳的警告文字 |
| `fallback` | ✓ | | `{"routing_mode", "reason"}`，沒有 fallback 時為 `null` |
| `origin_place_id`、`destination_place_id` | `summary` | | Google 回傳的 Place ID，可為 `null` |
| `points` | `itinerary_summary` | | 依序的 `{"label", "place_id"}`，2–12 個 |
| `legs` | `itinerary_summary` | | 每段 `{"from_label", "to_label", "distance_meters", "duration_seconds", "static_duration_seconds"}` |
| `error` | | ✓ | `{"code", "message", "retryable", "http_status"?}` |

## Error envelope

exit `2` 時 stdout 是一個遵循 [`../schemas/error-v1.schema.json`](../schemas/error-v1.schema.json)
的 error envelope：`{"schema_version": "1", "error": {"code", "message", "path"?}}`。`schema_version`
是 error envelope 自己的版本，query v1 與 v2 都是 `"1"`。`path` 是 JSON path（`$` 開頭），
`usage_error` 沒有 `path`。`message` 是給人看的繁體中文，不含 API key、地址或 provider 回應。

| `code` | 情況 |
| --- | --- |
| `usage_error` | 命令不是 `capabilities`、`credentials path`／`check`／`set` 或 `query` |
| `invalid_input` | stdin 不是 UTF-8 JSON，或 envelope 不符合 query schema |
| `credential_file_not_found`、`credential_file_invalid`、`credential_file_not_regular`、`credential_file_permissions_unsafe`、`credential_file_too_large` | secret file 缺少或不安全，見 [`credentials.md`](credentials.md) |
| `credential_interactive_required`、`credential_update_failed` | `credentials set` 無法在互動式終端建立或更新檔案 |
| `legacy_api_key_environment_variable` | 仍設定已停用的 `GOOGLE_MAPS_API_KEY` |

單筆 route 的錯誤不使用 error envelope，而是在 result envelope 的該筆結果中以 `status: "error"`
回報。

## Exit codes

| Code | 意義 |
| ---: | --- |
| `0` | `query` 完整成功，或 `capabilities`、`credentials path`／`check`／`set` 成功 |
| `2` | CLI 用法、JSON、schema 或 credential 錯誤；Python 低於 3.11 時任何命令都以此結束，stderr 為 `python_version_unsupported` 說明，stdout 為空 |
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
