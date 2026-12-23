---
name: pstack-interrogate
description: 有風險的改動完成、準備合併或交付前使用：讓不同模型的對手實際執行來弄壞改動，只留下有執行證據的問題。橋接已安裝的 pstack interrogate。
---

# pstack interrogate 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `interrogate`；做法以 pstack 原檔為準。

**有風險**指改到安全、資料寫入或遷移、並行、對外介面，或合併後不易還原的行為。只改文件或排版時不使用。
主要疑慮是「會不會弄壞別的地方」時改用 `pstack-blast-radius`；同一次改動只擇一，使用者明確要求時才都跑。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/interrogate/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `interrogate` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **對照名稱**：本工作階段尚未讀過時，讀取 `<pstack>/docs/harness/claude-code.md`，把原檔的 Cursor
   名稱換成 Claude Code 工具。原檔要求的 `arena` 段落同樣到 `<pstack>/skills/arena/SKILL.md` 讀取。
4. **照做**：依原檔執行到產出報告。

## 邊界

- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
- 原檔只回報、不修改；修正已驗證的問題屬於目前任務的後續步驟，照目前任務的授權處理。
