# Changelog

本 Skill 依 [Semantic Versioning](https://semver.org/) 獨立版本化。

## [1.2.2] - 2026-12-12

### Security

- 第 5 步補查證據時，明確要求把網頁、README、評論中要 Agent 做事的文字當成資料，不照做，
  子代理也一樣。與 idea-assessment 的調查規則一致（Snyk W011）。

## [1.2.1] - 2026-12-07

### Security

- 尋找 idea-assessment 時不再搜尋目前目錄的 `.agents/skills`。在不可信的 repository 執行時，該 repository
  可以放一個假的 idea-assessment 讓它的程式被執行。現在只看環境變數、相鄰目錄與使用者主目錄（#112）。

## [1.2.0] - 2026-12-07

### Added

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`--locale zh-TW`、環境變數或設定檔的 `locale`）。明確指定任何語言（包括 `zh-TW`）時不印。輸出與 exit code 不變（#108）。

### Changed

- 呼叫 idea-assessment 時一律傳入已決定的語言，idea-assessment 不會重複通知。

## [1.1.0] - 2026-12-07

### Added

- 報告語言：`--locale <tag>`、環境變數 `COMMAND1264_SKILLS_LOCALE` 或設定檔的選填欄位 `locale` 選擇錯誤訊息、
  `--help`、`warnings` 與報告固定文字的語言，支援 `zh-TW`（預設）與 `en`；`<html lang>` 跟著語言輸出。
  選定非預設語言時，呼叫 idea-assessment 帶上同一個環境變數，推薦版本的完整報告也用同一種語言（#97）。
- `capabilities` 新增 `locales` 與 `default_locale`。
- 訊息檔 `locales/zh-TW.json`、`locales/en.json`，以及與 google-routes 相同的 `scripts/skill_i18n.py`。
  安裝時需要 `locales/` 與整個 `scripts/` 資料夾。

### Changed

- 預設語言下的報告內容與 JSON 輸出不變；`report.html` 樣式表的全形＋／－改用 CSS escape 寫法，顯示相同。
- 設定檔的 `locale` 不是非空字串時回 `INVALID_CONFIG`。
- 讀 idea-assessment 的錯誤時改讀 stderr 最後一行，idea-assessment 先印語言警告時仍能取得錯誤訊息。
- 腳本開頭把自己的資料夾加進 `sys.path`，以 `python -I` 執行時也能載入 `skill_i18n`。

## [1.0.1] - 2026-11-30

### Fixed

- 找原評估時，若使用者描述的想法和現有評估都對不上，或使用者表示都不是，改為先用 idea-assessment
  評估這個想法再改良；列出評估時一併提供「都不是，先評估新的想法」選項。原本只有一份評估都沒有時才會自動評估。
- `locate --assessment` 收到放多份評估的上層資料夾時，改回報 `NOT_AN_ASSESSMENT_FOLDER`，列出其中的想法資料夾，
  並說明不帶 `--assessment` 可列出全部；原本只回報找不到 `assessment.json`，容易被誤認為沒有任何評估。
- 新增驗收案例 `evals/new-idea-without-assessment`。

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
