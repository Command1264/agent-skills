# Changelog

所有值得注意的變更都記錄在此。版本遵循 Semantic Versioning。

## [2.4.2] - 2026-12-10

### Fixed

- 機車路線大量回報 `DEPENDENCY_LEG_MISMATCH`：Google 分別計算路線總計與各段數值，實測單段路線的
  距離或 static 時間差到 2 公尺或 2 秒，超過原本「段數 × 1」的容許差，同一條路線因此每天都失敗。
  容許差改為「段數 × 1 + 路線總計 × 0.5%」；少一段或混入別條路線的 leg 仍會被拒絕。

### Changed

- 樣本的 `error` 加上 `check` 與 `field`，可分辨是 Points 數量、Point labels、legs 數量、leg labels
  或總計哪一項不符、哪個欄位；總計不符時另附 `route_total`、`legs_sum` 與 `tolerance`。不含 label
  或地址。result schema 版本不變，新欄位都是選填。

## [2.4.1] - 2026-12-07

### Security

- 尋找 google-routes 時不再搜尋目前目錄的 `.agents/skills`。在不可信的 repository 執行時，該 repository
  可以放一個假的 google-routes 讓它的程式被執行。現在只看環境變數、相鄰目錄與使用者目錄（#112）。

## [2.4.0] - 2026-12-07

### Added

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`--locale zh-TW`、環境變數或 config 的 `locale`）。明確指定任何語言（包括 `zh-TW`）時不印。輸出與 exit code 不變（#108）。

### Changed

- 呼叫 google-routes 時一律傳入已決定的語言，google-routes 不會重複通知。

## [2.3.1] - 2026-12-07

### Changed

- 舊 Windows `%APPDATA%` config 的 `legacy_windows_appdata_path` 警告，從「3.0 起不再讀取」改為寫明
  日期：最早 2027-02-02 起的 major 版本不再讀取。在那之前照舊讀取並警告（#84）。
- `schedule_mode: target_arrival` 佔位欄位最早 2027-02-02 起的 major 版本移除；在那之前照舊一律拒絕。

## [2.3.0] - 2026-12-07

### Added

- 訊息語言：`--locale <tag>`、環境變數 `COMMAND1264_SKILLS_LOCALE` 或 config v2 的選填欄位 `locale`
  選擇訊息與 Markdown 報告的語言，支援 `zh-TW`（預設）與 `en`。`run` 也讀預設位置 config 的
  `locale`。選定非預設語言時，傳給 google-routes 子程序同一個環境變數（#91）。
- `capabilities` 新增 `locales` 與 `default_locale`。
- 訊息檔 `locales/zh-TW.json`、`locales/en.json`，以及與 google-routes 相同的 `scripts/skill_i18n.py`。
  安裝時需要 `locales/` 與整個 `scripts/` 資料夾。
- 發布 smoke `scripts/smoke_test.py` 新增 `--locale`。

### Changed

- 預設語言下的輸出、`plan_id`、result JSON 與 exit code 不變；`locale` 不計入 `plan_id`。

## [2.2.0] - 2026-12-06

### Added

- plan 最多 1000 筆 request，超過時 `plan` 與 `run` 回 `PLAN_TOO_LARGE`（#55）。
- `capabilities` 新增 `maximum_confirmation_threshold`（20）與 `maximum_plan_requests`（1000）。
- plan 的 preview 新增 `estimated_duration`：最短與最長預估執行時間，以及是否建議背景執行。SKILL.md
  規定最短超過 60 秒時改用背景執行，避免工具逾時中斷 `run` 後 google-routes 子程序仍在計費（#62）。
- `config migrate`：Windows 把舊 `%APPDATA%`／`%LOCALAPPDATA%` 的 config、usage ledger 與報告複製到新
  位置，不覆寫、不刪除舊檔。`legacy_windows_appdata_path` 警告改為說明 3.0 起不再讀取舊位置，並要
  Agent 告知使用者、經同意後執行；SKILL.md 原本要求人工搬移（#72）。

### Changed

- plan request 的 `confirmation_threshold` 只能設 1–20（只能調低）；原本可設到 1000，Agent 能自行
  放寬確認。舊 plan 若門檻超過 20，需重新執行 `plan`（#55）。
- 需要 google-routes 2.2.0 以上；request 超過 20 筆時，`run` 在確認 `plan_id` 後自動帶入
  `confirmed_request_count`（#55）。
- SKILL.md 寫明 `--confirm-plan-id` 不代表使用者同意，使用者說「直接跑」時仍需先顯示筆數。
- 沒有 `estimated_duration` 的舊 plan 需重新執行 `plan`（#62）。
- 內部重構：`scripts/commute_analyzer.py` 拆成 8 個模組（`commute_common`、`commute_dependency`、
  `commute_inputs`、`commute_legacy_v1`、`commute_plan`、`commute_analysis`、`commute_storage` 與入口）。
  只搬移程式，CLI、輸出、`plan_id` 與 exit code 不變；安裝時需要整個 `scripts/` 資料夾（#58）。
- google-routes 相容性要求統一為 `commute_dependency.REQUIRED_GOOGLE_ROUTES`，`plan`、`run`、發布 smoke
  與 plan 驗證共用；CLI contract 改為只比 major（`2.x` 都接受），並新增檢查 `max_retries` 為 `2`。
  `capabilities` 的 `required_google_routes` 以 `cli_contract_major` 取代 `cli_contract_version`，並列出
  `max_retries` 與 `unconfirmed_request_limit`（#58）。
- `run` 時 google-routes capabilities 執行失敗或不是 JSON 的錯誤訊息，改為和 `plan` 相同的「請更新
  google-routes」說明；錯誤代碼與 `path` 不變。
- plan 驗證改為以 plan 內的 schedule、Journeys 與預覽參數重建 schedule、samples 與 preview 後整份比對，
  與 `plan` 共用同一組函式；錯誤 `path` 指向第一個不一致的欄位（#58）。
- 已不會產生的 plan v1 與 result v1 schema、範例移到 `tests/fixtures/commute-analyzer/legacy/`，不再隨 Skill
  安裝。`run` 仍以 `LEGACY_PLAN_REQUIRES_REGENERATION` 拒絕 plan v1；v1 config 與 plan request 輸入不變（#58）。
- config 內容錯誤一律回 `INVALID_CONFIG`、`path` 以 `$config` 開頭。原本共用欄位檢查回
  `INVALID_INPUT`，重複 company id 的 path 也錯寫成 `$.companies[i].id`（#72）。
- 回程出發時間必須晚於去程；config 與 plan request 都會檢查（#72）。

- 文件：SKILL.md 與 `cli-contract.md` 定義 plan「過期」（`PLAN_EXPIRED`）、說明沒有失敗但有 degraded 時整體也是 `partial_success`、固定 `utc_offset` 不處理日光節約時間，並整理各版本號的意義。重新 plan 後需對新 `plan_id` 重新確認。eval 6 改為 `config migrate` 流程，新增 4 個 evals（#75）。

### Fixed

- 報告檔名改為 `<UTC 時間>-<plan_id 前 12 碼>`，同一秒重跑再加 `-2`、`-3`，以 `O_EXCL` 建立。原本用
  UTC 日期，同一天重跑會覆寫報告，ledger 卻多一筆，報告與用量對不起來（#73）。
- result 與 JSON 報告的 `dependency_path` 位於使用者主目錄下時改寫成 `~` 開頭，不再含作業系統使用者
  名稱（#73）。
- macOS／Linux 上報告與 `usage.jsonl` 改為 `0600`，本 Skill 建立的資料夾為 `0700`；既有 ledger 在
  下次寫入時收緊（#73）。
- config 改以 UTF-8（可含 BOM）讀取；非 UTF-8 檔案原本會崩潰，現在回 `INVALID_CONFIG` 並說明要另存
  為 UTF-8，JSON 錯誤附行列號（#72）。
- v1 config 的 label 長度與 home／company 同名改在 config 驗證時檢查；原本 `config check` 判有效，
  `plan` 卻拒絕（#72）。
- `run --output-dir` 指到公開 repository 或 Skill 目錄內時，在呼叫 API 前以
  `PRIVATE_OUTPUT_REQUIRED` 拒絕；原本會把含地點名稱的報告寫進 repository（#72）。
- 發布 smoke 的暫存 query 改放私人資料目錄的 `smoke/`，並在每次執行前清除上次被中止時留下的檔案；
  原本留在系統 `%TEMP%`（#72）。

## [2.1.0] - 2026-12-06

### Added

- 新增 exit `5` 與 `error.billed: true`：已呼叫 google-routes query 之後才失敗時使用，不再和輸入
  錯誤共用 exit `2`，避免使用者以為是輸入錯誤而重跑、再被收費一次（#56）。

### Fixed

- usage ledger 改在 google-routes 返回後立即寫入，再做分析與報告；原本分析或寫報告失敗時，已付費的
  呼叫不會被記錄。google-routes 崩潰時，ledger 的實際計數記為 `null`（#56）。
- 單一樣本的 Points、legs、數值或 status 不符時，只把該樣本標為 `error`，不再讓整批結果作廢；
  路線總計和各段加總的容許誤差從 `1e-9` 改為段數 × 1 公尺／秒，涵蓋各段分別四捨五入的誤差（#56）。
- google-routes 在呼叫前拒絕時，錯誤訊息附上它的錯誤代碼（例如 `credential_file_not_found`），
  不附原始訊息（#56）。
- 傳給 google-routes 子程序的 JSON 改用 ASCII escape。原本以 UTF-8 原文傳遞，和 CLI 契約
  不一致；google-routes 用 ANSI code page 解碼 stdin 時，中文地址會變成亂碼後照常計費（#53）。

### Changed

- SKILL.md 的 PowerShell 範例改為先設定 `$OutputEncoding` 並以 UTF-8 讀檔。
- `write_private_outputs` 只寫報告；usage ledger 改由 `append_usage_ledger` 寫入。
- SKILL.md 的範例改把 plan request 與 plan 放在私人資料根目錄下的 `work` 資料夾，明文禁止放在
  repository、Skill 目錄或目前工作目錄；PowerShell 範例改用 `Set-Content -Encoding UTF8` 保存 plan，
  不再用 `>`（Windows PowerShell 5.1 會寫成 UTF-16）（#57）。
- SKILL.md 改正步驟 1：`capabilities` 是靜態的，不會尋找 google-routes；實際檢查在 `plan`（#57）。
- SKILL.md 新增首次設定與 v1 config 的處理規則：config 不存在或需要遷移到 v2 時停止並請使用者
  處理，Agent 不自行建立或遷移；`utc_offset` 與出發時間要問使用者（#57）。
- 新增 evals：首次設定、v1 config 搭配 v2 需求、私人檔案存放位置（#57）。

## [2.0.0] - 2026-09-14

### Added

- 新增 config／plan request v2 的 Named Locations、任意起訖點、2–12 個固定順序 Points，及可與
  outbound 不同或由 `reverse_outbound` 展開的 return。
- 新增單一 v2 Plan Builder；preview 分開計算 Journey、Compute Routes request、route legs、最大
  HTTP requests 與推定 SKU，且不顯示 address 或 Place ID。
- 新增 v1 Compatibility Adapter；有效的成對 v1 inputs 會產生 plan v2，不會改寫私人 config。

### Changed

- `capabilities` 與 `config check` 升級為 v2 planning contract，並要求 `google-routes` 提供 schema v2、
  `itinerary_summary` 與固定順序 waypoint 能力。
- v2 runtime 將既有 plan v1 視為必須重新離線產生。
- `run` 改為逐 sample 查詢 itinerary v2，驗證 Points／legs／totals 後，以 Journey 產生方向、每日來回、
  每週與四週統計及排名。
- 私人 JSON／Markdown 報告與 usage ledger 升級為 v2；報告保留 labels 與 legs，不保存位置或 provider
  point Place ID；Markdown 會轉義自訂 label，避免被解讀為連結、圖片或額外段落。

### Fixed

- 修正 Windows PowerShell 與 Python 使用不同 native pipe／Console encoding 時，中文 plan request 可能
  在計算 `plan_id` 時觸發 `UnicodeEncodeError`，或 stdout 無法由 `ConvertFrom-Json` 解析；CLI 現在
  明確固定 UTF-8 stdio，並以 ASCII-safe JSON escapes 跨 code page 傳遞非 ASCII 內容。

## [1.1.0] - 2026-09-13

### Added

- 新增完全離線的 `config path` 與 `config check`，安全顯示路徑解析與設定有效性。

### Changed

- Windows config 改用 `%USERPROFILE%\.config`，reports 與 ledger 改用
  `%USERPROFILE%\.local\share`，讓 packaged 與 unpackaged runtime 共用同一實體檔案。
- 新預設 config 不存在時，保留目前 runtime 可見的舊 `%APPDATA%` config fallback，並提示
  人工遷移；不自動複製或搬移私人資料。

### Fixed

- 修正 Microsoft Store／MSIX Python 因 AppData virtualization 找不到 PowerShell 已建立設定的問題。

## [1.0.0] - 2026-09-13

### Added

- 新增離線 `capabilities` 與 `plan`、需 API key 的 `run`。
- 新增 `google-routes` v2 fail-closed 相依性檢查；credential 完全由 provider Skill 管理。
- 新增一至四週、星期、公司、早晚時間與 QPM 的 plan 參數。
- 新增機車完整性排名、汽車補充統計、私人 JSON／繁體中文 Markdown 報告及 usage ledger。
- 新增發布用真實 API smoke runner，以明確 opt-in、兩種模式各一筆及零重試限制實際請求上限。
