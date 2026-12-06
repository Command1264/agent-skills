# 真實 API smoke test

這項測試會產生付費 API request，只在首次發布、HTTP adapter、認證、field mask、
response parser 或 Google contract 變更時，由維護者執行。一般查詢使用 `query`，不使用 smoke runner。

停止條件：輸入超過兩筆、同一 mode 超過一筆，或使用者沒有明確同意執行付費 smoke。runner 沒有
`--confirm-billable-smoke` 時會拒絕執行；Agent 不得在使用者同意前代為加上這個 flag。

1. 在 repository 外建立私人 query JSON，含一筆 `TWO_WHEELER` 與一筆 `DRIVE`；`request_id`
   同樣使用不含地址或人名的代號。不要把輸入檔或輸出加入 Git。
2. 執行 `python scripts/google_routes.py credentials check`，確認 secret file 有效且舊
   `GOOGLE_MAPS_API_KEY` 已移除。不要把 key 寫進命令歷史、文件或 smoke 輸入。
3. 執行：

```powershell
python scripts/smoke_test.py --confirm-billable-smoke C:\private\routes-smoke.json
```

runner 呼叫 API 前先在 stderr 顯示要送出的付費請求數與 travel mode。stdout 只輸出版本、
整體狀態、request 數、各 request 的 ID、mode、status 與 attempts；失敗的 request 另附
`error_code` 與 `http_status`（有 HTTP 回應時），不附 Google 錯誤訊息。不輸出位置、Place ID、路線時間、API key 或 Google raw response。提交驗收證據前仍要
人工檢查輸出已去識別化。Smoke runner 關閉一般查詢的重試，因此最多兩筆輸入就是
最多兩次實際 HTTP 呼叫。
