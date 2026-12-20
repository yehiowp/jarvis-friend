# 藍牙遙控（手機當遙控器）

賈維斯在電腦上廣播一個 BLE GATT 服務，手機連上、通過 HMAC 認證後，
可以送固定白名單指令（音量、播放、打開流域、報時、每日報告等）。
**預設關閉**；沒啟用時不廣播、不佔資源、行為與之前完全相同。

## 安全邊界（先讀）

- 藍牙**不是門禁**：手機靠近或連線不會解鎖電腦、不會繞過聲紋。
  聲紋仍是主門；藍牙只是一支低權限遙控器。
- 只接受白名單裝置，且連線後必須通過 HMAC-SHA256 挑戰-回應才接受
  指令。認證失敗直接斷線、寫稽核日誌，連續失敗 3 次鎖定 5 分鐘。
- 指令是固定代碼白名單，只映射到既有低權限動作（權限分級 ≤ L3）。
  刪除、傳送訊息、購買、安裝、執行任意程式、任意文字輸入一律不開放；
  藍牙通道不接受自由文字，不直通 shell，也不直通 LLM。
- 每道指令帶遞增序號 + 時間戳 + HMAC，防重放；每分鐘上限 30 道。
- 共享密鑰在本機產生，只存 `data/bluetooth_remote.json`（`data/` 已在
  .gitignore，不進 repo），永不經藍牙傳輸。特徵值本身未要求鏈路加密：
  nonce 可公開，指令靠 HMAC 防偽造與重放，竊聽者最多看到「按了音量大」
  這類低敏感資訊。若日後要加鏈路加密（BLE bonding），需在實機驗證
  iOS 配對流程後再開。
- 所有藍牙事件寫入 `data/audit.jsonl`（source 為 `bluetooth`，
  裝置識別碼只記尾段）。

## 傳輸層選擇

| 方案 | 結論 |
|---|---|
| bleak | 不用。它是 GATT client（central），不能當 server 讓手機連。 |
| bless | 不用。Windows 需從 GitHub 安裝 pysetupdi（供應鏈風險），且 write callback 不暴露連線裝置識別碼，無法落實白名單。 |
| WinRT 直接呼叫（採用） | 官方 Windows GATT API（pywinrt 套件），read/write 事件帶 session device id，可做白名單。代價是 API 冗長，且**尚未在 Windows 實機驗證**。 |

核心邏輯（白名單、認證、防重放、速率限制、指令映射）與傳輸層分離，
已在無藍牙硬體的機器上以單元測試驗證；WinRT 傳輸層是薄封裝，
實機若有 API 差異，修正範圍限於 `WinRTBluetoothServer`。

## 啟用步驟（Windows 電腦組好後）

```powershell
pip install -r requirements.txt   # 含 winrt 套件（僅 Windows）
python main.py --bluetooth-setup  # 產生密鑰，畫面顯示一次，抄到手機端
python main.py --bluetooth        # 本次啟用；或把 config.json 的
                                  # bluetooth_remote_enabled 改 true 常駐
```

白名單：手機第一次連線會被拒（不在白名單），稽核日誌會記下裝置尾段；
完整裝置識別碼需從手機端 App 或 Windows 藍牙設定取得後加入：

```powershell
python main.py --bluetooth-allow <裝置識別碼>
```

注意：WinRT session device id 的實際格式（是否為 MAC、是否穩定、
iOS 隨機位址的影響）**待實機確認**。iOS 對未配對裝置使用隨機藍牙
位址，白名單可能需要改以配對（bonding）後的識別碼為準；這是實機
驗證的第一優先項目。若識別碼不穩定，寧可維持「白名單 + HMAC」雙重要求
並在每次更換時手動更新白名單，也不要拿掉白名單只靠密鑰。

## 手機端實際怎麼連（誠實限制）

目前**沒有**現成的賈維斯手機 App。HMAC 挑戰-回應需要手機端計算，
通用 BLE 工具做不到這一步：

- **nRF Connect（iOS/Android 通用工具）**：可以掃描、連線、讀寫特徵值，
  適合驗證「電腦有沒有在廣播、服務 UUID 對不對」，但它不能替你算
  HMAC，所以**無法完成認證、送不了指令**。iOS 捷徑也沒有 BLE 寫入
  動作，同樣不行。
- **Bluefy 瀏覽器 + `tools/ble_remote.html`（建議路徑，未實機驗證）**：
  iPhone 的 Safari 不支援 Web Bluetooth，Bluefy 是支援 Web Bluetooth
  的 iOS 瀏覽器。把 `tools/ble_remote.html` 放到一個 HTTPS 網址
  （Web Bluetooth 要求安全內容；頁面本身不含密鑰，密鑰在手機上輸入、
  只存手機 localStorage），用 Bluefy 開啟，填密鑰與裝置識別碼，
  按「連線並認證」後即可按鈕送指令。限制：Bluefy 需保持前景，
  iOS 背景會暫停藍牙；HTTPS 託管方式（自架憑證或靜態託管）待決定。
- **參考 client（測試用）**：`tools/ble_remote_client.py` 用 bleak 從
  另一台電腦送指令，實機驗證時先用它確認協定，再處理手機端。
- **未來選項**：自製 iOS App（CoreBluetooth）體驗最好，但需 Apple
  Developer 帳號與上架/側載流程，不在本模組範圍。

## 協定摘要

服務 UUID `6a617276-6973-4000-8000-000000000001`，特徵值：

| 特徵值 | UUID 尾碼 | 操作 | 內容 |
|---|---|---|---|
| challenge | …0002 | read | 32 bytes nonce（30 秒有效，白名單外讀不到） |
| auth | …0003 | write | HMAC hex：`HMAC(secret, "jarvis-ble-auth\0" + device_id + "\0" + nonce)` |
| command | …0004 | write | JSON `{"seq","ts","cmd","mac"}`，mac 為 `HMAC(secret, "jarvis-ble-cmd\0" + device_id + "\0" + seq + "\0" + ts + "\0" + cmd)` |
| status | …0005 | read/notify | 最近一次指令的回覆文字 |

指令代碼：`vol_up`、`vol_down`、`mute`、`play_pause`、`next_track`、
`prev_track`、`open_atlas`、`time_now`、`date_today`、`system_status`、
`daily_report`。

## Windows 實機待驗證清單

1. WinRT 套件在 Python 3.11 安裝與 import（版本 3.1–3.x）。
2. `GattServiceProvider` 建立、特徵值建立、廣播是否成功；手機掃不掃得到。
3. read/write 事件的 session device id 格式與穩定性（iOS 隨機位址問題）。
4. iOS（Bluefy / nRF Connect）連線、讀 challenge、寫 auth/command 的
   MTU 與 write-with-response 行為；JSON 指令約 150 bytes，可能需要
   長寫入（long write）支援。
5. 認證失敗時 `session.close()` 是否真的斷線；notify 是否送達。
6. 電腦藍牙休眠/喚醒、賈維斯重啟後的廣播恢復。
7. 參考 client（bleak）先行驗證協定，再驗手機端。
