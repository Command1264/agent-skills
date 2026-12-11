---
name: pstack-reflect
description: 長任務完成、交付成果時使用：從本次對話整理可長期沿用的經驗，提出修改既有 Skill 的提案，等使用者核准才改。橋接已安裝的 pstack reflect。
---

# pstack reflect 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `reflect`；做法以 pstack 原檔為準。

**長任務**指跨多個階段、多次驗證，或經歷過使用者糾正的任務；一問一答或單一小修改不使用。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/reflect/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `reflect` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **對照名稱**：本工作階段尚未讀過時，讀取 `<pstack>/docs/harness/claude-code.md`，把原檔的 Cursor
   路徑（對話紀錄、Skill 目錄）換成 Claude Code 的對應。
4. **照做**：提出 Accepted／Rejected／Backlog 提案，等使用者核准。

## 調整

- 提案的 Skill 來自某個 Git repository 時，提案寫出該 repository 與檔案路徑；核准後依該 repository 的
  規則在 task branch 修改。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
