@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
set "HERE=%~dp0"
set "PY="

REM 1) explicit env var
if defined PSRUN_PY if exist "%PSRUN_PY%" set "PY=%PSRUN_PY%"

REM 2) project venv
if not defined PY if exist "%HERE%.venv\Scripts\python.exe" set "PY=%HERE%.venv\Scripts\python.exe"

REM 3) probe: only accept an interpreter that can import uvicorn
if not defined PY (
  for %%P in (
    "C:\Users\Aaron\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
    "D:\python\python.exe"
    "python"
  ) do (
    if not defined PY (
      %%~P -c "import uvicorn" >nul 2>&1 && set "PY=%%~P"
    )
  )
)

if not defined PY (
  echo.
  echo [ERROR] no python with uvicorn found.
  echo         create .venv in this folder, or set PSRUN_PY
  pause
  exit /b 1
)

cd /d "%HERE%api"

REM 2026-11-27：服务日志落盘（原来只打控制台，重启就丢，出事无法回溯）
REM 用 ASCII 目录名：bat 在 chcp 936 下对中文路径做重定向会失败（实测 _日志 建不出来）
set "LOGDIR=%HERE%logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "LOGFILE=%LOGDIR%\service.log"

:run
echo.
echo [%date% %time%] service starting  http://127.0.0.1:8765  (LAN: http://本机IP:8765)
echo                 python: %PY%
echo                 log   : %LOGFILE%
echo                 Ctrl+C to quit; auto restart in 3s after abnormal exit
REM 2026-12-02 厅长：改成 0.0.0.0 —— 127.0.0.1 只有本机能连，内网（192.168.1.x）打不开
"%PY%" -m uvicorn server:app --host 0.0.0.0 --port 8765 >> "%LOGFILE%" 2>&1
echo.
echo [%date% %time%] exited, restart in 3s (close this window to stop)
timeout /t 3 >nul
goto run
