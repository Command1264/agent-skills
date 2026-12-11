---
name: pstack-why
description: 使用者問某段程式、設定或功能「為什麼這樣設計」「為什麼還沒開／還沒做」時使用：從 commit、PR、Issue 與 ADR 的紀錄回答並附出處，推論另外標示。橋接已安裝的 pstack why。
---

# pstack why 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `why`；做法以 pstack 原檔為準。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/why/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `why` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **照做**：「為什麼還沒開／還沒做」另外查 `TODO.md`、roadmap、open Issue 與功能旗標的設定紀錄。

## 邊界

- 查證只做唯讀操作；`gh` 只用讀取指令。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
