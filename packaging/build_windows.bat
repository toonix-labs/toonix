@echo off
rem Folder build of Toonix (dist\Toonix\Toonix.exe), no installer. Needs setup_windows.bat once.
rem Details: docs\BUILD_WINDOWS.md
setlocal
cd /d "%~dp0.."
set "VPY=.venv313\Scripts\python.exe"
rem Reproducible build: the same code gives the same files, so a differential update (toonix\patcher.py)
rem carries only what really changed. Never change these two values between releases.
set "PYTHONHASHSEED=0"
set "SOURCE_DATE_EPOCH=1764288000"
"%VPY%" -m pip install --disable-pip-version-check -q -r packaging\requirements-build.txt || goto failed
"%VPY%" -m PyInstaller packaging\toonix.spec --noconfirm --clean --distpath dist --workpath build || goto failed
echo Built: dist\Toonix\Toonix.exe
exit /b 0
:failed
echo Build failed.
exit /b 1
