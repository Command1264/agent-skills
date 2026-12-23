# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-12-24

### Added

- 橋接 Skill：改到多處共用的程式、對外介面或資料格式時，讀取已安裝 pstack 的 `blast-radius` 並照做；與 `pstack-interrogate` 擇一，不自動使用多模型的 `arena`。
- 找不到 pstack 或原檔時回報缺少並停止，不憑記憶重建內容。
