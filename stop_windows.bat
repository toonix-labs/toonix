@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Toonix - stop

rem Stops every running Toonix server: the Python server processes ("-m toonix"),
rem anything Python listening on the Toonix port, and the start_windows.bat windows.

set "PORT=5000"
if defined TOONIX_PORT set "PORT=%TOONIX_PORT%"
if exist ".env" for /f "tokens=1,* delims==" %%A in ('findstr /b /i "TOONIX_PORT=" ".env"') do set "PORT=%%B"

echo Stopping Toonix servers...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$port = [int]'%PORT%'; $killed = @{};" ^
  "function Stop-Tree([int]$id) { Get-CimInstance Win32_Process -Filter \"ParentProcessId=$id\" | ForEach-Object { Stop-Tree $_.ProcessId }; if (-not $killed.ContainsKey($id)) { try { Stop-Process -Id $id -Force -ErrorAction Stop; $killed[$id] = $true } catch {} } }" ^
  "$windows = Get-CimInstance Win32_Process -Filter \"Name='cmd.exe'\" | Where-Object { $_.CommandLine -match 'start_windows\.bat' };" ^
  "foreach ($w in $windows) { Write-Host ('  window  PID ' + $w.ProcessId); Stop-Tree $w.ProcessId }" ^
  "$servers = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -match '-m\s+toonix(\s|$)' };" ^
  "foreach ($p in $servers) { Write-Host ('  server  PID ' + $p.ProcessId); Stop-Tree $p.ProcessId }" ^
  "foreach ($c in (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)) { $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -match '^pythonw?$') { Write-Host ('  port ' + $port + '  PID ' + $proc.Id); Stop-Tree $proc.Id } elseif ($proc) { Write-Host ('  port ' + $port + ' is used by ' + $proc.ProcessName + ' (not Toonix) - left running') } }" ^
  "if ($killed.Count -eq 0) { Write-Host '  No Toonix server was running.' } else { Write-Host ('  Stopped ' + $killed.Count + ' process(es).') }"

echo Done.
if /i not "%~1"=="nopause" timeout /t 3 >nul
endlocal
