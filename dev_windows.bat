@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Toonix (dev)

rem Development mode: runs Toonix from the source code, no EXE.
rem   - saving a .py file in toonix\ restarts only the server (this window shows "Reloading")
rem   - saving a file in client\ needs only F5 in the browser (the server keeps running)
rem   - logs: this window (DEBUG) and %LOCALAPPDATA%\Toonix\logs\toonix.log; uses your REAL data in
rem     %LOCALAPPDATA%\Toonix\data (set TOONIX_DATA_DIR/TOONIX_LOG_DIR to test with a temporary folder)
rem Run setup_windows.bat once first. Details: docs\DEVELOPMENT.md
set "VPY=.venv313\Scripts\python.exe"
if not exist "%VPY%" (
  echo .venv313 not found. Run setup_windows.bat first.
  pause
  exit /b 1
)
set "TOONIX_LOG_LEVEL=DEBUG"
set "TOONIX_OPEN_BROWSER=1"
"%VPY%" -m toonix --dev
if errorlevel 1 pause
endlocal
