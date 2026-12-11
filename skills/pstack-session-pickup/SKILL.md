---
name: pstack-session-pickup
description: 接手其他對話、Agent 或分支留下的未完成工作，且有續作說明、對話紀錄或交接筆記可讀時使用：找出續作點，不重做已完成的部分。沒有先前紀錄、只想知道下一步時改用 next-step。橋接已安裝的 pstack session-pickup。
---

# pstack session-pickup 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `session-pickup` playbook；做法以 pstack 原檔為準。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/poteto-mode/playbooks/session-pickup.md`。找不到 `<pstack>` 或該檔時，
   回報缺少 pstack `session-pickup` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **對照名稱**：本工作階段尚未讀過時，讀取 `<pstack>/docs/harness/claude-code.md`，用其中的
   Claude Code 對話紀錄路徑取代原檔的 Cursor 路徑，只讀本 workspace 的紀錄。
4. **照做**：完成原檔第 1–3 步與第 5 步。

## 調整

- 原檔第 4 步要把剩餘工作轉給 `poteto-mode` 的 playbook；這裡改為依使用者規則與本機適用的 Skill 繼續。
- 原檔提到的「Subagents section」改依使用者規則的子代理選擇方式。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準；
  先前對話取得的授權不沿用到本次。
