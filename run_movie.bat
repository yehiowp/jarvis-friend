@echo off
chcp 65001 >nul
title J.A.R.V.I.S.
cd /d %~dp0
start /min ollama serve
timeout /t 3 >nul
python main.py --movie
pause
