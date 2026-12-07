# 後續待辦

本文件記錄已確認、但尚未進入實作的跨版本工作。每個項目在開始前應建立或連結 GitHub Issue，
補齊範圍、相容性與驗收計畫；列在此處不代表已核准實作、API request 或任何 remote write。

## 使用者訊息與報告國際化

**狀態**：6 個 Skill 都已支援 `zh-TW` 與 `en`（#88、#91、#94、#97、#99、#100）；預設改英文進行中，見 #108  
**目標**：面向全球使用者時預設輸出英文，同時讓繁體中文等語言可以用可驗證、可維護的翻譯資源載入。

### 方向

- 將 CLI 診斷、錯誤說明、preview 摘要與 Markdown report 的人類可讀文字移出 domain logic；
  JSON 欄位、error codes、schema versions 與機器可讀值保持穩定，不隨語言改變。
- 預設 locale 設為英文，首批 bundled locales 至少包含英文與繁體中文。
- locale 選擇順序：`--locale` → 專用環境變數 → 私人 config 的 `locale` → 預設值；第一版不偵測作業系統語言。
  缺少翻譯、未知 locale 與 fallback 的 fail-safe 行為在 #88 實作時確認。
- language catalog 使用 UTF-8 JSON（2026-12-07 決定，見 #88），每種語言一個檔案，placeholder 用 `{name}`。
- 每個 Skill 自帶載入程式與 catalog，不跨 Skill 共用程式碼；repository 測試檢查各份載入程式一致。
- 2.x 維持繁體中文預設；預設改為英文與 #84 一起放到下一個 major。依 8 週規則，先發通知（#108 第一階段），最早 2027-02-02 才改。
- language catalog 只能保存訊息模板，不保存私人地址、API key、provider response 或 runtime config。
- 先建立 message key inventory 與 placeholder contract，再替換硬編碼訊息，避免以自由文字作為程式控制流。
- 更新目前「繁體中文為權威使用者文件」的文件政策時，分開定義 repository 文件語言與 runtime
  預設輸出語言；runtime 改為英文不會自動要求所有維護文件立即翻譯。

### 驗收條件

- 未指定 locale 時，所有新增的 CLI 人類可讀訊息與 Markdown report 預設為英文。
- 指定繁體中文時，關鍵 CLI 流程、錯誤、preview 與 report 均有完整翻譯，且沒有混入非預期語言。
- JSON stdout 仍是 strict JSON envelope；進度與診斷維持在 stderr，語言切換不改 schema 或 error code。
- 缺少 key、placeholder 不一致、無效 catalog 與未知 locale 有自動化測試及可操作的 fallback／錯誤。
- Windows、macOS、Linux 的 UTF-8 輸出與 catalog 載入測試通過，且不需要新增不必要的 production dependency。
- README、Skill 說明、CLI contract、examples 與 changelog 清楚說明 locale 設定、預設值及支援範圍。

## 建議順序

1. module 拆分已由 #58 完成（`scripts/` 下的 `commute_*` 模組）。
2. #88 已完成：以 google-routes 為第一批，確立 catalog 格式與 locale contract。
3. 其他 Skill 各開一個 Issue 沿用同一做法：commute-analyzer（#91）、idea-assessment（#94）、
   idea-refinement（#97）、skill-scan（#99）、new-project-worktree（#100）已完成。
4. #108：先發預設語言改變的通知，再隨下一個 major 改成英文。
