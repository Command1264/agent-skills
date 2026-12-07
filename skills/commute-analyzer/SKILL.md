---
name: commute-analyzer
description: 使用已安裝的 google-routes，將命名地點或臨時位置組成任意起終點與多站 Commute Journeys，展開未來工作日的去回程樣本，先離線預覽 request、leg、重試上限、SKU 與確認門檻，再查詢並產生繁體中文統計報告。當使用者要比較住家、租屋處、學校、公司或應徵地點，估算平均、每週或四週通勤時間，指定不同去回程或中途停靠點時使用；單筆路線查詢改用 google-routes。
---

# Commute Analyzer

使用 Python 3.11+ 的 `plan` → 使用者確認 → `run` 流程，分析未來 Routes API 預測樣本。
日期展開、Points 解析、request／leg 計數、統計與私人檔案都交給 script；Agent 不手算、不修改 plan，
也不直接呼叫 Google API。

## 執行流程

1. 執行 `python scripts/commute_analyzer.py capabilities`，確認本 Skill 的版本與支援的 schema。
   這個指令是靜態的：只列出本 Skill 需要的 `google-routes` 能力，**不會**尋找或執行
   `google-routes`。實際的尋找與相容性檢查發生在步驟 5 的 `plan`：找不到時回
   `GOOGLE_ROUTES_NOT_FOUND`，不相容時回 `GOOGLE_ROUTES_INCOMPATIBLE`。兩者都依
   [`references/dependency-resolution.md`](references/dependency-resolution.md) 停止並提供安裝或
   更新指令，不自行安裝。
2. 執行完全離線的 `config path` 與 `config check`。兩者只輸出安全 metadata。依結果處理：
   - **Windows 顯示 `legacy_windows_appdata_path`**（`migration_required: true`）：程式暫時使用舊
     `%APPDATA%` config，最早 2027-02-02 起的 major 版本不再讀取。每次看到都要告訴使用者，並詢問是否執行
     `config migrate` 複製到新位置；使用者同意才執行，執行後再跑 `config check`。它不覆寫、
     不刪除檔案；舊檔由使用者確認後自行刪除。細節見
     [`references/private-data.md`](references/private-data.md)。
   - **config 不存在**（`configured: false` 或 `CONFIG_NOT_FOUND`）：停止，顯示 `default_path`，
     請使用者以 [`examples/config-v2.json`](examples/config-v2.json) 為範本自行建立。
   - **config 是 v1，但需求要用 v2 功能**（inline 地點、多站、去回程不同）：停止，說明需要
     遷移到 config v2，請使用者依同一範本遷移；v1 需求可繼續用 v1。
   - 兩種情況都不得自行建立、改寫或遷移私人 config。只有使用者明確要求代為建立時，才寫到
     `default_path`，不寫進 repository 或 Skill 目錄，寫完再執行 `config check`。
   - config 的 `utc_offset` 與去程、回程出發時間要問使用者，不得從系統時區或常見上下班時間推斷。
   - `utc_offset` 是固定值，不處理日光節約時間。使用者所在地有日光節約時間，且取樣日期跨越
     切換日時，告訴使用者切換日之後的樣本會差一小時，請使用者把日期分成切換日前後兩段，各自用
     正確的 offset 執行。
3. 新設定優先採 [`schemas/config-v2.schema.json`](schemas/config-v2.schema.json)：在 `locations` 保存
   可重用且用途不限的 Named Locations。每個地點使用唯一 id、非地址 label，以及 address 或 place ID。
   既有 config v1 可繼續搭配 request v1 使用；程式只在記憶體中轉換，不改寫私人檔案。
4. 依 [`schemas/plan-request-v2.schema.json`](schemas/plan-request-v2.schema.json) 建立私人 request。
   request、plan 與其他含位置的檔案都放在私人工作目錄：報告根目錄下的 `work` 資料夾（Windows 為
   `%USERPROFILE%\.local\share\command1264-skills\commute-analyzer\work\`，其他平台見
   [`references/private-data.md`](references/private-data.md)）。不得放在 repository、Skill 目錄或
   目前工作目錄。
   每個 Journey 分別指定 outbound 與 return；Point 可引用 `location_id`，或提供本次使用的 inline
   label/location。每個方向 2–12 點，保持輸入順序；return 可用完整 Points 或
   `reverse_outbound: true`。config 與 request 必須同為 v1 或同為 v2。
5. 將 request 由 stdin 傳給 `python scripts/commute_analyzer.py plan`。這一步會尋找 `google-routes`
   並檢查它的 capabilities，但不查詢 API。stdout 的 plan 含完整位置，同樣存到私人工作目錄。
6. 顯示 plan 的 `plan_id`、日期、Journeys、direction point labels、request／leg 數、最大 HTTP
   request、模式、推定 SKU、本機 QPM 與 `estimated_duration` 的預估執行時間（最短到最長）。提醒
   使用者在 Google Cloud Console 確認實際 quota；本機 QPM 與 SKU 分類不是帳單保證。
7. request 數大於 `confirmation_threshold`（預設 20）時，取得使用者對同一個完整 `plan_id` 的明確
   確認；plan 有任何變更或過期都重新執行 `plan`，並對新的 `plan_id` 重新取得確認（`plan_id`
   含建立時間，每次都不同，之前的確認不能沿用）。門檻以下仍先顯示預覽。
   - 「過期」指 plan 內任一樣本的 `departure_time` 已不晚於現在；`run` 以 `PLAN_EXPIRED` 拒絕。
     plan 本身沒有其他有效期限。
   - 門檻只能調低（plan request 可設 1–20），不得為了省略確認而提高；超過 20 會被拒絕。
   - 一個 plan 最多 1000 筆 request，超過回 `PLAN_TOO_LARGE`，請使用者減少 Journeys、週數、
     星期或交通方式，不要拆成多個 plan 繞過。
   - `--confirm-plan-id` 只證明 plan 沒被修改，不代表使用者同意。使用者沒看到 request 數與推定
     SKU 前不得帶入；使用者只說「直接跑」時，超過門檻仍要先顯示筆數並等待同意。
8. 先執行相依 Skill 的 `credentials check`，再將未修改的 plan 傳給 `run`；超過門檻時加上
   `--confirm-plan-id <完整 plan_id>`。`commute-analyzer` 不讀取、傳遞或記錄 API key。
   `estimated_duration.background_recommended` 為 `true`（最短超過 60 秒）時，用工具的背景執行
   功能執行 `run`，並把 stdout 導到私人 `work` 資料夾的檔案，結束後再讀取；不得讓工具逾時中斷
   `run`，因為中斷的是 commute-analyzer，google-routes 子程序可能仍在呼叫付費 API。工具沒有背景
   執行功能時，請使用者在終端機自行執行。
9. 檢查 exit code 與 JSON `status`。exit `5` 代表已呼叫付費 API 之後才失敗，可能已計費：
   把錯誤代碼告訴使用者，不要直接重跑同一個 plan。只有完整成功的 `TWO_WHEELER` 必要樣本可參與 Journey ranking；
   degraded／fallback 或失敗會排除該 Journey。DRIVE 不完整只標示補充資料不完整。
   沒有失敗、但有樣本是 degraded 時，整體 `status` 也是 `partial_success`（exit `3`），不得
   報告為完整成功。
10. 回報 JSON 與繁體中文 Markdown 的去程、回程、每日來回、每週與四週估算；多站結果逐段顯示
    labels 與時間。說明這是未來預測，不是歷史實際通勤紀錄。

完成條件：執行的 plan 與預覽／確認的 `plan_id` 完全一致；每個 sample 都有可驗證結果；Points 與
legs 依 label、順序及總計一致；私人報告與 ledger 沒有 API key、完整位置、provider point Place ID
或 raw response。

## CLI 快速用法

從 Skill 根目錄執行；`$work` 是私人工作目錄，不在 repository 或 Skill 目錄內：

```powershell
python scripts/commute_analyzer.py capabilities
python scripts/commute_analyzer.py config path
python scripts/commute_analyzer.py config check
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$work = "$env:USERPROFILE\.local\share\command1264-skills\commute-analyzer\work"
New-Item -ItemType Directory -Force $work | Out-Null
Get-Content -Raw -Encoding UTF8 "$work\plan-request.json" | python scripts/commute_analyzer.py plan | Set-Content -Encoding UTF8 "$work\plan.json"
Get-Content -Raw -Encoding UTF8 "$work\plan.json" | python scripts/commute_analyzer.py run
```

Windows PowerShell 5.1 預設把 pipe 內容轉成 ASCII，中文 label 會變成 `?` 且無法偵測，所以 pipe
前先設定 `$OutputEncoding`。

超過確認門檻時：

```powershell
Get-Content -Raw -Encoding UTF8 "$work\plan.json" | python scripts/commute_analyzer.py run --confirm-plan-id "sha256:<完整值>"
```

欄位、exit code 與輸出見 [`references/cli-contract.md`](references/cli-contract.md)。可重現的多起點、
臨時目的地與學校 waypoint 範例見 [`examples/config-v2.json`](examples/config-v2.json)、
[`examples/plan-request-v2.json`](examples/plan-request-v2.json)、[`examples/plan-v2.json`](examples/plan-v2.json)
與 [`examples/result-v2.json`](examples/result-v2.json)。

訊息與 Markdown 報告預設為繁體中文。使用者用英文溝通時，每個命令加上 `--locale en`，或設定環境變數
`COMMAND1264_SKILLS_LOCALE=en`；使用者希望固定語言時，可請使用者在 config v2 加上 `"locale": "en"`。
沒有指定語言時，stderr 會多一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文。看到通知時，依使用者溝通的語言建議用 `--locale`、環境變數或設定檔的 `locale` 固定語言；不必每次都轉述通知。
commute-analyzer 會把選好的語言傳給 google-routes。語言只改變 `message`、stderr 與報告文字，`code`、
`path`、JSON 欄位、`plan_id` 與 exit code 不變，所以判斷結果時一律看 `code`。

首次發布或 provider 邊界改變時，維護者依 [`references/smoke-test.md`](references/smoke-test.md)
執行兩筆、零重試的真實 API smoke；一般分析使用 `run`，不使用發布 runner。

## 停止條件

- 找不到相容的 `google-routes`，或目前 path／capabilities 與 plan 記錄不同。
- config、request 或 plan 有未知欄位、型別錯誤、跨版本、重複 ID／label 或無效 return。
- plan v1、`plan_id` 不一致、departure 已到期，或超過門檻但確認 token 不同。
- plan request 的 `confirmation_threshold` 超過 20，或 plan 超過 1000 筆 request（`PLAN_TOO_LARGE`）。
- provider 的 request IDs、mode、Points、legs、labels 或 totals 與 plan 不一致。
- credential 無效、私人輸出無法安全寫入，或使用者要求尚未支援的 `target_arrival`。
