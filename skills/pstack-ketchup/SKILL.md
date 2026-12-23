---
name: pstack-ketchup
description: 使用者回到同一個對話，說「我回來了」「現在到哪了」「剛剛做了什麼」時使用：用白話整理離開後的進度與待決定的事。新對話或只問下一步時改用 next-step。橋接已安裝的 pstack ketchup。
---

# pstack ketchup 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `ketchup`；做法以 pstack 原檔為準。

**同一個對話**指本次對話已有工作紀錄。沒有先前紀錄、只想知道接下來做什麼時用 `next-step`；接手其他對話留下的
工作時用 `pstack-session-pickup`。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/ketchup/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `ketchup` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **讀語氣**：讀取 `<pstack>/skills/bro/SKILL.md`，只採用它的語氣。讀不到時照原檔的白話要求繼續，並說明缺少該檔。
4. **照做**：只讀取現況並整理，不改檔案、不啟動工作。

## 調整

- 用使用者溝通的語言，以幾點簡短白話文字為主；需要圖才看得懂時才畫圖，沒有 `/visualize` 時省略。
- 先說有沒有事情等使用者決定，再說做完、進行中、失敗與未確認的事。每個待決定事項附建議與影響。

## 邊界

- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
