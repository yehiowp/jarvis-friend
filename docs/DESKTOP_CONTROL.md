# 桌面控制（agent-desktop）

賈維斯透過本機 [agent-desktop](https://github.com/vercel-labs/agent-desktop)
（Vercel Labs，Apache-2.0，Rust CLI）讀取作業系統無障礙介面
（Windows UI Automation），取得每個可操作元素的編號（ref），再照編號
點擊/輸入。不截圖、不搶滑鼠、工具本身無模型、無金鑰。

## 啟用方式

1. 安裝 agent-desktop：`npm install -g agent-desktop`，或從官方
   GitHub Releases 下載原生執行檔。
2. 啟用（二選一）：
   - `python main.py --desktop`（本次啟用）
   - `config.json` 改 `"desktop_control_enabled": true`
3. 執行檔位置：`desktop_control_exe` 指定完整路徑；留空時自動找
   `%USERPROFILE%\agent-desktop-test\node_modules\agent-desktop\bin\`、
   `%USERPROFILE%\.agent-desktop\bin\` 與 PATH。

## 指令

- 「看桌面記事本有什麼」— snapshot 白名單程式，唸出元素數量與名稱
- 「點擊記事本的檔案」— 先問確認，說「確認」才點擊
- 「在記事本的文字編輯器輸入你好」— 先問確認，說「確認」才輸入

## 安全邊界（比照藍牙遙控）

- 預設關閉，關閉時零行為改變、不呼叫任何外部程式
- 程式白名單 `desktop_control_allowlist`（預設 Notepad / Explorer /
  Calculator），白名單外程式 snapshot/click/type 一律拒絕
- subprocess 參數陣列、不用 shell；每次呼叫有逾時
  （`desktop_control_timeout_seconds`，預設 15 秒）
- 動作分級：snapshot 為 L1 讀取；click/type 為 L3 設備控制，一律先經
  既有確認流程；元素名稱涉及刪除/傳送/付款/購買/轉帳（L4/L5）永不
  自動執行，執行前還會複驗一次
- 所有操作寫稽核 `data/audit.jsonl`（source=`desktop`）
- snapshot 內容只在本機處理，只唸出元素數量與名稱，不外送、不存檔

## 桌面工作階段限制（重要）

agent-desktop 只能看到啟動它的工作階段的桌面。賈維斯必須由使用者登入
桌面後啟動（雙擊捷徑/批次檔、開機自動登入後啟動）；透過 SSH 連入或
以系統服務方式啟動的賈維斯在 session 0，看不到使用者桌面，snapshot
會回 APP_NOT_FOUND / WINDOW_NOT_FOUND。這是 Windows 的工作階段隔離，
不是工具故障。

## 未驗證

- snapshot JSON 結構以防禦式解析（遞迴找 ref/name/role），實際欄位若與
  預期不同，元素可能讀不到；首次在桌面實測後依實際輸出調整。
- 沒有無障礙介面的程式（部分遊戲、自繪 UI）讀不到元素。
