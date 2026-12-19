@echo off
chcp 65001 >nul
cd /d %~dp0
if not exist .venv\Scripts\python.exe (
  echo 尚未建立虛擬環境，請先看 README.md 安裝步驟。
  pause
  exit /b 1
)
.venv\Scripts\python.exe main.py --gesture --wake --hud --schedule
pause
