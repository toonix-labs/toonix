@echo off
rem Builds dist\Toonix (PyInstaller) and then dist\Toonix-Setup.exe (Inno Setup 6). Details: docs\INSTALLER.md
setlocal
cd /d "%~dp0.."
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Inno Setup 6 not found. Install it: winget install -e --id JRSoftware.InnoSetup
  exit /b 1
)
call packaging\build_windows.bat || exit /b 1
for /f "delims=" %%V in ('.venv313\Scripts\python.exe -c "import toonix; print(toonix.__version__)"') do set "VER=%%V"
"%ISCC%" /DAppVersion=%VER% packaging\toonix.iss || goto failed
echo Built: dist\Toonix-Setup.exe (version %VER%)
exit /b 0
:failed
echo Installer build failed.
exit /b 1
