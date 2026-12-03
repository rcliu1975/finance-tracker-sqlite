# Data Layer Notes

這個目錄是前端的資料層，目前只支援 SQLite。

- `app-data-backend.js`
  前端固定依賴的 backend 入口，目前直接回傳 SQLite backend。
- `app-runtime.js`
  讀取 `app-config.js`，決定 SQLite HTTP bridge、帳密登入或 seed fallback 模式。
- `app-session.js`
  前端 session/bootstrap 初始化入口，負責組合 runtime、backend 與啟動畫面狀態。
- `sqlite-data-backend.js`
  SQLite backend。優先連 SQLite HTTP bridge；若沒設定 API base URL，才退回 seed JSON + `localStorage` fallback。
- `app-data-backend.js` 以外的 backend 介面細節，請直接看 `sqlite-data-backend.js`。
