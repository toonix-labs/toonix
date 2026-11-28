@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Toonix setup

rem ===========================================================================
rem  Toonix one-time setup (safe to run again at any time).
rem    1. Finds Python 3.13/3.12/3.11/3.10, or installs Python 3.13 for this user.
rem    2. Creates .venv313, installs requirements.txt and ONNX Runtime
rem       (GPU build when an NVIDIA card is present, CPU build otherwise).
rem    3. Downloads and verifies the AI models into models\.
rem  Usage: setup_windows.bat [nopause]
rem ===========================================================================

set "VENV=.venv313"
set "VPY=%VENV%\Scripts\python.exe"
set "PY_VERSION=3.13.14"
set "PYEXE="

if exist "%VPY%" (
  "%VPY%" -c "import sys; raise SystemExit(sys.version_info[:2] < (3, 10))" >nul 2>&1
  if not errorlevel 1 goto install_dependencies
  echo Existing %VENV% is broken; recreating it.
  rmdir /s /q "%VENV%"
)

echo [1/3] Looking for Python 3.10 - 3.13 ...
call :find_python
if defined PYEXE goto make_venv

echo Python 3.10 - 3.13 was not found. Installing Python 3.13 for this user...
where winget >nul 2>&1
if not errorlevel 1 (
  winget install -e --id Python.Python.3.13 --scope user --silent --accept-package-agreements --accept-source-agreements
  call :find_python
  if defined PYEXE goto make_venv
)

echo Downloading the official Python %PY_VERSION% installer from python.org ...
set "PYINSTALLER=%TEMP%\python-%PY_VERSION%-amd64.exe"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/%PY_VERSION%/python-%PY_VERSION%-amd64.exe' -OutFile '%PYINSTALLER%'"
if not exist "%PYINSTALLER%" goto no_python
"%PYINSTALLER%" /quiet InstallAllUsers=0 PrependPath=0 Include_test=0 Include_launcher=0 Shortcuts=0
del "%PYINSTALLER%" >nul 2>&1
call :find_python
if not defined PYEXE goto no_python

:make_venv
echo Using Python: %PYEXE%
"%PYEXE%" -m venv "%VENV%"
if errorlevel 1 goto failed

:install_dependencies
echo [2/3] Installing Python packages (first time can take a few minutes)...
"%VPY%" -m pip install --disable-pip-version-check --upgrade pip
if errorlevel 1 goto failed
"%VPY%" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
call :install_onnxruntime
if errorlevel 1 goto failed
"%VPY%" -c "import fastapi, uvicorn, cv2, onnxruntime, numpy"
if errorlevel 1 goto failed

echo [3/3] Downloading AI models (about 220 MB the first time)...
"%VPY%" -m toonix.setup_models
if errorlevel 1 goto failed

echo.
echo Setup complete. Double-click start_windows.bat to open Toonix.
goto finish

rem ---------------------------------------------------------------------------
:install_onnxruntime
rem NVIDIA GPU -> onnxruntime-gpu with CUDA/cuDNN from pip; anything else -> CPU build.
rem Set TOONIX_DEVICE=cpu (environment or .env) to skip the GPU build.
set "WANT_GPU=0"
findstr /i /r /c:"^ *TOONIX_DEVICE *= *cpu" .env >nul 2>&1 && set "TOONIX_DEVICE=cpu"
if /i not "%TOONIX_DEVICE%"=="cpu" (
  nvidia-smi -L >nul 2>&1 && set "WANT_GPU=1"
)
if "%WANT_GPU%"=="1" (
  "%VPY%" -m toonix.gpu_check >nul 2>&1 && (echo NVIDIA GPU acceleration already installed. & exit /b 0)
  echo NVIDIA GPU detected. Installing GPU acceleration ^(CUDA, about 1 GB, only once^)...
  "%VPY%" -m pip uninstall -y onnxruntime >nul 2>&1
  "%VPY%" -m pip install --disable-pip-version-check "onnxruntime-gpu[cuda,cudnn]"
  if not errorlevel 1 (
    "%VPY%" -m toonix.gpu_check
    if not errorlevel 1 exit /b 0
  )
  echo GPU acceleration is not usable on this PC ^(old driver?^). Using the CPU instead.
  echo Update the NVIDIA driver and run setup_windows.bat again to retry.
  "%VPY%" -m pip uninstall -y onnxruntime-gpu >nul 2>&1
  for /f "delims==" %%P in ('call "%VPY%" -m pip freeze ^| findstr /b /i "nvidia-"') do "%VPY%" -m pip uninstall -y %%P >nul 2>&1
)
"%VPY%" -c "import onnxruntime" >nul 2>&1 && "%VPY%" -m pip show onnxruntime >nul 2>&1 && exit /b 0
"%VPY%" -m pip install --disable-pip-version-check --force-reinstall --no-deps onnxruntime >nul 2>&1
"%VPY%" -m pip install --disable-pip-version-check onnxruntime
exit /b %errorlevel%

:find_python
set "PYEXE="
for %%V in (3.13 3.12 3.11 3.10) do (
  if not defined PYEXE (
    py -%%V -c "import sys" >nul 2>&1 && for /f "delims=" %%P in ('py -%%V -c "import sys; print(sys.executable)"') do set "PYEXE=%%P"
  )
)
if defined PYEXE exit /b 0
for %%D in (313 312 311 310) do (
  if not defined PYEXE if exist "%LOCALAPPDATA%\Programs\Python\Python%%D\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python%%D\python.exe"
  if not defined PYEXE if exist "%ProgramFiles%\Python%%D\python.exe" set "PYEXE=%ProgramFiles%\Python%%D\python.exe"
)
if defined PYEXE exit /b 0
for %%C in (python python3) do (
  if not defined PYEXE (
    %%C -c "import sys; raise SystemExit(not ((3, 10) <= sys.version_info[:2] <= (3, 13)))" >nul 2>&1 && for /f "delims=" %%P in ('%%C -c "import sys; print(sys.executable)"') do set "PYEXE=%%P"
  )
)
exit /b 0

:no_python
echo.
echo Could not install Python automatically.
echo Install Python 3.13 from https://www.python.org/downloads/ and run this file again.
goto failed_end

:failed
echo.
echo Setup did not finish. Check the message above (internet connection?) and run setup_windows.bat again.
:failed_end
if /i not "%~1"=="nopause" pause
exit /b 1

:finish
if /i not "%~1"=="nopause" pause
exit /b 0
