# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [2.5.1] - 2026-12-12

### Fixed

- 一次超過 20 筆、而且已帶正確 `confirmed_request_count` 的 query，仍以 exit 2 被擋在
  `$.confirmed_request_count`。CLI 先驗證輸入，再把驗證後的資料交給 `execute_batch` 重驗一次；
  驗證後的資料不含這個欄位，所以超過 20 筆一定失敗。現在 CLI 只驗證原始輸入一次，直接執行驗證後的資料。
  20 筆上限與確認規則不變：缺少或筆數不符時，仍在讀取 credential 和呼叫 API 之前失敗；
  直接呼叫 `execute_batch` 時也照樣檢查。commute-analyzer 超過 20 筆的 plan 也因此無法執行，
  一併修正，commute-analyzer 本身不用改。

## [2.5.0] - 2026-12-07

### Added

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`--locale zh-TW` 或環境變數）。明確指定任何語言（包括 `zh-TW`）時不印。輸出與 exit code 不變（#108）。

## [2.4.0] - 2026-12-07

### Deprecated

- query v1（`schema_version: "1"`、`summary` profile）。仍可執行、輸出不變，但 stderr 會多一行
  警告；最早 2027-02-02 起的 major 版本移除。直接起終點改用只有 2 個 points 的 query v2（#84）。
- `GOOGLE_MAPS_API_KEY` 的遷移檢查最早 2027-02-02 起的 major 版本移除；在那之前照舊擋下並說明。

## [2.3.0] - 2026-12-07

### Added

- 訊息語言：`--locale <tag>` 參數或環境變數 `COMMAND1264_SKILLS_LOCALE` 選擇訊息語言，支援 `zh-TW`
  （預設）與 `en`。只改變 `message` 與 stderr 文字；`code`、`path`、JSON 欄位與 exit code 不變。
  未指定時輸出與 2.2.0 相同（#88）。
- `capabilities` 新增 `locales` 與 `default_locale`。
- 訊息檔 `locales/zh-TW.json`、`locales/en.json`，以及載入程式 `scripts/skill_i18n.py`（之後其他
  Skill 會帶同一份）。安裝時需要 `locales/` 與整個 `scripts/` 資料夾。

### Fixed

- 以 `python -I` 執行 `google_routes.py` 或 `smoke_test.py` 時不再出現
  `ModuleNotFoundError: No module named 'skill_i18n'`；入口腳本會先把自己的資料夾加進 `sys.path`。

## [2.2.0] - 2026-12-06

### Added

- error envelope 的 schema `schemas/error-v1.schema.json` 與範例；`cli-contract.md` 列出所有錯誤碼。
  格式不變，原本只存在於程式中（#74）。
- 付費請求硬上限：一次 `query` 超過 20 筆時，envelope 必須帶 `confirmed_request_count`，且等於實際
  request 數；否則 exit `2`、`invalid_input`，不讀取 credential、不呼叫 API。原本只有 SKILL.md
  要求確認，程式不會攔（#55）。
- `capabilities` 新增 `unconfirmed_request_limit` 與 `request_confirmation_field`。
- Python 低於 3.11 時，所有命令以 exit `2` 結束並在 stderr 說明 `python_version_unsupported`；
  原本 3.10 會先因缺少 `tomllib` 出現 traceback，SKILL.md 的版本檢查做不到（#71）。
- 真實 API smoke runner 呼叫前在 stderr 顯示付費請求數；失敗的 request 在證據中保留
  `error_code` 與 `http_status`（#71）。

### Changed

- `departure_time` 改為嚴格的 RFC 3339 檢查：空白分隔、ISO basic 格式、省略秒數或 `+0800` 這類
  offset 都回 `invalid_input`，不再交給 Google。送出的時間改為換算後的 UTC `Z` 字串，不再原樣轉送
  輸入文字（#71）。
- API key 只接受可列印 ASCII 字元；讀取或建立 secret file 時就以 `credential_file_invalid` 拒絕，
  原本會在送出 HTTP header 時崩潰（#71）。
- 超過 20 筆且沒有 `confirmed_request_count` 的既有呼叫方式不再被接受。SKILL.md 明文規定只有使用者
  看過筆數並同意後才可填入，且不得拆成多個小批次繞過。

- 文件：SKILL.md 寫明缺 UTC offset 或使用相對日期時要問使用者、時間已過時停止；`request_id` 不含地址的規則移到一般流程，smoke 規則移到 `references/smoke-test.md`。`cli-contract.md` 補上每筆結果的欄位表，exit `0` 補上 `credentials` 命令。新增 5 個 evals（#75）。

### Fixed

- HTTP 錯誤回應（4xx、5xx、被拒絕的 redirect）讀完後關閉連線；原本留給垃圾回收，會出現
  `ResourceWarning`（#74）。
- Google 依 proto3 省略值為 0 的 `distanceMeters` 時，route 或 leg 改輸出 `distance_meters: 0`；
  原本整筆判為 `invalid_provider_response`（#71，未以真實回應重現）。

## [2.1.1] - 2026-12-06

### Fixed

- `query` 改以 UTF-8（可含 BOM）解碼 stdin 的 bytes。Windows pipe 預設使用 ANSI code page
  （zh-TW 為 cp950），原本中文地址會變成亂碼後照常送給 Google 並計費；stdin 不是 UTF-8 時
  現在回傳 exit `2`、`invalid_input`，不呼叫 API（#53）。
- 真實 API smoke runner 以 UTF-8（可含 BOM）讀取輸入檔，非 UTF-8 檔案改為拒絕執行，不再
  traceback（#53）。
- `429` 沒有 `Retry-After` 時，重試前改等 30 秒、60 秒（原本 1 秒、2 秒），配合 Google 以分鐘
  計算的 quota（#54）。
- `Retry-After` 超過 60 秒、無限大或 NaN 時，不等待也不重試，回傳可重試錯誤；原本會靜默
  阻塞，`inf` 則會讓程式崩潰（#54）。
- HTTPS adapter 也捕捉 `http.client.HTTPException`（例如回應被截斷的 `IncompleteRead`），轉成可重試的
  `network_error`；原本會讓程式崩潰，已付費的結果全部遺失（#56）。
- 同一批次中有一筆在重試後仍是 `429` 時，其後的 request 遇到 `429` 不再重試，避免額度用完
  時每筆都多等 90 秒（#54）。

### Changed

- SKILL.md 與 CLI 契約說明 UTF-8 stdin、Windows PowerShell 的 `$OutputEncoding` 設定、
  一次只執行一個 `query` 程序，以及遇到 `429` 時的處理方式。
- SKILL.md 明文規定含地址的 request 檔放在私人工作目錄，不放在 repository、Skill 目錄或目前
  工作目錄；範例改用該目錄（#57）。

## [2.1.0] - 2026-09-13

### Added

- 新增 query／result schema v2 與 `itinerary_summary`，支援 2–12 個固定順序命名 Points。
- 新增 0–10 個 Google intermediate stopovers 與逐段 route leg 正規化。

### Changed

- capabilities 宣告 waypoint 限制、固定順序策略與交通模式推定 SKU。
- Skill 候選版本提升至 2.1.0；query v1 與 `summary` 保持相容。

## [2.0.0] - 2026-09-13

### Added

- 新增 `credentials path`、`credentials check` 與互動式 `credentials set`。
- 新增 provider-owned、帶 schema 的 TOML secret file 與原子更新流程。

### Changed

- CLI contract 提升至 2.0.0；route result schema 維持 v1，但其 `cli_contract_version` 改為 2.0.0。
- Windows credential 改用使用者主目錄下的 `.config`，避免 Microsoft Store Python 的 AppData 重導。

### Removed

- 移除 `GOOGLE_MAPS_API_KEY` credential 來源與 fallback；非空舊變數會使 query／smoke fail-closed。

## [1.0.0] - 2026-09-12

### Added

- 新增嚴格、帶版本的批次 JSON CLI 與不呼叫 API 的 `capabilities`。
- 支援 `DRIVE` 與 `TWO_WHEELER` 的 `summary` route result。
- 新增 60 QPM 主動節流、`Retry-After` 與最多兩次有限重試。
- 新增 mock integration tests 與受兩筆上限保護的 opt-in smoke test。
