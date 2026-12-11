# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-12-12

### Added

- 橋接 Skill：自主執行或長任務開始時，讀取已安裝 pstack 的 `show-me-your-work` 並照做；只有 Claude 模型時以不同 Claude 模型交叉審查。
- 找不到 pstack 或原檔時回報缺少並停止，不憑記憶重建內容。
