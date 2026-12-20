# v2 第一期：Firewall Guard 唯讀版＋插話串流（v1.3.0）

使用者 2026-12-21 裁決施工（稱呼與第一期範圍）。規格基準：`docs/JARVIS_V2_SPEC_REVIEW_2026-12-20.md`。

## Firewall Guard 唯讀版（`jarvis/firewall_guard.py`）

- 只跑固定白名單唯讀查詢（參數陣列、不用 shell、10 秒逾時）：Windows `netsh advfirewall show allprofiles state`、`netstat -ano -p TCP/UDP`；Linux 降級只列 `ss -tln` 監聽埠。
- 報告：防火牆設定檔狀態、監聽埠與對外（非 loopback）暴露、高風險埠（RDP/SMB/Telnet/FTP/VNC/Redis/MongoDB 等）、對外連線計數。
- **絕不自動改規則、不開埠、不關防火牆、不需管理員權限變更**；變更建議只產出待核准清單，執行須另行明確授權與核准流程（特權執行器未實作，屬後續期）。
- fail-closed：查不到/解析失敗/非 Windows 都明說未取得或降級，不宣稱安全。不存原始封包與憑證；語音指令檢查寫稽核日誌（source=firewall-guard）。
- 用法：說「防火牆檢查」，或 `python main.py --firewall-check`。

## 插話串流 barge-in（`jarvis/barge_in.py`＋`Mouth.interrupt()`）

- TTS 播放中，麥克風能量持續超過門檻約 120ms 即打斷：清播放佇列、停目前播放、語音迴圈直接進入聆聽；停止說話≠取消已執行任務。打斷後的新指令仍走聲紋門禁（若啟用）。
- 預設關閉（`barge_in_enabled: false`），`--barge-in` 本次啟用；門檻 `barge_in_threshold_rms`（預設 900）。
- 限制（明說）：尚無 AEC 回音消除，喇叭外放時 TTS 可能自我觸發，建議戴耳機；無麥克風/缺套件優雅降級不崩潰。規格的插話 P95≤250ms 為驗收目標，未在實機驗證。

## 未驗證

Windows 實機的防火牆/netstat 實際輸出、麥克風插話延遲與誤觸率，尚未在目標電腦實測；單元測試以 mock 系統輸出/音訊幀驗證邏輯。
