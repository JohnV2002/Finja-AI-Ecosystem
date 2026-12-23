# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/analytics-contract / scripts/install.ps1
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 1.4.0
# Description: Install Analytics Contract and its agent skills on Windows.
# New in v1.4.0: Stops on a failed step and when the command is not the source version.
# New in v1.0.0: Editable package and Codex/Grok/Claude skill installation.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================

$ErrorActionPreference = "Stop"
$source = Split-Path -Parent $PSScriptRoot
Write-Host "Engine root: $source" -ForegroundColor Cyan

# Same interpreter for pip and the skills, so the command and the hooks use one engine.
if (Get-Command python -ErrorAction SilentlyContinue) { $py = @("python") }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $py = @("py", "-3") }
else { throw "Python 3.10+ not found on PATH (need 'python' or 'py')." }
$pyExe = $py[0]
$pyArgs = @($py | Select-Object -Skip 1)

Push-Location $source
try {
    # Editable install: the command runs this folder directly, so there is no copy that can go stale.
    Write-Host "1/2 pip install -e (CLI: analytics-contract)"
    & $pyExe @pyArgs -m pip install -q --disable-pip-version-check -e .
    if ($LASTEXITCODE -ne 0) { throw "pip install failed with $LASTEXITCODE" }
    Write-Host "2/2 install-skills"
    & $pyExe @pyArgs -m analytics_contract install-skills
    if ($LASTEXITCODE -ne 0) { throw "install-skills failed with $LASTEXITCODE" }
}
finally {
    Pop-Location
}

# Check the command a new terminal will start, from a neutral folder: inside the source
# folder Python would import the source and hide an outdated installation.
$initFile = Join-Path $source 'analytics_contract\__init__.py'
$expected = [regex]::Match((Get-Content -Raw -LiteralPath $initFile), '__version__\s*=\s*"([^"]+)"').Groups[1].Value
$command = Get-Command analytics-contract -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $expected) { throw "No __version__ found in $initFile" }
if (-not $command) { throw 'analytics-contract is not on PATH (is the Python Scripts folder missing there?)' }
$oldPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = $null
Push-Location $env:TEMP
try { $reported = (& $command.Source --version | Out-String).Trim() }
finally { Pop-Location; $env:PYTHONPATH = $oldPythonPath }
if (($reported -split '\s+')[-1] -ne $expected) {
    throw "Installed command is outdated: $($command.Source) reports '$reported', source is $expected"
}
Write-Host "Verified: $reported ($($command.Source))" -ForegroundColor Green
Write-Host 'Done. Open new agent sessions.'
