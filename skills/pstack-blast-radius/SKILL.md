---
name: pstack-blast-radius
description: 改到多處共用的程式、對外介面或資料格式，準備合併前使用：找出 diff 以外可能弄壞的地方，並實際執行驗證。小改動或純文件不用。橋接已安裝的 pstack blast-radius。
---

# pstack blast-radius 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `blast-radius`；做法以 pstack 原檔為準。

**多處共用**指有多個模組、專案或外部使用者依賴它。使用者直接問「這會弄壞什麼」時也適用。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/blast-radius/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `blast-radius` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **照做**：依原檔找出讓改動安全的關鍵事實，實際執行程式來證明，再產出報告。

## 調整

- 同一次改動只在本 Skill 與 `pstack-interrogate` 中擇一：主要疑慮是影響到別處時用本 Skill；是安全、並行、資料寫入
  或整體行為本身時用 `pstack-interrogate`。使用者明確要求兩者時才都跑。
- 原檔第 6 步的 `arena` 不自動使用：預設由目前 Agent 完成。改動太大、需要另一個 Agent 獨立檢查時，只派一個，
  模型依使用者的子代理規則選擇；需要多個模型時先問使用者。
- 報告用使用者溝通的語言；原檔要求的 `unslop` 讀不到時省略。

## 邊界

- 原檔只找出並證明問題；修正屬於目前任務的後續步驟，照目前任務的授權處理。
- 驗證只在本機或測試環境執行，不碰正式環境與使用者資料。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
