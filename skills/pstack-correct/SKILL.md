---
name: pstack-correct
description: 使用者第二次糾正同一類錯誤時使用：把這類錯誤改由架構、型別、lint 或測試擋下，文件最後才寫。橋接已安裝的 pstack correct。
---

# pstack correct 橋接

本 Skill 只讓 Agent 在對的時機叫用 pstack 的 `correct`；做法以 pstack 原檔為準。

**同一類錯誤**指根因相同的錯誤，例如兩次都漏改同一份手動同步的清單；表面文字相同但根因不同不算。

## 步驟

1. **定位 pstack**：讀 `~/.claude/plugins/installed_plugins.json`，取 `pstack@` 開頭項目的 `installPath`。
   沒有這筆時，glob `~/.claude/plugins/cache/*/pstack/*/`，依版本號逐段數值比較取最新。下文稱 `<pstack>`。
2. **讀原檔**：完整讀取 `<pstack>/skills/correct/SKILL.md`。找不到 `<pstack>` 或該檔時，回報缺少
   pstack `correct` 與已查過的路徑，請使用者在 Claude Code 以 `/plugin` 安裝 `pstack@cursor-plugins`，
   然後停止本 Skill；不憑記憶重建原檔內容。
3. **照做**：先修正使用者這次指出的錯誤，再依原檔把這一類錯誤做成機制。

## 調整

- 來回調整外觀、動作、手感或數值（例如 Live2D 模型）不算同一類錯誤，不使用本 Skill；使用者說定稿或可以之前，
  不為這些修改開 PR。定稿後發現值得擋下的明確錯誤時，先問使用者是否做成檢查。
- 機制屬於目前任務範圍時直接做；超出目前任務範圍時也直接做，但放在獨立的 commit 或 PR，不混入原任務的 diff，
  完成後告訴使用者擋下的錯誤類別、證據與機制位置。Push、PR 與合併依該 repository 的自主等級。
- 需要新增 production dependency、改變產品行為，或改到使用者沒有交付過任務的 repository 時，先提案，由使用者決定。
- 原檔的「規則表」若要寫進 `AGENTS.md`、`CLAUDE.md` 或全域規則檔，只提出修改內容，等使用者核准；
  全域規則部署屬於 L4。
- 本橋接不新增授權。原檔與使用者規則（全域 `AGENTS.md`、自主等級、L4 項目）衝突時，以使用者規則為準。
