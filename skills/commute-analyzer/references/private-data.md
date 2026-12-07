# 私人資料與輸出

## 預設路徑

| 平台 | config | reports 與 ledger 根目錄 |
| --- | --- | --- |
| Windows | `%USERPROFILE%\.config\command1264-skills\commute-analyzer\config.json` | `%USERPROFILE%\.local\share\command1264-skills\commute-analyzer\` |
| macOS | `~/Library/Application Support/command1264-skills/commute-analyzer/config.json` | 同一目錄 |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/command1264-skills/commute-analyzer/config.json` | `${XDG_DATA_HOME:-~/.local/share}/command1264-skills/commute-analyzer/` |

可用 `COMMUTE_ANALYZER_CONFIG` 指定 config。`--output-dir` 只改變本次 JSON 與 Markdown
報告目錄，不改變 usage ledger 路徑；它不得位於公開 repository 或 Skill 目錄內，否則以
`PRIVATE_OUTPUT_REQUIRED` 拒絕。

先執行 `python scripts/commute_analyzer.py config path` 查看目前選用路徑，再執行
`python scripts/commute_analyzer.py config check` 驗證檔案。兩者完全離線；輸出只包含路徑、
來源與驗證 metadata，不回傳地址等私人內容。

### Windows 舊路徑遷移

v1.0.0 使用 `%APPDATA%` 與 `%LOCALAPPDATA%`，但 packaged Python 的 MSIX AppData
virtualization 可能讓 PowerShell 與 Python 看到相同字串、不同實體檔案。v1.1.0 改用
`%USERPROFILE%` 下的跨 runtime 路徑。

若新 config 不存在且目前 runtime 看得到舊 `%APPDATA%` config，程式會暫時使用舊檔並輸出
`legacy_windows_appdata_path` 警告。這是過渡期；最早 2027-02-02 起的 major 版本不再讀取舊位置（規則見 #84）。

使用者同意後執行：

```powershell
python scripts/commute_analyzer.py config migrate
python scripts/commute_analyzer.py config check
```

`config migrate` 把舊 config、`usage.jsonl` 與 `reports\` 內的檔案複製到 `config path` 顯示的
新位置。新位置已有同名檔案時略過（`skipped_existing`），不覆寫；舊檔全部保留，使用者確認新位置
可用後再自行刪除。輸出只列出路徑與 `copied`／`skipped_existing`／`missing`，不含檔案內容。
`COMMUTE_ANALYZER_CONFIG` 不影響遷移目標。

不要改用 PowerShell 的 `Copy-Item` 或 `robocopy`：packaged Python 的 AppData 重新導向可能讓
PowerShell 讀到另一份檔案，`config migrate` 由同一個 Python 執行，看到的檔案與 CLI 相同。

## 資料分類

- 私人設定與 plan：含完整位置，不得 commit、貼入 Issue／PR 或公開 log。plan request 與 plan 放在
  reports 與 ledger 根目錄下的 `work` 資料夾，不放在 repository、Skill 目錄或目前工作目錄。
- v2 inline location：只存在於本次私人 request／plan；程式不會加入 Named Location Catalog 或改寫 config。
- v1 config：仍可唯讀搭配 request v1 產生 plan v2；`schema_migration` 只提供人工遷移提示。
- Google Maps API key：只由 `google-routes` v2 的使用者層級 TOML secret file 保存與解析；
  不得寫入 commute config、plan、報告、ledger、subprocess argument 或 environment。
- JSON／Markdown 報告：只保存 label、日期、秒數、狀態、統計與去識別錯誤；不保存完整位置。
  Markdown 顯示會轉義自訂 label，避免將內容解讀為外部圖片、連結或額外段落。
  每次 `run` 產生新檔 `<UTC 時間 YYYYMMDDTHHMMSSZ>-<plan_id 前 12 碼>.json／.md`，同一秒重跑時
  加上 `-2`、`-3`，不覆寫先前報告。`dependency_path` 位於使用者主目錄下時寫成 `~` 開頭，不含
  作業系統使用者名稱。
- `usage.jsonl`：append-only，每行只記錄 plan ID、時間、request／retry 數、模式與 SKU 計數。
- provider raw response：只在程序記憶體中由 `google-routes` 正規化，不由本 Skill 持久化。
- 檔案權限：macOS／Linux 上報告與 `usage.jsonl` 為 `0600`，本 Skill 建立的資料夾為 `0700`；
  舊版建立、權限較寬的 ledger 會在下次寫入時收緊。Windows 沿用使用者設定檔資料夾的 ACL。

plan 與報告均屬私人產物。若要分享，先人工檢查 Journey 與 Point labels 是否仍能識別個人。
