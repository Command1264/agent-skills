# 私人資料與設定

## 報告位置

改良報告和原評估放在一起：

```text
<原評估資料夾>/
├── assessment.json            原評估（idea-assessment 產生）
└── refinement-<YYYY-MM-DD>/
    ├── refinement.json
    ├── report.html、report.md、chart.svg
    └── <推薦版本 id>/          推薦版本的完整評估與報告
```

原評估的位置由 idea-assessment 決定（預設是各平台的使用者私人資料夾）。`locate` 透過 idea-assessment 的
`path` 指令找到報告根目錄，所以使用者改過 idea-assessment 的 `output_root` 時也找得到。
`init` 遇到同一天的 `refinement-<日期>` 已存在時會拒絕；同一天要再改良一次時用 `--date` 換日期。

## 找到 idea-assessment

依序檢查下列位置，第一個同時有 `SKILL.md` 與 `scripts/idea_assessment.py` 的資料夾就是相依 Skill，
再用它的 `capabilities` 確認 CLI 契約為 1.x 且支援 assessment-v1：

1. 環境變數 `IDEA_ASSESSMENT_SKILL_DIR`
2. 與本 Skill 同層的 `idea-assessment`
3. 使用者主目錄的 `.agents/skills/idea-assessment`

不搜尋目前目錄的 `.agents/skills`：在不可信的 repository 執行時，該 repository 可以放一個假的
`idea-assessment`，讓它的程式被執行（#112）。安裝在專案內的 Skill 會放在一起，由第 2 項找到。

找不到或不相容時指令停止並顯示 `npx skills add Command1264/agent-skills`；不會自動安裝，也不會改用內建的評分標準。

## 報告主題

`report.html` 右上角有「自動／淺色／深色」切換鈕，只影響目前開著的頁面。開啟時的預設主題依序由
`render --theme auto|light|dark`、設定檔 `theme`、預設 `auto`（跟隨系統）決定；`chart.svg` 跟著同一個主題。
`render` 的輸出會帶 `theme` 與 `theme_source`（`argument`、`config` 或 `default`）。

| 平台 | 設定檔 |
| --- | --- |
| Windows | `%USERPROFILE%\.config\command1264-skills\idea-refinement\config.json` |
| macOS | `~/Library/Application Support/command1264-skills/idea-refinement/config.json` |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/command1264-skills/idea-refinement/config.json` |

環境變數 `IDEA_REFINEMENT_CONFIG` 可指定另一個設定檔；指向不存在的檔案時指令會停止。設定檔只接受下列
欄位，`theme` 與 `locale` 都可省略：

```json
{"schema_version": 1, "theme": "dark", "locale": "en"}
```

使用者要求改預設主題時，提供設定檔路徑與上面的格式，由使用者自己建立或修改；只改這一份報告時用 `--theme`。
推薦版本的完整報告由 idea-assessment 產生，主題跟著 idea-assessment 自己的設定。

## 報告語言

每個指令都可加上 `--locale <tag>`（位置不限，也可寫成 `--locale=<tag>`）。錯誤訊息、`--help`、`render` 輸出的
`warnings`，以及 `report.html`、`report.md`、`chart.svg` 的固定文字依下列順序選擇語言：

1. **本次參數** `--locale`。
2. **環境變數** `COMMAND1264_SKILLS_LOCALE`（本 Skill 庫共用）。
3. **設定檔** `locale`。設定檔讀不到時略過這一層，錯誤由指令本身回報。
4. **預設** `zh-TW`。

支援的語言列在 `capabilities` 的 `locales`（目前 `en`、`zh-TW`），預設值在 `default_locale`。語言代碼
不分大小寫，`_` 等同 `-`；沒有完全相同的代碼時改用主要語言（`en-US` → `en`）。找不到對應語言時在
stderr 先印一行警告，再改用預設語言照常執行。`--locale` 沒有值時回 `USAGE_ERROR`。不偵測作業系統語言。

選定的語言不是預設語言時，呼叫 idea-assessment 會帶上 `COMMAND1264_SKILLS_LOCALE`，推薦版本的完整報告
因此使用同一種語言（idea-assessment 1.2.0 以上支援；更早的版本會忽略）。`refinement.json` 的內容由 Agent
撰寫，腳本不翻譯；`<html lang>` 跟著選定的語言。語言不影響 error `code`、JSON 欄位、`schema_version` 或
exit code。

## 文字編碼

腳本在 Windows、macOS 與 Linux 上都用 UTF-8 讀取 JSON（開頭有 BOM 也接受），stdout 與 stderr 也一律輸出
UTF-8，不受終端機或語系設定影響。亂碼和 `NOT_UTF8` 錯誤通常來自 Agent 自己另外執行的指令：

| 情況 | 會發生的事 | 做法 |
| --- | --- | --- |
| 用 Python 寫 JSON 沒指定編碼 | Windows 上 Python 3.14 以前預設用系統字碼頁（繁體中文 Windows 是 cp950），`render` 回報 `NOT_UTF8`；Linux、macOS 只有語系不是 UTF-8（例如 `zh_TW.Big5`）時才會發生 | 寫檔一律指定 `encoding="utf-8"`，或用 host 的寫檔工具 |
| 用自己的 Python 指令印出中文，輸出接到管線 | Windows 上同樣用系統字碼頁，讀到的是亂碼；Linux、macOS 只在語系不是 UTF-8 時發生（`C`／`POSIX` 語系會被 Python 自動改成 UTF-8） | 執行前設定 `PYTHONUTF8=1`；看範例或評分標準時優先用 host 的讀檔工具 |
| Windows PowerShell 5.1 的 `Get-Content` | 沒有 BOM 的 UTF-8 檔會被當成系統字碼頁讀出亂碼 | 加 `-Encoding UTF8`，或改用 PowerShell 7 |
| Windows PowerShell 5.1 的 `Set-Content -Encoding UTF8` | 寫出含 BOM 的 UTF-8；腳本可以讀 | 不必處理 |

Python 3.15 起預設改用 UTF-8（PEP 686），上面兩種 Python 的情況就不會發生，但仍建議明確指定編碼。
終端機本身的字型或字碼頁只影響畫面顯示，不影響檔案內容；檔案用瀏覽器或編輯器開啟正常就代表沒有壞。
