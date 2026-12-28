# INSTALL_WINDOWS.ps1 - Installation locale de PumpDesk -> Octo Desk (Windows 11)
# Modes autorises : research ou paper (SIMULE). Le mode LIVE est toujours refuse.
# Ne demande aucune cle privee, ne connecte aucun wallet.
# Lancement :
#   powershell -ExecutionPolicy Bypass -File .\INSTALL_WINDOWS.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $Root

function Write-Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    [!]  $msg" -ForegroundColor Yellow }
function Fail($msg, $code = 1) {
    Write-Host ""
    Write-Host "[ERREUR] $msg" -ForegroundColor Red
    exit $code
}

Write-Host "==============================================================" -ForegroundColor Cyan
Write-Host " PumpDesk -> Octo Desk : installation locale Windows 11" -ForegroundColor Cyan
Write-Host " Modes research / paper (simule) - aucun wallet - aucune cle privee - LIVE bloque" -ForegroundColor Cyan
Write-Host " Dossier : $Root"
Write-Host "==============================================================" -ForegroundColor Cyan

# ---------------------------------------------------------------- 1. Python
Write-Step "Verification de Python (3.12 requis par PumpDesk ; 3.11+ pour Octo Desk)"
$PythonExe = $null
$PythonArgs = @()
$PyVersion = $null

$candidates = @(
    @{ Exe = "py";      Args = @("-3.12") },
    @{ Exe = "py";      Args = @("-3") },
    @{ Exe = "python";  Args = @() },
    @{ Exe = "python3"; Args = @() }
)
foreach ($c in $candidates) {
    if (-not (Get-Command $c.Exe -ErrorAction SilentlyContinue)) { continue }
    try {
        $v = & $c.Exe @($c.Args) -c "import sys; print('%d.%d.%d' % sys.version_info[:3])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v) {
            $PythonExe = $c.Exe
            $PythonArgs = $c.Args
            $PyVersion = ($v | Select-Object -First 1).ToString().Trim()
            break
        }
    } catch { }
}

if (-not $PythonExe) {
    Write-Host "    Python est introuvable." -ForegroundColor Red
    Write-Host "    Installez Python 3.12 puis relancez ce script :" -ForegroundColor Yellow
    Write-Host "        winget install Python.Python.3.12" -ForegroundColor Yellow
    Write-Host "    (ou https://www.python.org/downloads/windows/ - cochez 'Add python.exe to PATH')" -ForegroundColor Yellow
    Fail "Python manquant." 1
}

$parts = $PyVersion.Split(".")
$major = [int]$parts[0]; $minor = [int]$parts[1]
$pyLabel = ("$PythonExe " + ($PythonArgs -join " ")).Trim()
Write-Host "    Python detecte : $PyVersion ($pyLabel)"
if ($major -ne 3 -or $minor -lt 11 -or $minor -ge 14) {
    Write-Host "    Version incompatible (attendu Python >= 3.11 et < 3.14)." -ForegroundColor Red
    Write-Host "        winget install Python.Python.3.12" -ForegroundColor Yellow
    Fail "Version de Python incompatible : $PyVersion" 1
}
if ($minor -eq 12) {
    Write-Ok "Python $PyVersion compatible (3.12)."
} else {
    Write-Warn2 "Python $PyVersion : Octo Desk fonctionne, mais PumpDesk exige Python 3.12 (requires-python >=3.12,<3.13)."
    Write-Warn2 "uv telechargera automatiquement Python 3.12 pour PumpDesk si necessaire (recommande : winget install Python.Python.3.12)."
}

# ---------------------------------------------------------------- 2. uv
Write-Step "Verification de uv"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "    uv est introuvable." -ForegroundColor Red
    Write-Host "    Installez uv avec l'une de ces commandes, fermez puis rouvrez PowerShell, et relancez ce script :" -ForegroundColor Yellow
    Write-Host "        winget install astral-sh.uv" -ForegroundColor Yellow
    Write-Host "        powershell -ExecutionPolicy ByPass -c `"irm https://astral.sh/uv/install.ps1 | iex`"" -ForegroundColor Yellow
    Fail "uv manquant." 1
}
$uvVersion = (& uv --version) 2>$null
Write-Ok "uv detecte : $uvVersion"

# ---------------------------------------------------------------- 3. Dependances PumpDesk
Write-Step "Installation des dependances PumpDesk (uv sync dans .\PumpDesk)"
$PumpDesk = Join-Path $Root "PumpDesk"
if (-not (Test-Path -LiteralPath (Join-Path $PumpDesk "pyproject.toml"))) {
    Fail "Dossier PumpDesk introuvable ou incomplet : $PumpDesk" 1
}
Push-Location -LiteralPath $PumpDesk
try {
    & uv sync
    $syncCode = $LASTEXITCODE
} finally {
    Pop-Location
}
if ($syncCode -ne 0) {
    Fail "uv sync a echoue (code $syncCode). Verifiez votre connexion Internet (telechargement des paquets) puis relancez." $syncCode
}
Write-Ok "Environnement virtuel Windows cree : .\PumpDesk\.venv"

# ---------------------------------------------------------------- 4. Environnement local
Write-Step "Configuration de l'environnement local"
foreach ($sub in @("proposals", "briefs", "leads", "research", "journal", "incidents", "positions", "watch")) {
    $p = Join-Path $Root "trading-desk\$sub"
    if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}
$runtime = Join-Path $Root "runtime"
if (-not (Test-Path -LiteralPath $runtime)) { New-Item -ItemType Directory -Path $runtime | Out-Null }

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$deskMd = Join-Path $Root "trading-desk\desk.md"
if (-not (Test-Path -LiteralPath $deskMd)) {
    $lines = @(
        "# PumpDesk Desk Record",
        "Engagement: paper             # research | paper (paper = SIMULE, jamais live)",
        "Throwaway wallet: not yet connected",
        "Daily loss limit: 5 %"
    )
    [System.IO.File]::WriteAllLines($deskMd, $lines, $utf8NoBom)
    Write-Ok "trading-desk\desk.md cree (starter)."
} else { Write-Ok "trading-desk\desk.md conserve (non ecrase)." }

$rlMd = Join-Path $Root "trading-desk\risk-limits.md"
if (-not (Test-Path -LiteralPath $rlMd)) {
    $lines = @(
        "# PumpDesk Risk Limits (Starter - Pending RISK Interview)",
        "Status: PENDING_INTERVIEW",
        "Engagement: research"
    )
    [System.IO.File]::WriteAllLines($rlMd, $lines, $utf8NoBom)
    Write-Ok "trading-desk\risk-limits.md cree (starter)."
} else { Write-Ok "trading-desk\risk-limits.md conserve (non ecrase)." }

$cfg = Join-Path $Root "config.json"
if (-not (Test-Path -LiteralPath $cfg)) {
    Copy-Item -LiteralPath (Join-Path $Root "config.example.json") -Destination $cfg
    Write-Ok "config.json cree depuis config.example.json."
} else { Write-Ok "config.json conserve (non ecrase)." }
Write-Ok "Dossiers trading-desk\ et runtime\ presents."

# ---------------------------------------------------------------- 5. Verification de securite (research | paper)
Write-Step "Verification automatique de securite (research ou paper simule, jamais live)"
& $PythonExe @($PythonArgs) (Join-Path $Root "octodesk_bridge.py") --check-safety
$checkCode = $LASTEXITCODE
if ($checkCode -ne 0) {
    Fail "La verification de securite a echoue (code $checkCode). Octo Desk ne demarrera pas tant que le probleme n'est pas corrige (voir messages ci-dessus)." $checkCode
}
Write-Ok "Verification de securite OK (research ou paper simule)."

Write-Step "Premier instantane du connecteur (lecture seule)"
& $PythonExe @($PythonArgs) (Join-Path $Root "octodesk_bridge.py") --once
if ($LASTEXITCODE -ne 0) { Write-Warn2 "Le premier instantane a echoue (code $LASTEXITCODE)." }

# ---------------------------------------------------------------- Bilan
Write-Host ""
Write-Host "==============================================================" -ForegroundColor Green
Write-Host " INSTALLATION TERMINEE" -ForegroundColor Green
Write-Host " - Aucune cle privee ni seed phrase n'a ete demandee." -ForegroundColor Green
Write-Host " - Aucun wallet n'a ete connecte." -ForegroundColor Green
Write-Host " - Modes research / paper (simule) uniquement ; mode LIVE bloque." -ForegroundColor Green
Write-Host " - Aucune signature, aucune transaction reelle, serveur 127.0.0.1 uniquement." -ForegroundColor Green
Write-Host " - Serveur local : 127.0.0.1 uniquement, lecture seule." -ForegroundColor Green
Write-Host ""
Write-Host " Demarrage : double-cliquez sur START_OCTODESK.bat"
Write-Host " Arret     : double-cliquez sur STOP_OCTODESK.bat"
Write-Host " Aide      : CONFIG_WINDOWS.md"
Write-Host "==============================================================" -ForegroundColor Green
exit 0
