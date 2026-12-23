@echo off
chcp 65001 >nul
REM ============================================================
REM  生图流水线 · 运行入口
REM  用法：
REM     跑图.bat 92 --plan      只看工序表，不连 PS
REM     跑图.bat 92 --run       真出图（需先打开 Photoshop）
REM     跑图.bat check          环境自检
REM     跑图.bat check --ps     自检 + 验 PS 通道
REM
REM  换机器只需：pip install -r requirements.txt
REM  解释器查找顺序：%PSRUN_PY% → 07_运行区\.venv → py -3 → python
REM ============================================================
setlocal
set "HERE=%~dp0"
set "PSRUN_ROOT=%HERE%psrun"
set "PSRUN_DATA=%HERE:~0,-1%"
REM 2026-11-06：飞书授权已恢复，默认走在线；离线时才手动 set PSRUN_OFFLINE=1

if not defined PSRUN_PY if exist "%HERE%.venv\Scripts\python.exe" set "PSRUN_PY=%HERE%.venv\Scripts\python.exe"
if not defined PSRUN_PY (
    for /f "usebackq delims=" %%i in (`py -3 -c "import sys;print(sys.executable)" 2^>nul`) do set "PSRUN_PY=%%i"
)
if not defined PSRUN_PY set "PSRUN_PY=python"

cd /d "%HERE%psrun"

if /i "%1"=="check" (
    shift
    "%PSRUN_PY%" check_env.py %1 %2
    goto :end
)
if "%~1"=="" (
    echo 用法: 跑图.bat ^<需求编号^> [--plan^|--run]   ^|   跑图.bat check [--ps]
    goto :end
)
"%PSRUN_PY%" suite.py %*
:end
pause
