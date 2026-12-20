# Changelog

## 未發布 — 藍牙遙控模組
- 新增 `jarvis/bluetooth_remote.py`：BLE GATT server（Windows WinRT），手機當遙控器送固定白名單低權限指令（音量/媒體/流域/報時/狀態/每日報告）；預設關閉（`bluetooth_remote_enabled: false`），關閉時零行為改變
- 安全：白名單裝置 + HMAC-SHA256 挑戰-回應 fail-closed，失敗斷線/稽核/鎖定；指令帶序號+時間戳+MAC 防重放，速率限制；藍牙不解鎖、不繞過聲紋，不接受任意文字/shell/LLM 直通
- 密鑰與白名單存本地 `data/bluetooth_remote.json`（不進 repo）；`--bluetooth-setup` / `--bluetooth-allow` / `--bluetooth` CLI
- 參考 client `tools/ble_remote_client.py`、手機遙控頁 `tools/ble_remote.html`（Bluefy + Web Bluetooth，需 HTTPS）、設計文件 `docs/BLUETOOTH_REMOTE.md`
- 新增 16 項單元測試（認證成功/失敗、白名單外拒絕、重放拒絕、高權限指令拒絕、預設關閉等）；WinRT 傳輸層尚未在 Windows 實機驗證

## v1.2.1 — 2026-12-19
- 修 Kokoro 本地語音三個問題：補 `misaki[zh]` 相依（缺它中文 G2P 直接失敗、每句靜默退回線上 Edge）、改用 v1.1-zh 模型與男聲 `zm_012`（原 `zf_xiaoxiao` 是 v1.0 女聲）、拼接全部音訊片段（原只取第一段，長句會被截斷）；新增對應單元測試

## v1.2.0 — 2026-12-19
- 流域升級 v1.3：24 條鏈龍一/龍二/龍三（ChatGPT「助手」草案，小滴對照快照名冊核對 151 個代號、修正惠特市場等錯誤）、補齊觀察公司、每鏈題材發酵推演（觸發/傳導/指標/時間窗/失效）、轉投資潛力層（力成→超豐、中美晶→環球晶/台特化/朋程、台化→福懋、Nokia→Infinera、Sivers 子公司）；17 條鏈轉投資待查、信心低者標待核

## v1.1.0 — 2026-12-19
- 流域產業鏈情報地圖升級 v1.2 並接入賈維斯：說「打開流域」「打開流域看世芯」開啟離線地圖
- 流域新增情報總覽首頁、追蹤清單＋筆記、Markdown 研究簡報匯出、深色 HUD 主題
- 補齊 AI ASIC 與矽智財（世芯-KY）、光通訊與電信設備（Nokia）兩條鏈，台化加入塑膠樹脂；Sivers 未在快照內標示待接入，不捏造數據

## v1.0.1 — 2026-12-19
- 聲紋門禁改 fail-closed：啟用門禁卻未錄入時停用語音指令（不再退回無門禁）；沒錄音或比對出錯一律拒絕。新增對應單元測試（共 16 項）
- README 更新至 v1.0 電影模式快速開始；`setup_movie.bat` Python 版本訊息統一為 3.11

## v1.0.0 電影模式 — 2026-12-19
- `--movie` 一鍵全開：HUD + Hey Jarvis 喚醒 + 手勢 + 每日 20:00 報告 + 開機問候
- HUD 開機序列動畫、核心外圈聲波環、狀態同步
- 聲紋門禁：sherpa-onnx 中文 3D-Speaker，`--enroll-voice` 錄 3 句加密保存；啟用後只接受你的聲音（門檻 0.70 可調）
- `setup_movie.bat` 一鍵安裝：套件、qwen3:14b、qwen2.5vl:7b、聲紋模型、桌面捷徑

## v0.3.0 — 2026-12-19
- 電影風 HUD：弧形反應爐核心動畫、CPU/記憶體/GPU VRAM 即時面板、模組狀態、活動紀錄、指令輸入（`--hud`，只綁 127.0.0.1:8765）
- 權限分級 L0–L5 分類與稽核日誌 `data/audit.jsonl`
- 每日 20:00 自動報告排程（`--schedule`）
- GitHub 研究：採用 ankitjha67/JARVIS 為 Pro 基底客製（另包 `jarvis-pro.zip`），評估紀錄見 `docs/GITHUB_RESEARCH.md`

## v0.2.0 — 2026-12-19
- 常駐喚醒詞 "Hey Jarvis"（openWakeWord，CPU），喚醒後追問窗口 6 秒
- 自然語音：Edge 神經語音 zh-TW-YunJheNeural，失敗退回 Windows SAPI 離線語音
- 螢幕理解：截圖只在記憶體，本地視覺模型 qwen2.5vl:7b 回答後卸載
- 合併 ChatGPT「助手」專案設計規格：`system_prompt.md` 核心指令、`memory/profile.json` 設定檔
- 長期記憶模組（分類/來源/可信度/狀態）與待辦模組、每日報告產生
- 合併對照與未實作清單見 `docs/MERGE_NOTES.md`

## v0.1.0 — 2026-12-19
- 本地 LLM 大腦（Ollama qwen3:14b）、faster-whisper 語音辨識、SAPI 語音合成
- MediaPipe 手勢控制滑鼠（移動/點擊/拖曳/捲動/張掌暫停）與 HUD
- 白名單工具指令與危險動作確認
