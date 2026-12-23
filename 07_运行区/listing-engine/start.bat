@echo off
set PYTHONUTF8=1
"%~dp0.python\python.exe" "%~dp0tools\server.py" start --open
if errorlevel 1 pause
