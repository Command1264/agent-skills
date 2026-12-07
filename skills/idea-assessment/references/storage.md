# 私人資料與路徑

報告根目錄依下列順序決定，`path` 指令會顯示目前結果與來源（`argument`、`config` 或 `default`），完全離線：

```bash
python <skill>/scripts/idea_assessment.py path
```

1. **本次參數** `--output-dir <路徑>`：只影響這一次。相對路徑以目前工作目錄為準。
2. **設定檔** `output_root`：長期改變預設位置。相對路徑以設定檔所在資料夾為準，所以不會因為從不同目錄
   執行而跑掉。
3. **平台預設**：

| 平台 | 報告根目錄 | 設定檔 |
| --- | --- | --- |
| Windows | `%USERPROFILE%\.local\share\command1264-skills\idea-assessment\` | `%USERPROFILE%\.config\command1264-skills\idea-assessment\config.json` |
| macOS | `~/Library/Application Support/command1264-skills/idea-assessment/` | 同目錄的 `config.json` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/command1264-skills/idea-assessment/` | `${XDG_CONFIG_HOME:-~/.config}/command1264-skills/idea-assessment/config.json` |

環境變數 `IDEA_ASSESSMENT_CONFIG` 可指定另一個設定檔；指向不存在的檔案時指令會停止並說明，而不是悄悄改用預設。

設定檔格式（只接受這四個欄位，`output_root`、`theme` 與 `locale` 都可省略）：

```json
{"schema_version": 1, "output_root": "D:/Notes/Ideas", "theme": "dark", "locale": "en"}
```

## 報告主題

`report.html` 右上角有「自動／淺色／深色」切換鈕。「自動」跟隨系統或瀏覽器的深淺色設定。切換只影響
目前開著的頁面，重新開啟時回到預設主題。報告不含 JavaScript，切換鈕用 CSS `:has()` 實作；不支援
`:has()` 的舊瀏覽器會忽略切換鈕，維持跟隨系統。

開啟時的預設主題依下列順序決定，`render` 的輸出會帶 `theme` 與 `theme_source`（`argument`、`config`
或 `default`）：

1. **本次參數** `render --theme auto|light|dark`：只影響這一次的報告。
2. **設定檔** `theme`：`auto`、`light` 或 `dark`。
3. **預設** `auto`。

`chart.svg` 跟著同一個主題：`light`、`dark` 直接使用該配色，`auto` 跟隨系統。

使用者要求改預設位置或主題時，提供設定檔路徑與上面的格式，由使用者自己建立或修改；只想改這一份報告時
用 `--output-dir` 或 `--theme`。`init` 只建立報告資料夾，不寫設定檔。每個想法一個 `<YYYY-MM-DD>-<slug>` 資料夾，已存在時 `init` 會拒絕，避免覆蓋舊評估；
重新評估同一想法時換日期或 slug，讓新舊報告可以並排比較。

## 報告語言

每個指令都可加上 `--locale <tag>`（位置不限，也可寫成 `--locale=<tag>`）。錯誤訊息、`--help`，以及
`report.html`、`report.md`、`chart.svg` 的固定文字（章節標題、表頭、判決、信心、競品類型與狀態、
長條圖刻度預設值、主題切換鈕）依下列順序選擇語言：

1. **本次參數** `--locale`。
2. **環境變數** `COMMAND1264_SKILLS_LOCALE`（本 Skill 庫共用）。
3. **設定檔** `locale`。設定檔讀不到時略過這一層，錯誤由指令本身回報。
4. **預設** `zh-TW`。

支援的語言列在 `capabilities` 的 `locales`（目前 `en`、`zh-TW`），預設值在 `default_locale`。語言代碼
不分大小寫，`_` 等同 `-`；沒有完全相同的代碼時改用主要語言（`en-US` → `en`）。找不到對應語言時在
stderr 先印一行警告，再改用預設語言照常執行。`--locale` 沒有值時回 `USAGE_ERROR`。不偵測作業系統語言。

`assessment.json` 的內容由 Agent 撰寫，腳本不翻譯；`<html lang>` 跟著選定的語言（`zh-TW` 為
`zh-Hant`，`en` 為 `en`）。語言不影響 error `code`、JSON 欄位、`schema_version` 或 exit code。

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
