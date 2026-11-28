@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Toonix

rem Double-click to use Toonix. The first run installs everything automatically.
set "VPY=.venv313\Scripts\python.exe"

if not exist "%VPY%" goto run_setup
"%VPY%" -c "import fastapi, uvicorn, cv2, onnxruntime, rapidocr, ctranslate2, sentencepiece" >nul 2>&1
if errorlevel 1 goto run_setup
goto models

:run_setup
echo Toonix is not installed yet. Running the automatic setup...
call "%~dp0setup_windows.bat" nopause
if errorlevel 1 goto failed

:models
rem Quick check; downloads only what is missing or damaged.
"%VPY%" -m toonix.setup_models
if errorlevel 1 goto failed

echo.
echo Starting Toonix in its own window (the browser is used only if the window cannot open).
echo Closing the Toonix window stops it.
echo.
"%VPY%" -m toonix --window
if errorlevel 1 goto failed
goto finish

:failed
echo.
echo Toonix could not start. Read the message above.
pause
exit /b 1

:finish
endlocal
