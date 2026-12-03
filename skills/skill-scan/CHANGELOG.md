# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-12-03

### Added

- 安裝第三方 Skill、plugin 或 MCP server 前，用 NVIDIA SkillSpector 靜態掃描（`--no-llm`），
  只下載本機副本、不先安裝。
- `scripts/digest_report.py`：把 SkillSpector JSON 報告整理成 `skill-scan-digest/v1`，依規則與
  檔案分組、附行號原文，拒絕讀取掃描目錄以外的檔案；只用標準函式庫。
- 逐條核對流程：每個 CRITICAL／HIGH 發現判定為真實風險、誤報或需人工判斷，並以繁體中文回報結論。
- 已知限制：SkillSpector 在 Windows 不支援 `--output`，報告改用 stdout 導向。
