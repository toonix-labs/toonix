@echo off
rem Gera o executavel do Toonix com dois cliques.
rem   Com Inno Setup 6: dist\Toonix\Toonix.exe + instalador dist\Toonix-Setup.exe
rem   Sem Inno Setup:   so dist\Toonix\Toonix.exe (pasta pronta para rodar)
rem Primeira vez: rode setup_windows.bat antes (cria o .venv313). Detalhes: docs\BUILD_WINDOWS.md e docs\INSTALLER.md
setlocal
cd /d "%~dp0"
title Toonix - Gerar executavel

if not exist ".venv313\Scripts\python.exe" (
  echo [ERRO] Ambiente .venv313 nao encontrado. Rode setup_windows.bat primeiro.
  goto end
)

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"

if exist "%ISCC%" (
  echo Gerando executavel e instalador...
  call packaging\build_installer.bat
) else (
  echo Inno Setup 6 nao encontrado: gerando so a pasta do executavel.
  echo Para o instalador: winget install -e --id JRSoftware.InnoSetup
  call packaging\build_windows.bat
)
if errorlevel 1 (echo. & echo [ERRO] A geracao falhou. Veja as mensagens acima.) else (echo. & echo Pronto. Arquivos na pasta dist\)

:end
echo.
pause
endlocal
