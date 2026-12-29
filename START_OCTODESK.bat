@echo off
setlocal EnableExtensions EnableDelayedExpansion
title Octo Desk - PumpDesk (research / paper simule)
cd /d "%~dp0"
set "ROOT=%~dp0"
set "RUNTIME=%ROOT%runtime"
set "PORT=8787"
set "PAPER_ENABLED=1"

echo ==============================================================
echo  Octo Desk - PumpDesk : demarrage local ^(research / paper simule, jamais LIVE^)
echo  Dossier : %ROOT%
echo ==============================================================

if not exist "%RUNTIME%" mkdir "%RUNTIME%"

REM ------------------------------------------------ Python
set "PYEXE="
set "PYARGS="
where py >nul 2>&1
if not errorlevel 1 (
    py -3.12 -c "import sys" >nul 2>&1
    if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARGS=-3.12"
    ) else (
        py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
        if not errorlevel 1 (
            set "PYEXE=py"
            set "PYARGS=-3"
        )
    )
)
if not defined PYEXE (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
        if not errorlevel 1 set "PYEXE=python"
    )
)
if not defined PYEXE (
    echo [ERREUR] Python 3.11 ou plus recent est introuvable.
    echo          Installez Python 3.12 : winget install Python.Python.3.12
    echo          Puis lancez INSTALL_WINDOWS.ps1.
    goto :fail
)
echo [OK] Python : %PYEXE% %PYARGS%

if not exist "%ROOT%config.json" (
    if exist "%ROOT%config.example.json" (
        copy /y "%ROOT%config.example.json" "%ROOT%config.json" >nul
        echo [OK] config.json cree depuis config.example.json
    ) else (
        echo [ERREUR] config.json et config.example.json introuvables.
        goto :fail
    )
)

REM ------------------------------------------------ Initialisation minimale du dossier de securite
REM Si le dossier a ete copie sans ses fichiers de suivi, recreer uniquement desk.md.
REM Ne jamais ecraser un fichier existant et ne jamais choisir un mode non autorise.
if not exist "%ROOT%trading-desk\desk.md" (
    if not exist "%ROOT%trading-desk" mkdir "%ROOT%trading-desk"
    set "DESK_ENGAGEMENT="
    for /f "usebackq delims=" %%E in (`powershell -NoProfile -Command "$c = Get-Content -LiteralPath (Join-Path (Get-Location).Path 'config.json') -Raw | ConvertFrom-Json; $e = ([string]$c.engagement).Trim().ToLower(); if ($e -in @('research','paper')) { $e }"`) do set "DESK_ENGAGEMENT=%%E"
    if not defined DESK_ENGAGEMENT (
        echo [ERREUR] Mode de configuration absent ou non autorise. Initialisation refusee.
        goto :fail
    )
    > "%ROOT%trading-desk\desk.md" echo # PumpDesk Desk Record
    >> "%ROOT%trading-desk\desk.md" echo Engagement: !DESK_ENGAGEMENT!
    >> "%ROOT%trading-desk\desk.md" echo Throwaway wallet: not yet connected
    >> "%ROOT%trading-desk\desk.md" echo Daily loss limit: 5 percent
    echo [OK] trading-desk\desk.md manquant recree en mode !DESK_ENGAGEMENT! ^(aucun wallet^).
)

REM Port configure et etat du moteur paper (lecture de config.json)
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "try { (Get-Content -LiteralPath (Join-Path (Get-Location).Path 'config.json') -Raw | ConvertFrom-Json).port } catch { 8787 }"`) do set "PORT=%%P"
if not defined PORT set "PORT=8787"
for /f "usebackq delims=" %%E in (`powershell -NoProfile -Command "try { $c = Get-Content -LiteralPath (Join-Path (Get-Location).Path 'config.json') -Raw | ConvertFrom-Json; if ($null -eq $c.paper_engine -or $c.paper_engine.enabled -ne $false) { 1 } else { 0 } } catch { 1 }"`) do set "PAPER_ENABLED=%%E"
echo [OK] Port local : %PORT% ^(127.0.0.1 uniquement^)

REM ------------------------------------------------ Verification de securite
echo.
echo [..] Verification automatique de securite ^(research ou paper simule^)...
"%PYEXE%" %PYARGS% "%ROOT%octodesk_bridge.py" --check-safety
if errorlevel 1 (
    echo.
    echo [ERREUR] Verification de securite echouee. Demarrage refuse.
    echo          Octo Desk fonctionne uniquement en mode research ou paper simule, sans wallet ni cle privee. LIVE interdit.
    goto :fail
)
"%PYEXE%" %PYARGS% "%ROOT%octodesk_server.py" --check-safety >nul
if errorlevel 1 (
    echo.
    echo [ERREUR] Verification de securite du serveur echouee ^(configuration hote/mode^). Demarrage refuse.
    "%PYEXE%" %PYARGS% "%ROOT%octodesk_server.py" --check-safety
    goto :fail
)
"%PYEXE%" %PYARGS% "%ROOT%octodesk_paper_trader.py" --check-safety >nul
if errorlevel 1 (
    echo.
    echo [ERREUR] Verification de securite du moteur paper echouee. Demarrage refuse.
    "%PYEXE%" %PYARGS% "%ROOT%octodesk_paper_trader.py" --check-safety
    goto :fail
)
echo [OK] Verification de securite OK ^(research ou paper simule, LIVE bloque^).

REM ------------------------------------------------ Deja en cours ?
set "ALREADY=0"
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 -Uri 'http://127.0.0.1:%PORT%/api/health'; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 set "ALREADY=1"
if "%ALREADY%"=="1" (
    echo [OK] Le serveur Octo Desk repond deja sur http://127.0.0.1:%PORT%.
    REM IMPORTANT: le serveur peut rester actif alors que le moteur PAPER s'est arrete.
    REM Verifier le processus reel (pas seulement un PID potentiellement obsolete),
    REM puis relancer le moteur V4 s'il manque, sans lancer de doublon.
    if "%PAPER_ENABLED%"=="1" (
        echo [..] Verification du moteur Paper Trading...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = Get-CimInstance Win32_Process -Filter \"name = 'python.exe' OR name = 'py.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -match 'octodesk_paper_trader\.py' }; if (-not $p) { $a = @(); if ('%PYARGS%' -ne '') { $a += '%PYARGS%' }; $a += ([char]34 + (Join-Path (Get-Location).Path 'octodesk_paper_trader.py') + [char]34); try { Start-Process -FilePath '%PYEXE%' -ArgumentList $a -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -RedirectStandardOutput (Join-Path (Get-Location).Path 'runtime\paper.stdout.log') -RedirectStandardError (Join-Path (Get-Location).Path 'runtime\paper.stderr.log') -ErrorAction Stop | Out-Null; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 } } else { Write-Host 'Moteur PAPER deja actif.'; exit 0 }"
        if errorlevel 1 (
            echo [ERREUR] Impossible de relancer le moteur Paper Trading.
            goto :fail
        )
    )
    goto :open
)
netstat -ano | findstr /r /c:"127.0.0.1:%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo [ERREUR] Le port %PORT% est deja utilise par un autre programme.
    echo          Fermez ce programme, ou changez "port" dans config.json.
    netstat -ano | findstr /c:":%PORT% "
    goto :fail
)

REM ------------------------------------------------ Demarrage
echo.
if "%PAPER_ENABLED%"=="1" (
    echo [..] Demarrage du moteur Paper Trading simule ^(octodesk_paper_trader.py^)...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$a = @(); if ('%PYARGS%' -ne '') { $a += '%PYARGS%' }; $a += ([char]34 + (Join-Path (Get-Location).Path 'octodesk_paper_trader.py') + [char]34); try { Start-Process -FilePath '%PYEXE%' -ArgumentList $a -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -RedirectStandardOutput (Join-Path (Get-Location).Path 'runtime\paper.stdout.log') -RedirectStandardError (Join-Path (Get-Location).Path 'runtime\paper.stderr.log') -ErrorAction Stop | Out-Null; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
    if errorlevel 1 (
        echo [ERREUR] Impossible de demarrer le moteur Paper Trading.
        goto :fail
    )
) else (
    echo [..] Moteur Paper Trading desactive dans config.json.
)

echo [..] Demarrage du connecteur PumpDesk ^(octodesk_bridge.py^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$a = @(); if ('%PYARGS%' -ne '') { $a += '%PYARGS%' }; $a += ([char]34 + (Join-Path (Get-Location).Path 'octodesk_bridge.py') + [char]34); try { Start-Process -FilePath '%PYEXE%' -ArgumentList $a -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -RedirectStandardOutput (Join-Path (Get-Location).Path 'runtime\bridge.stdout.log') -RedirectStandardError (Join-Path (Get-Location).Path 'runtime\bridge.stderr.log') -ErrorAction Stop | Out-Null; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 (
    echo [ERREUR] Impossible de demarrer le connecteur PumpDesk.
    goto :fail
)

echo [..] Demarrage de l'API locale ^(octodesk_server.py^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$a = @(); if ('%PYARGS%' -ne '') { $a += '%PYARGS%' }; $a += ([char]34 + (Join-Path (Get-Location).Path 'octodesk_server.py') + [char]34); try { Start-Process -FilePath '%PYEXE%' -ArgumentList $a -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -RedirectStandardOutput (Join-Path (Get-Location).Path 'runtime\server.stdout.log') -RedirectStandardError (Join-Path (Get-Location).Path 'runtime\server.stderr.log') -ErrorAction Stop | Out-Null; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 (
    echo [ERREUR] Impossible de demarrer l'API locale.
    goto :fail
)

REM ------------------------------------------------ Attente sante (15 s)
echo [..] Attente de http://127.0.0.1:%PORT%/api/health ^(15 s max^)...
set "HEALTHY=0"
for /l %%I in (1,1,15) do (
    if "!HEALTHY!"=="0" (
        powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri 'http://127.0.0.1:%PORT%/api/health'; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
        if not errorlevel 1 (
            set "HEALTHY=1"
        ) else (
            timeout /t 1 /nobreak >nul
        )
    )
)
if not "%HEALTHY%"=="1" (
    echo.
    echo [ERREUR] Le serveur local n'a pas repondu sur http://127.0.0.1:%PORT%/api/health en 15 secondes.
    goto :fail
)
echo [OK] API locale operationnelle.

:open
echo.
echo [OK] Ouverture de http://127.0.0.1:%PORT%/octo-desk.html
start "" "http://127.0.0.1:%PORT%/octo-desk.html"
echo.
echo  Pour arreter : STOP_OCTODESK.bat
timeout /t 5 >nul
exit /b 0

:fail
echo.
echo --------------------- runtime\paper.log ----------------------
if exist "%RUNTIME%\paper.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\paper.log') -Tail 15") else (echo ^(absent^))
echo --------------------- runtime\paper.stderr.log ---------------
if exist "%RUNTIME%\paper.stderr.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\paper.stderr.log') -Tail 15") else (echo ^(absent^))
echo --------------------- runtime\bridge.log ---------------------
if exist "%RUNTIME%\bridge.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\bridge.log') -Tail 15") else (echo ^(absent^))
echo --------------------- runtime\bridge.stderr.log --------------
if exist "%RUNTIME%\bridge.stderr.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\bridge.stderr.log') -Tail 15") else (echo ^(absent^))
echo --------------------- runtime\server.log ---------------------
if exist "%RUNTIME%\server.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\server.log') -Tail 15") else (echo ^(absent^))
echo --------------------- runtime\server.stderr.log --------------
if exist "%RUNTIME%\server.stderr.log" (powershell -NoProfile -Command "Get-Content -LiteralPath (Join-Path (Get-Location).Path 'runtime\server.stderr.log') -Tail 15") else (echo ^(absent^))
echo ---------------------------------------------------------------
echo.
echo Demarrage interrompu. Consultez CONFIG_WINDOWS.md ^(section Depannage^).
pause
exit /b 1
