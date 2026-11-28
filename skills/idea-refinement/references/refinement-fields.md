# 改良檔欄位

`refinement.json` 是報告的唯一內容來源；`render` 依它和原評估排版網頁，Agent 不另外手寫 HTML 或 Markdown。
完整格式見 `schemas/refinement-v1.schema.json`，可照抄 `examples/refinement-2026-11-29/refinement.json`
的結構再替換內容。原評估一定是 `refinement.json` 上一層資料夾的 `assessment.json`，不另外填路徑。

## 寫法

- **引用**：文字欄位可以寫 `[n]` 引用 `sources` 中 `id` 為 n 的來源。原評估的來源要引用時，抄進這裡的
  `sources`（可以沿用原本的編號）。
- **推論**：沒有來源支持的判斷在句尾寫「（推論）」。
- **長度**：每格一兩句。網頁預設展開推薦、對照圖、改良目標、分數表、推薦版本與實作方案。

## 欄位

| 欄位 | 內容 |
| --- | --- |
| `date` | 改良日期（YYYY-MM-DD） |
| `targets` | 這次想拉高的面向：`key` 用原評估的面向 key，`reason` 寫為什麼選它 |
| `context` | 實作方案要依據的使用者條件（熟悉的技術、每週時間、預算、目標）；`assumed: true` 代表 Agent 假設 |
| `variants` | 3–5 個版本，至少兩種 `distance`（`tweak`、`adjacent`、`pivot`） |
| `variants[].targets` | 這個版本想拉高的面向；報告會在目標面向沒有上升時提出警告 |
| `variants[].scores` | 原評估**每個**面向一筆：`score`、`confidence`；分數和原評估不同時必填 `note` |
| `variants[].tradeoffs` | 這個版本付出的代價，至少一項 |
| `variants[].verdict`、`verdict_reason` | 依評分標準判決規則得到的預估判決與一句理由 |
| `recommendation` | `variant` 為推薦版本的 `id`，或 `null`（維持原案或放棄）；`reason` 為一句最關鍵的理由 |
| `plan` | 只在有推薦時填：`mvp_scope`、`out_of_scope`、`stack`（`choice`、`reason`）、`milestones`（`week` 由小到大、`goal`、`deliverable`）、`experiment`（同原評估格式）、`kill_criteria` |
| `sources` | `id`（從 1 起）、標題、`http(s)` 網址、查閱日期；沒有新來源時可為空陣列 |

## 推薦版本的完整評估

有推薦時，在 `<refinement 資料夾>/<推薦版本 id>/assessment.json` 寫一份 assessment-v1 評估，欄位寫法依
idea-assessment 的評估檔欄位。`render` 會用 idea-assessment 驗證它並在同一個資料夾產生報告，同時檢查
面向、分數與判決和 `refinement.json` 中的該版本完全一致。
