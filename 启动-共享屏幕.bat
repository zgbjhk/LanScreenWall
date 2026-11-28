@echo off
chcp 65001 >nul
title 局域网屏幕墙 - 共享本机屏幕
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 没找到 python，请先安装 Python 3.8+ 并勾选 "Add to PATH"
  pause
  exit /b 1
)

python -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo 正在安装画面处理库 Pillow ...
  python -m pip install pillow
)

echo.
echo ============================================================
echo   共享本机屏幕给监看端。关闭窗口即停止共享。
echo ============================================================
echo.
echo   1. 自动寻找监看端（推荐）
echo   2. 手动指定监看端 IP
echo   3. 退出
echo.
set /p choice=请选择 [1/2/3]: 

if "%choice%"=="1" goto auto
if "%choice%"=="2" goto manual
if "%choice%"=="3" exit /b 0
goto :eof

:auto
echo.
set /p pwd=如果监看端设置了口令请输入（没有就直接回车）: 
if "%pwd%"=="" (
  python sharer.py
) else (
  python sharer.py --password "%pwd%"
)
echo.
echo 已停止共享。
pause
exit /b 0

:manual
echo.
set /p ip=请输入监看端的 IP 地址（例如 192.168.1.10）: 
set /p pwd=如果监看端设置了口令请输入（没有就直接回车）: 
if "%pwd%"=="" (
  python sharer.py --server %ip%
) else (
  python sharer.py --server %ip% --password "%pwd%"
)
echo.
echo 已停止共享。
pause
exit /b 0
