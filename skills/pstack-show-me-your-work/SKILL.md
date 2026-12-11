---
name: pstack-show-me-your-work
description: 開始自主執行、多階段長任務或使用者離開期間的工作時使用：逐筆記錄決策、理由與證據，供使用者事後審查。橋接已安裝的 pstack show-me-your-work。
---

# pstack show-me-your-work 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `show-me-your-work`；做法以 pstack 原檔為準。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/show-me-your-work/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `show-me-your-work` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **對照名稱**：本工作階段尚未讀過時，讀取 `<pstack>/docs/harness/claude-code.md`，把原檔的 Cursor
   名稱與路徑換成 Claude Code 的對應。原檔的 `references/` 與 `scripts/` 從 `<pstack>/skills/show-me-your-work/` 取用。
4. **照做**：從工作開始就記錄，結束前完成原檔的稽核與交叉審查。

## 調整

- 決策紀錄留在工作目錄、不加入 commit，除非使用者要求提交。
- 原檔要求「另一家廠商的模型」做交叉審查；只有 Claude 模型可用時，改用與執行者不同的 Claude 模型，
  並在「Attention」段落寫明審查者是同廠商模型。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
