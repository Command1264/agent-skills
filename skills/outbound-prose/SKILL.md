---
name: outbound-prose
description: 撰寫或修改要對外發布的文字時使用：release notes、PR 說明、公告、Issue 回覆、技術文章。讀取本機 sepia Skill 並照做，讓文字讀起來像人寫的。
---

# 對外文字橋接 sepia

本 Skill 只讓 Agent 在撰寫對外文字時叫用本機的 `sepia`；做法以 sepia 原檔為準。

**對外文字**指 repository 外的人會讀到的內容。commit message、程式碼註解與給使用者的對話回覆不使用。

## 步驟

1. **定位 sepia**：依序找 `~/.claude/skills/sepia/SKILL.md`、`~/.agents/skills/sepia/SKILL.md`，取第一個存在的檔案。
2. **讀原檔**：完整讀取該檔，並依它的路由讀取對應文件類型的規則。找不到時回報缺少 `sepia` 與已查過的路徑，
   照一般寫法完成文字並註明未套用 sepia；不憑記憶重建原檔內容。
3. **照做**：新寫用 sepia 的 write，修改既有文字用 refactor。

## 邊界

- 文字語言依使用者與 repository 的語言規則；sepia 的規則以英文寫成時，套用其原則，不改變語言。
- 本 Skill 只產出文字。發布、張貼或送出仍依使用者規則取得授權。
