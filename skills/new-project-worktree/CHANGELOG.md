# 變更紀錄

## v1.3.0

- 沒有指定語言時，stderr 印一行通知：預設語言最早 2027-02-02 起的 major 版本改為英文，並說明如何保留繁體中文（`-Locale zh-TW` 或環境變數）。輸出物件不變（#108）。
- 修正：語言相關警告改寫到 stderr。原本用 `Write-Warning`，在 `-Command` 中把結果導向其他命令時會混入輸出。

## v1.2.0

- 錯誤訊息支援 `zh-TW`（預設）與 `en`，訊息檔在 `locales/`，格式與其他 Skill 相同。以 `-Locale`、環境變數
  `COMMAND1264_SKILLS_LOCALE` 依序選擇；不支援的語言或無效的訊息檔會發出警告並改用預設語言。輸出物件不變（#100）。

## v1.1.0

- 任務分支改為 `agent/<type>/<name>`，Codex 與 Claude 共用同一個前綴；既有 `codex/` 分支不受影響。

## v1.0.0

- 新增獨立的專案工作樹 Skill，使用同一份 PowerShell 7 腳本預覽或建立。
- 支援使用者指定 Skill 與模型依任務選用。
