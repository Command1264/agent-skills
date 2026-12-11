---
name: pstack-pause-safely
description: 使用者說要離開、暫停或先停下時使用：停在安全邊界、保存進度，寫下冷啟動也能接手的續作說明。使用者要求繼續做時不使用。橋接已安裝的 pstack pause-safely。
---

# pstack pause-safely 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `pause-safely` playbook；做法以 pstack 原檔為準。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/poteto-mode/playbooks/pause-safely.md`。找不到 `<pstack>` 或該檔時，
   回報缺少 pstack `pause-safely` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **照做**：只讀這份 playbook；`poteto-mode` 的其他段落不適用。

## 調整

- `wip:` commit 只包含本任務自己造成的變更，且只在本任務的 task branch；其他人的變更與主要 checkout 保持原樣，
  在回覆中列出。
- 續作說明放在工作階段提供的共用筆記資料夾；沒有時放在 scratchpad 或系統暫存目錄。回覆寫出完整絕對路徑。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
