# CLI contract v2.0.0

CLI 使用 Python 3.11+、UTF-8 JSON 與 stdin/stdout。stdout 永遠只有一個 JSON value；非 ASCII 字元
使用標準 JSON escape，避免 Windows native pipe 與 Console code page 不一致時破壞 JSON；解析後仍為
原始 Unicode 文字。人類可讀診斷只寫 stderr。`commute-analyzer` 不讀取或傳遞 Google API key。

## 版本

各版本號彼此獨立，`capabilities` 會全部列出：

| 版本 | 目前值 | 何時改變 |
| --- | --- | --- |
| `skill_version` | `2.3.0` | 每次發布有變更時，見 `CHANGELOG.md` |
| `cli_contract_version` | `2.0.0` | 命令、參數、exit code 或錯誤碼不相容改變時升 major |
| config／plan request schema | `1`、`2` | 檔案格式改變時新增版本，`capabilities` 列出仍接受的版本 |
| plan／result schema | `2` | 同上；plan v1 已不接受，需重新執行 `plan` |
| `analysis_contract_version`（result 內） | `2.0.0` | 統計方法或 result 欄位意義改變時 |

`required_google_routes` 是另一個軸：它描述需要的 google-routes 能力，不是本 Skill 的版本。

## 訊息語言

每個命令都可加上 `--locale <tag>`（位置不限，也可寫成 `--locale=<tag>`）。人類可讀的文字（error 的
`message`、stderr 診斷與 Markdown 報告）依下列順序選擇語言：

1. `--locale <tag>` 參數。
2. 環境變數 `COMMAND1264_SKILLS_LOCALE`（本 Skill 庫共用）。
3. config v2 的選填欄位 `locale`。`plan --config PATH` 讀該檔，其他命令讀預設位置的 config；
   config 不存在或無法讀取時略過這一層，不讓命令失敗。
4. 預設 `zh-TW`。

支援的語言列在 `capabilities` 的 `locales`（目前 `en`、`zh-TW`），預設值在 `default_locale`。
語言代碼不分大小寫，`_` 等同 `-`；沒有完全相同的代碼時改用主要語言（`en-US` → `en`）。
找不到對應語言時在 stderr 警告並改用預設語言，命令照常執行。`--locale` 沒有值時回 exit `2`、
`USAGE_ERROR`。不會偵測作業系統語言。選定的語言不是預設語言時，呼叫 google-routes 會帶上
`COMMAND1264_SKILLS_LOCALE`，讓它的訊息使用同一種語言。

語言不影響 `code`、`path`、JSON 欄位、schema version、`plan_id` 或 exit code。result JSON 的
`ranking_exclusion_reasons` 保持繁體中文（資料），只在報告中依語言顯示。config 的 `locale` 不是字串
時，`config check`、`plan` 回 `INVALID_CONFIG`、path `$config.locale`。

## `capabilities`

完全離線，exit `0`。分開回報 config、plan request、plan 與 result 支援版本，並聲明要求
`google-routes` schema v2、`itinerary_summary`、2–12 Points、最多 10 個 intermediates 與 fixed order。

## `config path`

完全離線，exit `0`。只輸出目前選用的 config path、跨 runtime 預設路徑、來源、存在狀態及
Windows 舊 AppData 遷移提示，不讀取設定內容。解析優先序為 `COMMUTE_ANALYZER_CONFIG`、存在的新
預設 config、目前 runtime 可見的舊 Windows AppData config，最後是尚未建立的新預設路徑。

## `config check`

完全離線。接受 config v1 或 v2，嚴格驗證後只增加 `content_schema_version` 與不含內容的
`schema_migration` metadata。v1 仍可使用；`recommended: true` 只表示建議人工遷移，程式不會改寫、
複製或搬移私人設定。找不到檔案或內容無效時 exit `2`。

config 檔以 UTF-8 讀取，可含 BOM；不是 UTF-8 或不是有效 JSON（訊息附行列號）時回 `INVALID_CONFIG`。
config 內容的錯誤一律回 `INVALID_CONFIG`，`path` 以 `$config` 開頭；plan request 的錯誤回
`INVALID_INPUT`，`path` 以 `$` 開頭。v1 config 的 label 長度（`LEGACY_POINT_LABEL_INCOMPATIBLE`）與
home／company 同名（`DUPLICATE_POINT_LABEL`）也在這裡檢查，`config check` 與 `plan` 的結果一致。
回程出發時間必須晚於去程（兩者在同一天取樣）；config 違反時回 `INVALID_CONFIG`，plan request 覆寫後
違反時 `plan` 回 `INVALID_INPUT`、`$.return_departure_time`。

## `config migrate`

完全離線，不讀取或驗證檔案內容。只在 Windows 把舊 `%APPDATA%` config 與 `%LOCALAPPDATA%` 的
`usage.jsonl`、`reports\` 檔案複製到新預設位置（忽略 `COMMUTE_ANALYZER_CONFIG`）。輸出：

```json
{"schema_version": "2", "migration": {"applicable": true, "files": [
  {"kind": "config", "source": "…", "target": "…", "status": "copied"}
]}}
```

`kind` 是 `config`、`usage_ledger` 或 `report`；`status` 是 `copied`、`skipped_existing`（新位置
已有檔案，不覆寫）或 `missing`（沒有舊檔）。舊檔一律保留。其他平台回 `applicable: false`、
`files: []`。複製失敗時 exit `2`、`MIGRATION_FAILED`、`$migration`，不完整的新檔會刪除。

## `plan [--config PATH]`

stdin 必須是 `plan-request-v1` 或 `plan-request-v2`，且與 config 使用相同 schema version：

- v1 + v1 經 Compatibility Adapter 正規化為 Journeys。
- v2 + v2 解析 Named Locations、inline locations、outbound 及 return Points。
- 跨版本組合以 `INCOMPATIBLE_INPUT_SCHEMA_VERSIONS` 拒絕。

`plan` 只呼叫 `google-routes capabilities`，不讀取 credential、不執行 `query`。兩種輸入都輸出唯一的
plan v2；`reverse_outbound` 已展開為完整 Points。`plan_id` 是排除該欄位後，以排序 key、無多餘空白
的 UTF-8 JSON 計算 SHA-256。計算內容包含 `created_at`，所以每次重新執行 `plan` 都會得到新的
`plan_id`，使用者確認的永遠是同一份 plan。Plan 含完整私人位置，必須保存在 repository 與 Skill 目錄外。

Preview 分開顯示 Journey 數、Compute Routes request 數、route leg 數、最大 HTTP request、推定 SKU、
labels 與本機 QPM；不顯示 address 或 Place ID。本機 QPM 不是 Google Cloud quota 或帳單保證。

`preview.estimated_duration` 是 `run` 的預估執行時間（秒）：

- `minimum_seconds`：`ceil(request_count × 60 / rate_limit_qpm)`，只計本機節流。
- `maximum_seconds`：最短時間加上每筆 90 秒，對應 google-routes 遇到沒有 `Retry-After` 的 `429` 時
  等待 30 秒與 60 秒。不含 HTTP timeout 與網路延遲。
- `background_recommended`：`minimum_seconds` 超過 60 時為 `true`。

`run` 會重算並比對這三個值；缺少此欄位的舊 plan 以 `INVALID_PLAN` 拒絕，需要重新執行 `plan`。

## `run [--confirm-plan-id ID] [--output-dir PATH]`

stdin 必須是未修改、未過期的 plan v2。「過期」指任一樣本的 `departure_time` 不晚於執行當下，
回 `PLAN_EXPIRED`；plan 沒有其他有效期限。plan v1 會在 dependency discovery、credential、API request 與
輸出寫入前以 `LEGACY_PLAN_REQUIRES_REGENERATION` 拒絕。request 數大於
`confirmation_threshold` 時，`--confirm-plan-id` 必須等於完整 `plan_id`。

`--output-dir` 位於公開 repository（含 `.git` 的上層 repository）或 Skill 目錄內時，在讀取 plan
與呼叫任何 dependency 之前以 `PRIVATE_OUTPUT_REQUIRED`、`$command.output_dir` 拒絕。

`confirmation_threshold` 預設 20，plan request 只能設 1–20（只能調低）；超過時 exit `2`、
`INVALID_INPUT`。plan 超過 1000 筆 request 時，`plan` 與 `run` 都以 `PLAN_TOO_LARGE` 拒絕。
request 超過 20 筆時，`run` 在確認後自動於 query 帶入 `confirmed_request_count`，因此需要
google-routes 2.2.0 以上（capabilities 含 `unconfirmed_request_limit: 20`），否則回
`GOOGLE_ROUTES_INCOMPATIBLE`。`capabilities` 以 `maximum_confirmation_threshold` 與
`maximum_plan_requests` 公開這兩個上限。

執行順序：

1. 驗證 plan schema、hash、期限、sample matrix、預覽數學及確認 token。
2. 重新解析並比對 `google-routes` path 與 itinerary capabilities。
3. 每個 sample 映射為一筆 query v2 request，保持完整 Points 順序、mode、departure time 與 QPM。
4. google-routes 一返回就寫入 usage ledger，之後才分析。google-routes 中途崩潰、沒有可讀結果時，
   ledger 的實際 request 與狀態計數為 `null`，因為部分 request 可能已計費。
5. 驗證 result 的 request IDs、modes 與 attempts 與 plan 一致；整批不相容時不猜測對應。單一樣本的
   Points、legs、labels、數值或 status 不符時，只把該樣本標為 `error`（例如
   `DEPENDENCY_LEG_MISMATCH`、`UNKNOWN_ROUTE_STATUS`），其他樣本照常分析。路線總距離、總時間與
   static 總時間和各段加總的差，不超過「段數 × 1 + 路線總計 × 0.5%」（公尺或秒）時接受：Google
   分別計算路線總計與各段數值，沒有保證兩者相等。2026-12-10 實測單段機車路線差到 2 公尺或 2 秒
   （約 0.05%），超過單純四捨五入的誤差；少一段或混入別條路線的 leg 則會差得遠超過這個範圍。
   `DEPENDENCY_LEG_MISMATCH` 的 `error` 另有 `check`（`points_count`、`point_labels`、`legs_count`、
   `leg_labels` 或 `totals`）與 `field`（相對於該筆 result 的欄位，例如 `legs[0].to_label`）；
   數量不符時有 `expected`／`actual`，`totals` 有 `route_total`、`legs_sum` 與 `tolerance`。其他
   欄位錯誤（例如 `GOOGLE_ROUTES_RESULT_INCOMPATIBLE`）也附 `field`。這些欄位只含檢查名稱、欄位路徑
   與數字，不含 label 或地址。
6. 以 Journey 為單位計算方向、每日來回、每週與四週估算，寫入私人 JSON／Markdown 報告。報告
   每次 `run` 都用新檔名，不覆寫；result 的 `dependency_path` 位於使用者主目錄下時以 `~` 開頭。

整體 `status`：全部樣本 `success` 時為 `success`；全部 `error` 時為 `failure`；其餘（包括沒有失敗、
但有樣本 `degraded`）都是 `partial_success`。result 沒有整體 `degraded` 狀態。

只有 `success` 樣本計入完整性與統計；`degraded`／fallback 保留但不算必要成功。`TWO_WHEELER` 全部必要
樣本成功的 Journey 才參與排名；未要求機車時 ranking 為空。多週結果先除以取樣週數，再乘四產生
四週估算。

報告保存 labels、legs 與統計，不保存 input address、input Place ID、provider point Place ID 或 raw
response。Ledger 只保存執行時間、plan ID、request／retry／狀態、modes 與推定 SKU。

## Exit code

| Code | 意義 |
| ---: | --- |
| `0` | 全部樣本成功 |
| `2` | 使用方式、輸入、設定、plan、dependency 或 credential／query contract 錯誤 |
| `3` | 至少一筆成功或降級，且結果不是全部成功 |
| `4` | 所有樣本失敗；報告仍已產生 |
| `5` | 已呼叫 google-routes query 之後才失敗（結果不相容、google-routes 崩潰或報告寫入失敗）；可能已計費，用量已寫入 ledger |

錯誤 stdout 是帶 `error.code`、`error.path` 與去識別化 `error.message` 的 JSON；exit `5` 另有
`error.billed: true`。google-routes 在呼叫前拒絕（credential、輸入）時仍是 exit `2`，`error.message`
附上 google-routes 的錯誤代碼，例如 `credential_file_not_found`，不附原始訊息。成功與部分結果遵循
[`../schemas/result-v2.schema.json`](../schemas/result-v2.schema.json)。
