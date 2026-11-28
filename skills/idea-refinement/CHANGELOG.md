# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.0.0] - 2026-11-29

### Added

- 新增 `idea-refinement`：以 `idea-assessment` 的評估為原點，延伸 3–5 個不同改變幅度的改良版本，
  用同一套評分標準重新預估分數、寫出代價並推薦一個版本（或建議維持原案），附 MVP 範圍、技術選擇、
  每週里程碑、驗證實驗與放棄條件。
- `scripts/idea_refinement.py`：`capabilities`；`locate` 檢查相依並列出可用的原評估；`init` 在原評估旁建立
  `refinement-<日期>` 資料夾；`render` 依 `refinement-v1` 驗證改良檔、用 `idea-assessment` 驗證推薦版本的
  完整評估，產生含改良前後對照、可切換自動／淺色／深色的 `report.html`、`report.md` 與 `chart.svg`。
- 執行期相依 `idea-assessment`（CLI 契約 1.x、assessment-v1）；找不到或不相容時停止並提供安裝方式。
- 設定檔 `theme` 與 `render --theme` 決定報告開啟時的主題。
- 三個行為驗收案例（`evals/`）。
- 讀取 JSON 時接受 UTF-8 BOM，非 UTF-8 檔案回報 `NOT_UTF8`；`references/storage.md` 的「文字編碼」
  說明 Windows、macOS、Linux 上避免亂碼的做法。
