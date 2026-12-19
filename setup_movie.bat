@echo off
chcp 65001 >nul
title J.A.R.V.I.S. 電影模式安裝
echo ============================================
echo   J.A.R.V.I.S. 一鍵安裝（電影模式）
echo ============================================
where python >nul 2>nul || (echo [錯誤] 請先安裝 Python 3.11：https://www.python.org/downloads/ & pause & exit /b 1)
where ollama >nul 2>nul || (echo [錯誤] 請先安裝 Ollama：https://ollama.com/download/windows & pause & exit /b 1)
echo [1/5] 安裝 Python 相依套件...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt || (echo [錯誤] 套件安裝失敗 & pause & exit /b 1)
echo [2/5] 下載多模態大腦 qwen3.5:9b（文字+圖片，約 7.6GB）...
ollama pull qwen3.5:9b
echo [3/5] 備援大腦 qwen3:14b（可選，失敗不影響）...
ollama pull qwen3:14b || echo [略過] 備援模型未下載
echo [4/5] 下載聲紋模型（約 191MB，含雜湊驗證）...
python prepare_voice_models.py
echo [5/5] 建立桌面捷徑...
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\JARVIS.lnk');$s.TargetPath='%~dp0run_movie.bat';$s.WorkingDirectory='%~dp0';$s.Save()"
echo.
echo 安裝完成。雙擊桌面 JARVIS 捷徑，或執行 run_movie.bat。
echo 進 HUD 後按 F11 全螢幕，說 Hey Jarvis 喚醒。
echo 聲紋門禁：先執行 python main.py --enroll-voice 錄入，再把 config.json 的 voiceprint_enabled 改為 true。
pause
