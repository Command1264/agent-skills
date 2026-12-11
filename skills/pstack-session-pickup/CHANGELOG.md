# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-12-12

### Added

- 橋接 Skill：接手有先前紀錄的未完成工作時，讀取已安裝 pstack 的 `session-pickup` playbook 並照做；剩餘工作改依使用者規則繼續。
- 找不到 pstack 或原檔時回報缺少並停止，不憑記憶重建內容。
