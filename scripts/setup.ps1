<#
.SYNOPSIS
    Prepara el entorno virtual reproducible (.venv) para SLA Auto-Claimer en Windows.
#>
$ErrorActionPreference = "Stop"

function Resolve-RealPython {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $pyOutput = & py -0p 2>$null
        foreach ($line in $pyOutput) {
            if ($line -match "([A-Za-z]:\\.+python\.exe)\s*$") {
                $candidate = $matches[1].Trim()
                if ((Test-Path $candidate) -and ($candidate -notmatch "WindowsApps")) {
                    return $candidate
                }
            }
        }
    }

    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and ($cmd.Source -notmatch "WindowsApps")) {
        return $cmd.Source
    }

    throw "No se encontró un intérprete real de Python instalado (>= 3.11). Instala Python desde python.org y reintenta."
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot
try {
    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $VenvPython)) {
        $RealPython = Resolve-RealPython
        Write-Host "Creando entorno virtual .venv usando: $RealPython"
        & $RealPython -m venv .venv
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        Write-Host "Entorno virtual .venv ya existe."
    }

    Write-Host "Instalando dependencias desde requirements.txt..."
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host ""
    Write-Host "Entorno listo. Comandos oficiales:"
    Write-Host "  Ejecutar tests : .venv\Scripts\python.exe -m unittest discover -s tests -v"
    Write-Host "  Iniciar app    : .venv\Scripts\python.exe main.py"
} finally {
    Pop-Location
}
