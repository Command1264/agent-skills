# 私人資料與設定

## 報告位置

改良報告和原評估放在一起：

```text
<原評估資料夾>/
├── assessment.json            原評估（idea-assessment 產生）
└── refinement-<YYYY-MM-DD>/
    ├── refinement.json
    ├── report.html、report.md、chart.svg
    └── <推薦版本 id>/          推薦版本的完整評估與報告
```

原評估的位置由 idea-assessment 決定（預設是各平台的使用者私人資料夾）。`locate` 透過 idea-assessment 的
`path` 指令找到報告根目錄，所以使用者改過 idea-assessment 的 `output_root` 時也找得到。
`init` 遇到同一天的 `refinement-<日期>` 已存在時會拒絕；同一天要再改良一次時用 `--date` 換日期。

## 找到 idea-assessment

依序檢查下列位置，第一個同時有 `SKILL.md` 與 `scripts/idea_assessment.py` 的資料夾就是相依 Skill，
再用它的 `capabilities` 確認 CLI 契約為 1.x 且支援 assessment-v1：

1. 環境變數 `IDEA_ASSESSMENT_SKILL_DIR`
2. 與本 Skill 同層的 `idea-assessment`
3. 目前目錄的 `.agents/skills/idea-assessment`
4. 使用者主目錄的 `.agents/skills/idea-assessment`

找不到或不相容時指令停止並顯示 `npx skills add Command1264/agent-skills`；不會自動安裝，也不會改用內建的評分標準。

## 報告主題

`report.html` 右上角有「自動／淺色／深色」切換鈕，只影響目前開著的頁面。開啟時的預設主題依序由
`render --theme auto|light|dark`、設定檔 `theme`、預設 `auto`（跟隨系統）決定；`chart.svg` 跟著同一個主題。
`render` 的輸出會帶 `theme` 與 `theme_source`（`argument`、`config` 或 `default`）。

| 平台 | 設定檔 |
| --- | --- |
| Windows | `%USERPROFILE%\.config\command1264-skills\idea-refinement\config.json` |
| macOS | `~/Library/Application Support/command1264-skills/idea-refinement/config.json` |
| Linux | `${XDG_CONFIG_HOME:-~/.config}/command1264-skills/idea-refinement/config.json` |

環境變數 `IDEA_REFINEMENT_CONFIG` 可指定另一個設定檔；指向不存在的檔案時指令會停止。設定檔只接受：

```json
{"schema_version": 1, "theme": "dark"}
```

使用者要求改預設主題時，提供設定檔路徑與上面的格式，由使用者自己建立或修改；只改這一份報告時用 `--theme`。
推薦版本的完整報告由 idea-assessment 產生，主題跟著 idea-assessment 自己的設定。
