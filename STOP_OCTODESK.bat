@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Octo Desk - arret
cd /d "%~dp0"
set "ROOT=%~dp0"
set "RUNTIME=%ROOT%runtime"

echo ==============================================================
echo  Octo Desk - PumpDesk : arret des services locaux
echo ==============================================================

set "STOPPED=0"
call :killpid "%RUNTIME%\paper.pid" "moteur paper trading"
call :killpid "%RUNTIME%\server.pid" "serveur API"
call :killpid "%RUNTIME%\bridge.pid" "connecteur PumpDesk"

REM Repli : processus python dont la ligne de commande contient octodesk_*.py
powershell -NoProfile -ExecutionPolicy Bypass -Command "$procs = Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^py(thon)?[0-9.]*\.exe$' -and $_.CommandLine -and ($_.CommandLine -like '*octodesk_server.py*' -or $_.CommandLine -like '*octodesk_bridge.py*' -or $_.CommandLine -like '*octodesk_paper_trader.py*') -and $_.CommandLine -notlike '*--check-research*' -and $_.CommandLine -notlike '*--check-safety*' }; foreach ($p in $procs) { Write-Host ('    Arret du processus restant PID ' + $p.ProcessId); & taskkill /PID $p.ProcessId /F /T | Out-Null }"

if exist "%RUNTIME%\paper.pid" del /f /q "%RUNTIME%\paper.pid"
if exist "%RUNTIME%\server.pid" del /f /q "%RUNTIME%\server.pid"
if exist "%RUNTIME%\bridge.pid" del /f /q "%RUNTIME%\bridge.pid"

timeout /t 1 /nobreak >nul
set "LEFT=0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$procs = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^py(thon)?[0-9.]*\.exe$' -and $_.CommandLine -and ($_.CommandLine -like '*octodesk_server.py*' -or $_.CommandLine -like '*octodesk_bridge.py*' -or $_.CommandLine -like '*octodesk_paper_trader.py*') -and $_.CommandLine -notlike '*--check-research*' -and $_.CommandLine -notlike '*--check-safety*' }); if ($procs.Count -gt 0) { exit 1 } else { exit 0 }"
if errorlevel 1 set "LEFT=1"

echo.
if "%LEFT%"=="1" (
    echo [ERREUR] Un processus Octo Desk semble encore actif. Consultez le Gestionnaire des taches.
    pause
    exit /b 1
)
echo [OK] Services Octo Desk arretes. Aucun processus octodesk actif.
echo      Les journaux restent dans runtime\ pour diagnostic.
timeout /t 4 >nul
exit /b 0

:killpid
set "PIDFILE=%~1"
set "LABEL=%~2"
if not exist "%PIDFILE%" (
    echo [..] Aucun fichier PID pour le %LABEL%.
    exit /b 0
)
set "PID="
for /f "usebackq delims=" %%P in ("%PIDFILE%") do set "PID=%%P"
if not defined PID (
    echo [..] Fichier PID vide pour le %LABEL%.
    exit /b 0
)
echo %PID%| findstr /r /c:"^[0-9][0-9]*$" >nul
if errorlevel 1 (
    echo [!] PID invalide dans %PIDFILE% : %PID%
    exit /b 0
)
REM Verifie que le PID correspond bien a un processus Octo Desk avant de le tuer
set "MATCH=0"
for /f "usebackq delims=" %%M in (`powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process -Filter 'ProcessId = %PID%'; if ($p -and $p.CommandLine -and ($p.CommandLine -like '*octodesk_server.py*' -or $p.CommandLine -like '*octodesk_bridge.py*' -or $p.CommandLine -like '*octodesk_paper_trader.py*')) { 'yes' } else { 'no' }"`) do set "MATCH=%%M"
if /i "%MATCH%"=="yes" (
    taskkill /PID %PID% /F /T >nul 2>&1
    if errorlevel 1 (
        echo [!] Impossible d'arreter le %LABEL% ^(PID %PID%^).
    ) else (
        echo [OK] %LABEL% arrete ^(PID %PID%^).
    )
) else (
    echo [..] Le %LABEL% ^(PID %PID%^) n'est plus actif.
)
exit /b 0
