# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.2.1] - 2026-12-23

### Changed

- 回報改用使用者溝通的語言，不再固定為繁體中文。

## [1.2.0] - 2026-12-07

### Added

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`--locale zh-TW` 或環境變數）。明確指定任何語言（包括 `zh-TW`）時不印。輸出與 exit code 不變（#108）。
  錯誤仍是 stderr 的最後一行 `digest_report: ...`。

## [1.1.0] - 2026-12-07

### Added

- `digest_report.py` 的錯誤訊息與 `--help` 支援 `zh-TW`（預設）與 `en`，訊息檔在 `locales/`。
  以 `--locale`、環境變數 `COMMAND1264_SKILLS_LOCALE` 依序選擇；不支援的語言印出警告後改用預設語言。
  digest JSON 與錯誤格式（stderr 一行 `digest_report: ...`、exit `2`）不變（#99）。
- 腳本以 `python -I` 執行時也能載入同資料夾的 `skill_i18n.py`。

## [1.0.0] - 2026-12-03

### Added

- 安裝第三方 Skill、plugin 或 MCP server 前，用 NVIDIA SkillSpector 靜態掃描（`--no-llm`），
  只下載本機副本、不先安裝。
- `scripts/digest_report.py`：把 SkillSpector JSON 報告整理成 `skill-scan-digest/v1`，依規則與
  檔案分組、附行號原文，拒絕讀取掃描目錄以外的檔案；只用標準函式庫。
- 逐條核對流程：每個 CRITICAL／HIGH 發現判定為真實風險、誤報或需人工判斷，並以繁體中文回報結論。
- 已知限制：SkillSpector 在 Windows 不支援 `--output`，報告改用 stdout 導向。
