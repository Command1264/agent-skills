# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-12-12

### Added

- 橋接 Skill：使用者第二次糾正同一類錯誤時，讀取已安裝 pstack 的 `correct` 並照做；超出任務範圍或要改 Agent 規則時只提案。
- 找不到 pstack 或原檔時回報缺少並停止，不憑記憶重建內容。
