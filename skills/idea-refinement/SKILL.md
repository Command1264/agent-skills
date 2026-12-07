---
name: idea-refinement
description: 以 idea-assessment 評估過的想法為原點，延伸出 3–5 個能提高弱項分數的改良版本（小調整、換使用者或形式、大膽轉向），用同一套評分標準重新預估分數並寫出代價，選出最值得做的版本並給出 MVP 範圍、技術選擇、每週里程碑與驗證實驗，產生改良前後對照的單頁網頁報告。使用者評估完想法後問「怎麼改會比較好」「有沒有更好的方向」「分數怎麼拉高」「換個做法呢」「幫我延伸這個想法」「那要怎麼做」，或拿著一份想法評估報告想找出路時使用，即使沒有明說「改良」。只想知道原想法值不值得做時改用 idea-assessment；已決定做法、只需要寫程式或技術選型時不需要此 Skill。
---

# 想法改良

把一份想法評估變成**幾條更好的路**：每條路都說清楚改了什麼、哪些分數預計會上升、付出什麼代價，最後推薦一條
並給出明天就能開始的實作方案。分數是**預估**，要和原評估一樣能回溯到證據；所有版本都沒有比較好時，就直接這樣說。

本 Skill 執行時需要已安裝的 `idea-assessment`：沿用它的評分標準與評估檔格式，推薦版本的完整評估也由它驗證。

## 流程

1. **找到原評估**：
   ```bash
   python <skill>/scripts/idea_refinement.py locate [--assessment "<assessment.json 或單一想法的評估資料夾>"] [--query "<名稱>"]
   ```
   使用者給了路徑就用 `--assessment`，給了名稱就用 `--query`。沒有指定時，指令會列出 idea-assessment 報告根目錄裡
   最近的評估；只有一份就向使用者確認，有多份就列出想法名稱與日期請使用者選，不自己猜。列出時一併提供
   「都不是，先評估新的想法」這個選項。
   下列情況先依 idea-assessment 的流程評估這個想法，產生新的 `assessment.json` 後再回到這一步，不必等使用者另外要求：
   - 找不到任何評估，或 `--query` 沒有符合的結果。
   - 使用者描述了一個想法，而列出的評估都不是這個想法（想法名稱和問題都對不上）。
   - 使用者在選項中表示都不是。

   不要拿其他想法的評估來改良；只有在無法判斷是不是同一個想法時才問使用者。
   指令回報 `DEPENDENCY_NOT_FOUND` 或 `DEPENDENCY_INCOMPATIBLE` 時停止，把錯誤中的安裝或更新方式告訴使用者。
   完成條件：使用者確認了要改良的是哪一份評估。

2. **建立資料夾**：
   ```bash
   python <skill>/scripts/idea_refinement.py init --assessment "<assessment.json>"
   ```
   在原評估旁建立 `refinement-<日期>/`，把輸出的 `folder` 以完整絕對路徑告訴使用者。完整讀取原評估的
   `assessment.json`，以及輸出中 `dependency.rubric` 指向的評分標準。
   完成條件：資料夾已建立；原評估與評分標準都已讀完。

3. **決定要拉高什麼**：輸出的 `baseline.suggested_targets` 是最低分的面向（含同分）。從中選 2–3 個，優先選
   讓判決變差的面向（`pain` 或 `risk` ≤ 1、任一項 ≤ 1、信心為 `low` 的 `pain`／`demand`）；使用者指定時以使用者為準。
   實作方案需要使用者熟悉的技術、每週時間與預算：原評估 `context` 有的就沿用，缺的一次問完，最多三題；
   使用者要求直接開始時把缺的寫成假設。
   完成條件：`targets` 每項都有理由；使用者條件已記下或標為假設。

4. **發想版本**：依 [發想與評分指引](references/variants.md) 產生 3–5 個版本，至少涵蓋兩種改變幅度。
   每個版本寫出主要改變、想拉高的面向與代價。
   完成條件：版本之間是真的不同的做法，不只是換個說法。

5. **補查並重新評分**：每個版本只對「這次改變會影響的面向」補查證據；host 支援子代理時，各版本平行調查。
   依評分標準給全部面向打分：分數和原評估不同時，在 `note` 寫依據並引用來源；沒變的沿用原分數。
   查不到證據就給中間分加 `low` 信心，不為了讓改良看起來有效而給高分。再依評分標準的判決規則給每個版本預估判決。
   完成條件：每個版本的每個面向都有分數與信心，每個變動都有依據。

6. **選擇推薦**：推薦平均提高最多、目標面向確實上升、而且沒有新的 ≤ 1 分的版本；同分時選離原想法較近、
   使用者較能做的。沒有任何版本比原案好時，`recommendation.variant` 設為 `null`，說明應維持原案或放棄。
   有推薦時：
   - 寫實作方案 `plan`：MVP 範圍、先不做的事、技術選擇與理由、每週里程碑、先做的驗證實驗與放棄條件。
     技術選擇以使用者熟悉的技術為優先。
   - 在 `<folder>/<推薦版本 id>/assessment.json` 寫推薦版本的完整評估，格式依 `dependency.assessment_fields`。
     分數與判決必須和 `refinement.json` 裡的該版本一致。
   完成條件：推薦或不推薦都有一句最關鍵的理由；有推薦時兩個檔案都已寫好。

7. **寫改良檔並產生報告**：依 [改良檔欄位](references/refinement-fields.md) 在資料夾寫 `refinement.json`，再執行：
   ```bash
   python <skill>/scripts/idea_refinement.py render "<folder>/refinement.json"
   ```
   腳本驗證格式與引用，用 idea-assessment 驗證並產生推薦版本的完整報告，再產生 `report.html`（主要交付物：
   單一檔案、離線可開、支援手機，右上角可切換自動／淺色／深色）、`report.md` 與改良前後對照的 `chart.svg`。
   自己寫檔或印出 JSON 時一律用 UTF-8，遇到亂碼或 `NOT_UTF8` 時依 [文字編碼](references/storage.md#文字編碼) 處理。
   驗證失敗時依錯誤一次修正再重跑。輸出的 `warnings` 不為空時，修正分數或推薦，或在 `recommendation.reason`
   說明為什麼仍然這樣推薦。
   報告的固定文字（章節標題、表頭、判決與信心標籤、`warnings`）預設為繁體中文。用其他語言寫 `refinement.json`
   時，加上對應的 `--locale`（例如英文內容用 `--locale en`）；推薦版本的完整報告也會用同一種語言。設定檔的
   `locale` 與環境變數 `COMMAND1264_SKILLS_LOCALE` 也能指定，見 [報告語言](references/storage.md#報告語言)。
   完成條件：`render` 成功，`warnings` 已處理。

## 回報

先說推薦哪個版本（或建議維持原案）與一句理由，再列：原案與推薦版本的平均分數、上升與下降最多的面向、
最大的代價、第一個驗證實驗，以及 `report.html` 的完整絕對路徑，請使用者用瀏覽器開啟。host 能直接傳送或預覽
檔案時，一併送出 `report.html`。

## 隱私

想法可能尚未公開。搜尋時只用描述問題與類別的必要關鍵字，不貼出完整構想；報告只存在原評估所在的私人資料夾，
不放進任何 repository，也不附在 Issue 或 PR。報告位置與主題設定見 [私人資料與設定](references/storage.md)。

## 驗證

`evals/` 的每個資料夾是一個行為驗收案例（`prompt.md` 為輸入，`case.yaml` 描述期望結果，`files/` 為原評估，
`graders/` 為逐項檢查）。腳本的回歸測試在 repository 的 `tests/test_idea_refinement.py`。
