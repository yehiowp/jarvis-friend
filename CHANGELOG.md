# Changelog

## v1.4.0 — 2026-12-22（Mark 58 體驗功能，本地原創實作）
- 拍手喚醒＋迎賓 `jarvis/clap_wake.py`：本地瞬態特徵偵測（峰值/背景躍升/過零率/高頻代理量），連拍兩下＋安靜間隔＋8 秒冷卻防誤觸；只迎賓、不解鎖、不繞聲紋、不觸發工具/桌面控制；預設關閉（`clap_wake_enabled: false`），`--clap-wake` 啟用，迎賓稱呼走 config user_name
- Holo desk `jarvis/holo_desk.py`：說「啟動/關閉/切換全息桌面」或 `--holo` 切換圓形全息 HUD 工作台，沿用既有 HUD 技術棧、純介面切換不新增權限，輕量不加動畫迴圈
- 手勢 3D 預覽 `jarvis/gesture_preview.py`：說「開啟手勢預覽」或 `--preview`，握拳拖拉旋轉、捏合縮放、V 手勢平移範例幾何（可載入本地 .obj 線框），手勢只作用於預覽、不控制桌面；不接 3D 列印機
- 體驗概念借鑑、程式碼原創，不接雲端、不填金鑰；設計文件 `docs/MARK58_EXPERIENCE.md`
- 新增 24 項單元測試（合成拍手訊號/時間窗/冷卻/停用/不解鎖門禁、Holo 狀態機與指令解析、預覽變換數學與邊界），共 68 項；麥克風拍手與手勢實機效果尚未實測

## v1.3.0 — 2026-12-21（v2 第一期，使用者裁決）
- 稱呼走 config user_name（預設通用「你」，可自行改）
- Firewall Guard 唯讀版 `jarvis/firewall_guard.py`：白名單唯讀查詢（netsh 設定檔狀態、netstat 監聽/連線），報告暴露埠與高風險服務，變更只產待核准清單、絕不自動改規則；非 Windows 降級、查不到不宣稱安全；說「防火牆檢查」或 `--firewall-check`，稽核 source=firewall-guard
- 插話串流 `jarvis/barge_in.py`＋`Mouth.interrupt()`：播放中持續語音約 120ms 打斷 TTS 並接續聆聽（聲紋門禁照常）；預設關閉，`--barge-in` 啟用；無 AEC、建議耳機，無麥克風優雅降級
- 新增 14 項單元測試（mock 系統輸出/音訊幀），共 43 項；Windows 實機防火牆輸出與麥克風插話尚未實測

## 未發布 — Jarvis v2.0 更正版規格核對（2026-12-20）
- ChatGPT「助手」更正版規格抓回逐項核對：現況承認正確（qwen3.5:9b／SenseVoice／Kokoro／聲紋 fail-closed／天樞）、安全原則未違反、無編造完成宣稱；模型數字與延遲宣稱未查證標待核
- 核對與整合決策存 `docs/JARVIS_V2_SPEC_REVIEW_2026-12-20.md`：電影對照 15 項、創新 16 項、講話方式、防火牆守衛設計、三期路線；僅設計文件，未啟用功能、未改程式與 system_prompt.md，稱呼與第一期施工範圍待裁決
- GPT「自動納入好用功能」1.18–1.22 聲稱完成但無檔案與實機證據、版號與實際不一致，判定未驗證宣稱不寫入已完成，列待評估 backlog

## 未發布 — 桌面控制模組（agent-desktop）
- 新增 `jarvis/desktop_control.py`：透過本機 agent-desktop 讀 Windows 無障礙介面操作桌面；預設關閉（`desktop_control_enabled: false`），關閉零行為改變；`--desktop` 本次啟用
- 安全：程式白名單（預設 Notepad/Explorer/Calculator）、subprocess 參數陣列不用 shell、逾時控制；snapshot 低權限，click/type 先確認才執行，刪除/傳送/付款/購買類目標永不自動執行；全程稽核（source=desktop），snapshot 只在本機處理
- 語音/文字指令：「看桌面記事本有什麼」「點擊記事本的檔案」「在記事本的文字編輯器輸入…」；設計文件 `docs/DESKTOP_CONTROL.md`
- 限制：賈維斯須由桌面工作階段啟動，SSH/服務啟動看不到桌面；新增 9 項單元測試（mock subprocess）


## 天樞 NEXUS v1.4.1 — 2026-12-20
- 流域改名天樞 NEXUS（v1.4）並整合缺口核對結果（GPT 搜尋、Claude 核對）：已核實更新寫入情報總覽（台化入股富邦智能運算 10%、Sivers 接入 C24 上游節點非龍頭與 Q3 財務、惠特無塵室 13 億建置案、新盛力前三季營收、Nokia-BT 合作至 2034）
- 無法查證的持股／市佔數字一律標待核，不作已確認；惠特市佔不明存 null、LYSA 更正為申報餘額約 1,759 萬元；17 條鏈轉投資未逐筆驗收，不宣稱補齊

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
