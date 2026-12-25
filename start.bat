@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 深圳配送助手 - 一键启动

echo ============================================
echo   深圳配送助手 Shenzhen Delivery  一键启动
echo ============================================

rem ---- 1. 找一个可用的 Python ----
set "PYEXE="
py -3 -c "import sys" >nul 2>nul && set "PYEXE=py -3"
if not defined PYEXE (
  python -c "import sys" >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYEXE if exist "D:\software\ancoda\python.exe" set "PYEXE=D:\software\ancoda\python.exe"

if not defined PYEXE (
  echo [错误] 没有检测到 Python。
  echo 请先安装 Python 3.10 及以上版本：https://www.python.org/downloads/
  echo 安装时务必勾选 "Add Python to PATH"，装好后重新双击本文件。
  start "" https://www.python.org/downloads/
  pause
  exit /b 1
)
echo [1/3] 使用 Python：%PYEXE%

rem ---- 2. 首次运行自动安装依赖 ----
%PYEXE% -c "import flask,requests,bs4" >nul 2>nul
if errorlevel 1 (
  echo [2/3] 首次运行，正在安装依赖，约 1 分钟 ...
  %PYEXE% -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  if errorlevel 1 %PYEXE% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
  )
) else (
  echo [2/3] 依赖已就绪
)

rem ---- 3. 启动服务并自动打开浏览器 ----
echo [3/3] 正在启动服务 ...
start "" /min cmd /c "timeout /t 3 >nul & start "" http://127.0.0.1:5001"
echo.
echo   电脑访问：http://127.0.0.1:5001
echo   手机访问：http://本机IP:5001 （同一 WiFi，防火墙放行 5001）
echo   演示账号：13800000001 / 123456
echo   关闭本窗口即停止服务
echo.
%PYEXE% app.py
pause
