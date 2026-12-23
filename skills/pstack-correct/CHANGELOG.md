# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.1.0] - 2026-12-23

### Changed

- 機制超出目前任務範圍時改為直接做，放在獨立的 commit 或 PR 並回報，不再先詢問；新增 production dependency、
  改變產品行為、改到使用者沒有交付過任務的 repository 或改 Agent 規則時仍先提案。
- 來回調整外觀、動作、手感或數值時不觸發；定稿後才詢問是否做成檢查。

## [1.0.0] - 2026-12-12

### Added

- 橋接 Skill：使用者第二次糾正同一類錯誤時，讀取已安裝 pstack 的 `correct` 並照做；超出任務範圍或要改 Agent 規則時只提案。
- 找不到 pstack 或原檔時回報缺少並停止，不憑記憶重建內容。
