@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "C:\Users\淮\AppData\Local\Programs\Python\Python312\python.exe" (
  set "PYEXE=C:\Users\淮\AppData\Local\Programs\Python\Python312\python.exe"
) else (
  set "PYEXE=python"
)
echo 正在启动 越南配送助手 ...
echo 电脑访问 http://127.0.0.1:5001
echo 手机访问 http://本机IP:5001（需与电脑同一 WiFi，且防火墙放行 5001）
"%PYEXE%" app.py
pause
