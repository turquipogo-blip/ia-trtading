@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Octo Desk - Changer le levier simule
cd /d "%~dp0"
set "ROOT=%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"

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
if not exist "%ROOT%config.json" (
    echo [ERREUR] config.json introuvable dans %ROOT%
    goto :fail
)
"%PYEXE%" %PYARGS% -B "%ROOT%octodesk_common.py" --leverage
if errorlevel 1 goto :fail
echo.
pause
exit /b 0

:fail
echo.
echo Le levier n'a pas pu etre modifie.
pause
exit /b 1
