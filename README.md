# J.A.R.V.I.S. 本地版 v1.4.0 電影模式

給你的 RTX 5060 Ti 16GB 電腦用的本地 AI 管家：**電影風 HUD + 常駐喚醒詞 + 本地 LLM 大腦 + 本地語音辨識 + 自然語音 + 螢幕理解 + 攝影機手勢控制滑鼠 + 聲紋門禁**。

危險動作走白名單與確認，不讓 LLM 任意執行 shell 指令。

## 快速開始（Windows，Python 3.11 + Ollama 先裝好）

1. 雙擊 `setup_movie.bat`：裝套件、下載 qwen3.5:9b（大腦＋視覺共用）／聲紋模型、建桌面捷徑。
2. 錄聲紋：`python main.py --enroll-voice` 念三句，設聲紋檔密碼；再把 `config.json` 的 `voiceprint_enabled` 改 `true`。
3. 雙擊桌面 JARVIS（或 `run_movie.bat`）：HUD 開機序列跑完按 F11 全螢幕，說 **Hey Jarvis** 下指令。

聲紋邊界：啟用後每句語音指令先比對聲紋，相似度不到 0.70（`voiceprint_threshold` 可調）直接拒絕；沒錄入、沒錄音或比對出錯一律不放行（fail-closed）。聲紋是辨識不是密碼，防不了高品質錄音重播，付款／交易仍要本人確認。HUD 裡打字下的指令不經聲紋（HUD 只綁 127.0.0.1 本機）。

## Mark 58 體驗功能（v1.4.0，本地原創實作）

體驗概念借鑑、程式碼原創，不接雲端、不填金鑰、不擴大權限。詳見 `docs/MARK58_EXPERIENCE.md`。

- **拍手喚醒＋迎賓**（預設關閉）：`python main.py --clap-wake` 或 config `clap_wake_enabled: true`；連拍兩下迎賓。只迎賓，**不解鎖、不繞聲紋、不觸發工具/桌面控制**，後續指令仍走聲紋門禁（若啟用）。
- **Holo desk 全息桌面**：說「啟動全息桌面」/「關閉全息桌面」，或 `python main.py --holo`；圓形全息 HUD 工作台，純介面切換。
- **手勢 3D 預覽**：說「開啟手勢預覽」/「關閉預覽」/「重置預覽」，或 `--preview`；握拳拖拉旋轉、捏合縮放、V 手勢平移範例幾何，手勢只作用於預覽、不控制桌面。HUD 預覽畫布也可滑鼠拖拉/滾輪縮放。

## 架構

| 模組 | 檔案 | 技術 |
|---|---|---|
| 喚醒 | `jarvis/wake.py` | openWakeWord「Hey Jarvis」，CPU 常駐不占 VRAM |
| 大腦 | `jarvis/brain.py` | Ollama 本地模型，預設 `qwen3.5:9b` |
| 耳朵 | `jarvis/ears.py` | SenseVoice 中文優先（sherpa-onnx CPU），失敗退回 faster-whisper `large-v3-turbo` |
| 嘴巴 | `jarvis/mouth.py` | Kokoro-82M v1.1-zh 本地中文男聲 `zm_012`，失敗退回 Edge 台灣男聲，再退回 Windows SAPI |
| 螢幕眼睛 | `jarvis/eyes.py` | 截圖（只在記憶體）→ Ollama 視覺模型 `qwen3.5:9b`，回答完卸載釋放 VRAM |
| 手勢 | `jarvis/hands.py` | MediaPipe Hands + OpenCV HUD + PyAutoGUI |
| 工具 | `jarvis/actions.py` | 白名單指令：時間、系統狀態、截圖、音量、媒體、開程式/網站、搜尋 |
| 主程式 | `main.py` | 文字 / 語音 / 喚醒 / 手勢模式切換 |

## 安裝（Windows）

前置：Python 3.11、NVIDIA 驅動、Ollama。

```powershell
ollama pull qwen3.5:9b
cd jarvis
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

VRAM 排程（16GB）：大腦與視覺共用同一個 qwen3.5:9b 多模態模型，不用換出換入；聽覺 SenseVoice 走 CPU、語音 Kokoro 走 CPU，都不占 VRAM。Whisper 只在 SenseVoice 失敗時退回使用。

## 執行

```powershell
# 完整版：常駐喚醒 + 手勢
python main.py --gesture --wake

# 只喚醒語音
python main.py --wake

# 按 Enter 說話（不用喚醒詞）
python main.py

# 只手勢 / 文字測試 / 無硬體示範
python main.py --gesture-only
python main.py --text
python main.py --demo
```

喚醒流程：說 **"Hey Jarvis"** → 它回「我在，你」→ 說指令 → 回答完 6 秒內可直接追問，不用再喚醒。openWakeWord 沒有預訓練的中文「賈維斯」模型，所以喚醒詞是英文；之後訓練自訂模型後把路徑填進 `config.json` 的 `wake_model_path` 即可換中文喚醒。誤觸或叫不醒時調 `wake_threshold`（0.55 預設，調低更靈敏）。

## 自然語音與隱私取捨

預設 `tts_engine: "kokoro"` 用 Kokoro-82M v1.1-zh 本地中文男聲 `zm_012`（需 `misaki[zh]`，已列入 requirements），回覆文字不外送。Kokoro 不可用時會退回微軟 Edge 台灣男聲，**該句文字會送到微軟伺服器合成**；完全禁止外送時把 `config.json` 改成 `"tts_engine": "sapi"`，只用 Windows 內建離線語音。

## 螢幕理解

說「看一下螢幕，這個錯誤是什麼意思」「螢幕上有什麼」「分析畫面」即可。截圖只存在記憶體、只送本地 Ollama、不寫入硬碟。看不清的內容它被要求明說，不捏造。

## 手勢

| 手勢 | 動作 |
|---|---|
| 食指伸出 | 移動滑鼠 |
| 拇指與食指捏合 | 左鍵點擊 |
| 握拳 | 按住拖曳，鬆開結束 |
| 食指 + 中指（V）上下移動 | 捲動頁面 |
| 五指張開維持 0.7 秒 | 暫停 / 恢復手勢控制 |
| 視窗按 Q 或 Esc | 關閉手勢視窗 |

緊急停止：把滑鼠甩到螢幕左上角，PyAutoGUI failsafe 會觸發。

## 語音指令範例

- 「Hey Jarvis」→「現在幾點」／「電腦狀態」
- 「看一下螢幕，這頁在講什麼」
- 「打開記事本」／「打開 YouTube」／「打開檔案總管」
- 「打開流域」／「打開流域看世芯」→ 開啟產業鏈情報地圖（`atlas.html`＋`atlas/` 切片，賈維斯會用 127.0.0.1 本機伺服器開啟；不要直接雙擊 atlas.html，瀏覽器會擋切片載入）
- 「搜尋 RTX 5060 Ti 微調教學」
- 「音量大一點」／「靜音」／「下一首」／「截圖」
- 「關閉視窗」→ 會先問確認
- 其他問題交給本地 LLM 回答

## 桌面控制（agent-desktop，預設關閉）

透過本機 [agent-desktop](https://github.com/vercel-labs/agent-desktop)
（Vercel Labs，Apache-2.0）讀取 Windows 無障礙介面，讓賈維斯看懂並操作
桌面程式，不截圖、不搶滑鼠。安全邊界比照藍牙遙控：

- 預設關閉（`desktop_control_enabled: false`），關閉時零行為改變
- 程式白名單（預設 Notepad / Explorer / Calculator），白名單外一律拒絕
- 讀取（snapshot）為低權限；點擊/輸入先問確認才執行；刪除/傳送/付款/
  購買類目標永不自動執行；所有操作寫稽核 `data/audit.jsonl`
- snapshot 內容只在本機處理，不外送

```powershell
npm install -g agent-desktop        # 或下載官方 release 執行檔
python main.py --desktop            # 本次啟用；或 config 改 desktop_control_enabled: true
```

啟用後可說：「看桌面記事本有什麼」「點擊記事本的檔案」
「在記事本的文字編輯器輸入你好」。

**桌面工作階段限制**：賈維斯必須由登入桌面後啟動（雙擊捷徑/批次檔），
透過 SSH 或系統服務啟動看不到桌面（Windows session 隔離），snapshot 會失敗。
執行檔位置可由 `desktop_control_exe` 指定，留空時自動找
`%USERPROFILE%\agent-desktop-test\...` 與 PATH。設計文件見
`docs/DESKTOP_CONTROL.md`。

## 設定

改 `config.json`：大腦/視覺模型、Whisper 裝置、攝影機編號、TTS 引擎與聲音、喚醒門檻、追問秒數。
若 Whisper CUDA 報 cuDNN 錯誤，程式會自動退回 CPU `small` 模型；要恢復 GPU 速度，請安裝對應 CUDA/cuDNN 後重啟。

## 測試

```powershell
python -m unittest discover -s tests -v
```

測試涵蓋手勢分類、指令路由、喚醒門檻/冷卻、螢幕意圖偵測與 TTS 分句，不需要攝影機、麥克風或 Ollama。

## 已知限制

1. 喚醒詞是英文 "Hey Jarvis"；中文喚醒需自訓 openWakeWord 模型。
2. 預設語音是本地 Kokoro，完全離線；只有 Kokoro 不可用退回 Edge 時該句才會外送（見上方隱私取捨，可改 sapi 完全禁止）。
3. LLM 不自行選工具；工具由確定性路由觸發，這是刻意的安全取捨。
4. 長期記憶是本機檔案＋中文 n-gram 語意搜尋，還沒接向量資料庫（embedding）。

## 藍牙遙控（手機當遙控器，預設關閉）

電腦廣播 BLE GATT 服務，手機通過白名單 + HMAC 認證後可送固定白名單指令
（音量、播放/暫停、下一首、打開流域、報時、電腦狀態、今日報告）。
藍牙不是門禁：不解鎖、不繞過聲紋；刪除/傳送/購買/安裝/任意文字一律不開放。

```powershell
python main.py --bluetooth-setup          # 產生密鑰（本地 data/，不進 repo）
python main.py --bluetooth-allow <裝置識別碼>
python main.py --bluetooth                # 本次啟用；或 config 改 bluetooth_remote_enabled: true
```

手機端沒有現成 App：nRF Connect 只能驗證廣播、算不了 HMAC；建議路徑是
Bluefy 瀏覽器開 `tools/ble_remote.html`（需 HTTPS 託管）。完整設計、安全
邊界、協定與 Windows 實機待驗證清單見 `docs/BLUETOOTH_REMOTE.md`。
**WinRT 傳輸層尚未在 Windows 實機驗證**；核心認證邏輯已有單元測試。

## 設定

改 `config.json`：大腦/視覺模型、Whisper 裝置、攝影機編號、TTS 引擎與聲音、喚醒門檻、追問秒數。
若 Whisper CUDA 報 cuDNN 錯誤，程式會自動退回 CPU `small` 模型；要恢復 GPU 速度，請安裝對應 CUDA/cuDNN 後重啟。

## 測試

```powershell
python -m unittest discover -s tests -v
```

測試涵蓋手勢分類、指令路由、喚醒門檻/冷卻、螢幕意圖偵測與 TTS 分句，不需要攝影機、麥克風或 Ollama。

## 已知限制

1. 喚醒詞是英文 "Hey Jarvis"；中文喚醒需自訓 openWakeWord 模型。
2. 預設語音是本地 Kokoro，完全離線；只有 Kokoro 不可用退回 Edge 時該句才會外送（見上方隱私取捨，可改 sapi 完全禁止）。
3. LLM 不自行選工具；工具由確定性路由觸發，這是刻意的安全取捨。
4. 長期記憶是本機檔案＋中文 n-gram 語意搜尋，還沒接向量資料庫（embedding）。

## v1.3.0 新增

- Firewall Guard 唯讀版：說「防火牆檢查」或 `python main.py --firewall-check`，只報告防火牆/監聽埠/暴露狀態，絕不自動改規則，變更建議列待核准清單。
- 插話串流：`python main.py --barge-in` 啟用後，播放中說話可打斷並接續聆聽（預設關閉；無回音消除，建議戴耳機）。
