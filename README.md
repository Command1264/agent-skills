# Command1264 Agent Skills

這是一個以繁體中文維護的公開 Agent Skill 庫，目標是讓每個 Skill 都容易安裝、
可重現驗證，並清楚揭露外部服務、成本、隱私與相依性限制。

## 目前狀態

從 `v1.0.0` 起，Git tag 與 GitHub Release 標題使用整個 Skill 庫的版本，例如 `v1.0.0`。
下表是各 Skill 自己的版本，詳細變更記在各自的 `CHANGELOG.md`。舊的帶前綴 tag 仍可用於固定安裝。
已確認但尚未進入實作的 maintainability 與 internationalization 工作記錄於
[`TODO.md`](TODO.md)。

收錄的 Skills：

| Skill | 用途 | Skill 版本 |
| --- | --- | --- |
| `google-routes` | 封裝 Google Routes API，輸出穩定 JSON | v2.5.1 |
| `commute-analyzer` | 以任意起終點與多站 Journey 估算並比較未來通勤時間 | v2.4.2 |
| [`new-project-worktree`](skills/new-project-worktree/SKILL.md) | 預覽或建立專案的本機 Git 工作樹 | v1.3.0 |
| [`next-step`](skills/next-step/SKILL.md) | 讀取專案規則與現況，建議具體下一步 | v1.0.0 |
| [`idea-assessment`](skills/idea-assessment/SKILL.md) | 調查競品、需求、趨勢與 AI 替代風險，評分並給出是否值得做的判決 | v1.3.0 |
| [`idea-refinement`](skills/idea-refinement/SKILL.md) | 以想法評估為原點延伸改良版本，重新預估分數並給出實作方案 | v1.2.2 |
| [`skill-scan`](skills/skill-scan/SKILL.md) | 安裝第三方 Skill 或 MCP 前用 SkillSpector 掃描，逐條核對後給出能不能裝的結論 | v1.2.1 |
| [`pstack-interrogate`](skills/pstack-interrogate/SKILL.md) | 有風險的改動合併前，讓其他模型實際嘗試弄壞它（橋接） | v1.0.1 |
| [`pstack-show-me-your-work`](skills/pstack-show-me-your-work/SKILL.md) | 自主執行或長任務時記錄決策與證據（橋接） | v1.0.0 |
| [`pstack-correct`](skills/pstack-correct/SKILL.md) | 同一類錯誤被糾正第二次時，改由架構、型別、lint 或測試擋下（橋接） | v1.1.0 |
| [`pstack-reflect`](skills/pstack-reflect/SKILL.md) | 長任務完成後提出修改 Skill 的提案（橋接） | v1.0.0 |
| [`pstack-pause-safely`](skills/pstack-pause-safely/SKILL.md) | 使用者要離開時停在安全邊界並寫續作說明（橋接） | v1.0.0 |
| [`pstack-session-pickup`](skills/pstack-session-pickup/SKILL.md) | 接手其他對話留下的工作，不重做已完成部分（橋接） | v1.0.0 |
| [`pstack-why`](skills/pstack-why/SKILL.md) | 從 commit、PR 與 Issue 紀錄回答「為什麼這樣設計」（橋接） | v1.0.0 |
| [`pstack-ketchup`](skills/pstack-ketchup/SKILL.md) | 使用者回到同一個對話時，用白話整理進度與待決定的事（橋接） | v1.0.0 |
| [`pstack-blast-radius`](skills/pstack-blast-radius/SKILL.md) | 改到共用程式或介面時，合併前找出並實測可能弄壞的地方（橋接） | v1.0.0 |
| [`outbound-prose`](skills/outbound-prose/SKILL.md) | 撰寫對外文字時套用本機 sepia（橋接） | v1.0.0 |

## 安裝

在 PowerShell 切換到使用者主目錄，再用一條指令安裝這個 repository 目前提供的所有 Skills：

```powershell
Set-Location $HOME
npx skills add Command1264/agent-skills
```

[`npx skills add`](https://github.com/vercel-labs/skills) 會將 Skills 安裝到執行目錄下的
`.agents/skills`；因此上述流程的安裝位置是 `~/.agents/skills`。若改在某個專案目錄執行，則只有
該專案會使用 `<專案>/.agents/skills`。重新啟動 Agent 或開啟新工作階段後，即可讓 Agent 發現
新安裝的 Skills。

這條命令會一併安裝上表的 Skills。`new-project-worktree` 需要 Git 與 PowerShell 7.2 以上，
不需要 Google API key。`commute-analyzer` 執行時需要相容的 `google-routes` v2；缺少或版本
不相容時會停止，不會靜默安裝、降級或複製相依實作。`idea-refinement` 執行時同樣需要相容的
`idea-assessment`（CLI 契約 1.x）。
`skill-scan` 需要另外安裝 [NVIDIA SkillSpector](https://github.com/NVIDIA/SkillSpector)（Python 3.12 或 3.13）
與 Python 3.11 以上；找不到 SkillSpector 時會停止並說明安裝方式，不會自行安裝。

`pstack-*` 與 `outbound-prose` 是**橋接 Skill**：本身只有觸發條件，執行時讀取另外安裝的第三方 Skill 原檔並照做，
讓模型能在對的情境自動叫用原本只能由使用者叫用的 Skill。`pstack-*` 需要 Claude Code 的
[pstack](https://github.com/cursor/plugins/tree/main/pstack) plugin（`pstack@cursor-plugins`），`outbound-prose` 需要
[sepia](https://github.com/Nanako0129/sepia) Skill；找不到時會回報缺少，不會自行安裝或憑記憶重建內容。

安裝本身不會呼叫 Google API。只有執行路線 `query` 或已確認的 commute `run` 才可能產生
真實 API request 與費用；`capabilities`、credential／config 檢查及 commute `plan` 都是離線操作。

## 安裝後設定

### 1. 設定 Google Routes API key

先在 Google Cloud project 啟用 billing 與 Routes API，建立只允許 Routes API、並依使用情境限制
來源的 API key。不要把 key 貼進對話、命令列、repository、一般 config 或 Skill 目錄。

在互動式 PowerShell 執行以下命令：

```powershell
python "$HOME\.agents\skills\google-routes\scripts\google_routes.py" credentials path
python "$HOME\.agents\skills\google-routes\scripts\google_routes.py" credentials set
python "$HOME\.agents\skills\google-routes\scripts\google_routes.py" credentials check
```

`credentials set` 會以隱藏輸入讀取 key，並保存到使用者層級的 TOML secret file；Windows 預設是
`%USERPROFILE%\.config\command1264-skills\credentials\google-routes.toml`。更新 key 時重新執行
`credentials set` 即可。完整限制、macOS／Linux 路徑及 Windows ACL 檢查見
[`google-routes` credential 說明](skills/google-routes/references/credentials.md)。

### 2. 建立 commute 私人設定

先查看程式實際選用的設定路徑：

```powershell
python "$HOME\.agents\skills\commute-analyzer\scripts\commute_analyzer.py" config path
```

Windows 新安裝的預設位置是
`%USERPROFILE%\.config\command1264-skills\commute-analyzer\config.json`。在該位置自行建立 UTF-8
JSON，並只在本機填入真實地址。例如：

```json
{
  "schema_version": "2",
  "locations": [
    {
      "id": "home",
      "label": "住家",
      "location": { "address": "請在本機填入住家地址" }
    },
    {
      "id": "rental",
      "label": "租屋處",
      "location": { "address": "請在本機填入租屋處地址" }
    }
  ],
  "utc_offset": "+08:00",
  "outbound_departure_time": "08:00",
  "return_departure_time": "18:00"
}
```

`locations` 可以保存住家、租屋處、住宿、公司、學校或其他用途，也可以是空 array，讓 request 全部
使用臨時位置。請勿加入 API key，也不要將設定檔 commit、貼到公開 Issue／PR 或放進同步資料夾。
建立後執行完全離線的檢查：

```powershell
python "$HOME\.agents\skills\commute-analyzer\scripts\commute_analyzer.py" config check
```

其他平台路徑、私人報告與 Windows 舊路徑遷移方式見
[`commute-analyzer` 私人資料說明](skills/commute-analyzer/references/private-data.md)。

### 3. 臨時評估應徵公司

應徵公司的地址會頻繁改變時，不必修改 config。請在本次 plan request 建立 Journey，起點可引用
已保存的 `location_id`，公司則使用 inline label/location；inline location 不會寫回 config：

```json
{
  "schema_version": "2",
  "weeks": 1,
  "weekdays": [1, 2, 3, 4, 5],
  "travel_modes": ["DRIVE"],
  "rate_limit_qpm": 60,
  "journeys": [
    {
      "id": "home-to-candidate",
      "label": "住家到本次應徵公司",
      "outbound": {
        "points": [
          { "location_id": "home" },
          {
            "label": "本次應徵公司",
            "location": { "address": "請只在私人 request 填入公司地址" }
          }
        ]
      },
      "return": { "reverse_outbound": true }
    }
  ]
}
```

將內容保存為不進版控的私人 `plan-request.json`，先產生離線 plan：

```powershell
Get-Content .\plan-request.json | python "$HOME\.agents\skills\commute-analyzer\scripts\commute_analyzer.py" plan > .\private-plan.json
```

此時尚未呼叫 API。檢查 plan 中的 request 數、最多 HTTP request 數、SKU、QPM 與 `plan_id`，
確認 Google Cloud quota 後，才依 Skill 提示決定是否執行 `run`。

每個 Journey 的 outbound 與 return 都能使用任意起點、終點及最多 10 個固定順序停靠點；return
也可明確指定與 outbound 不同的 Points。要比較住家與租屋處到同一家公司，建立兩個 Journeys 並在
各自 Points 引用不同 `location_id` 即可。只需單次路線、不需要未來工作日統計時，直接使用
`google-routes`。

詳細欄位、確認門檻、輸出與錯誤處理見
[`commute-analyzer` CLI contract](skills/commute-analyzer/references/cli-contract.md)。

## Repository 結構

```text
skills/<skill-name>/       可獨立安裝的 Skills
docs/agents/               Agent 按需指引
docs/adr/                  架構決策紀錄
docs/plans/                經確認的實作計畫
.github/ISSUE_TEMPLATE/    GitHub Issue Forms
scripts/                   Repository 驗證工具
tests/                     不需外部 secret 的測試
```

本專案的標準 domain 用語以 [`GLOSSARY.md`](GLOSSARY.md) 為準。

## 語言

`README.md`、`CONTRIBUTING.md`、Issue Forms、Agent 指引與 Skill 說明以繁體中文
為權威版本。程式碼、命令、API、schema 欄位與識別符保留必要英文。日後只有在
出現實際英文讀者需求時，才新增非權威英文翻譯。

## 參與方式

提交提案或錯誤前請閱讀 [`CONTRIBUTING.md`](CONTRIBUTING.md)。安全問題與可能
包含 secret 或私人位置的內容，請依 [`SECURITY.md`](SECURITY.md) 使用私密管道，
不要建立公開 Issue。

## License

[MIT](LICENSE)
