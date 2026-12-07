# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.3.0] - 2026-12-07

### Added

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`--locale zh-TW`、環境變數或設定檔的 `locale`）。明確指定任何語言（包括 `zh-TW`）時不印。輸出與 exit code 不變（#108）。

## [1.2.0] - 2026-12-07

### Added

- 報告語言：`--locale <tag>`、環境變數 `COMMAND1264_SKILLS_LOCALE` 或設定檔的選填欄位 `locale`
  選擇錯誤訊息、`--help` 與報告固定文字的語言，支援 `zh-TW`（預設）與 `en`；`<html lang>` 跟著
  語言輸出。SKILL.md 規定用其他語言寫 `assessment.json` 時加上對應的 `--locale`（#94）。
- `capabilities` 新增 `locales` 與 `default_locale`。
- 訊息檔 `locales/zh-TW.json`、`locales/en.json`，以及與 google-routes 相同的 `scripts/skill_i18n.py`。
  安裝時需要 `locales/` 與整個 `scripts/` 資料夾。

### Changed

- 預設語言下的報告內容與 JSON 輸出不變；`report.html` 樣式表的全形＋／－改用 CSS escape 寫法，
  顯示相同。
- 設定檔的 `locale` 不是非空字串時回 `INVALID_CONFIG`。

## [1.1.0] - 2026-11-29

### Added

- `report.html` 右上角新增「自動／淺色／深色」切換鈕，以 CSS `:has()` 實作，報告仍不含 JavaScript。
- 設定檔新增 `theme`（`auto`、`light`、`dark`），`render` 新增 `--theme` 參數覆蓋設定檔；
  `render` 輸出新增 `theme` 與 `theme_source`。
- `chart.svg` 跟著主題使用深色或淺色配色，`auto` 時跟隨系統。
- `capabilities` 指令：離線回報 Skill 版本、CLI 契約版本（1.0.0）、支援的評估檔版本與指令，
  供 `idea-refinement` 等相依 Skill 確認相容性。

### Changed

- 讀取評估檔時接受 UTF-8 BOM（Windows PowerShell 5.1 `Set-Content -Encoding UTF8` 的輸出）；
  檔案不是 UTF-8 時改回報 `NOT_UTF8` 並說明怎麼重新存檔，取代原本的 `FILE_UNREADABLE`。
- `references/storage.md` 新增「文字編碼」：Windows、macOS、Linux 上 Agent 自己寫檔、印出 JSON
  與 PowerShell 讀檔時的編碼注意事項。

## [1.0.0] - 2026-11-28

### Added

- 新增 `idea-assessment`：釐清想法、調查開源與閉源競品、需求、趨勢與 AI 替代風險，依九個面向
  0–5 分評分，給出「值得做／先驗證／不建議」判決、最便宜的驗證實驗與放棄條件。
- `scripts/idea_assessment.py`：`path` 顯示報告根目錄與來源；`init` 建立 `<日期>-<slug>` 報告資料夾；
  `render` 依 `assessment-v1` 驗證評估檔（含來源網址與 `[n]` 引用），產生單一檔案、離線可開、支援深色模式與
  手機寬度的 `report.html`，以及 `report.md` 文字備份與由「不推薦」到「推薦」的 `chart.svg` 長條圖。
- 報告預設存放在各平台的使用者私人資料夾（Windows、macOS、Linux），可用 `--output-dir` 或設定檔
  `output_root` 改為相對或絕對路徑。
- 三個行為驗收案例（`evals/`）。
