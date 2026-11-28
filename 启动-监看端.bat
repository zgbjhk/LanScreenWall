@echo off
chcp 65001 >nul
title 局域网屏幕墙 - 监看端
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
echo   启动监看端。关闭窗口即停止。
echo   如弹出 Windows 防火墙提示，请点“允许访问”。
echo ============================================================
echo.

:menu
echo   1. 无口令启动（局域网内任何电脑都能连）
echo   2. 设置口令启动（推荐，防止陌生人查看）
echo   3. 退出
set /p choice=请选择 [1/2/3]: 

if "%choice%"=="1" goto plain
if "%choice%"=="2" goto secure
if "%choice%"=="3" exit /b 0
goto menu

:plain
python viewer.py
echo.
echo 监看端已停止。
pause
exit /b 0

:secure
set /p pwd=请输入访问口令: 
if "%pwd%"=="" (
  echo 口令不能为空。
  goto menu
)
python viewer.py --password "%pwd%"
echo.
echo 监看端已停止。
pause
exit /b 0
