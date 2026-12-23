# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / scripts/install.ps1
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Install Crypto Contract (engine copy, CLI, skills, rules) for the selected agents.
# New in v0.9.0: Fails when the command is not the source version; names engines left out by -Engines.
# New in v0.7.0: Antigravity and Grok by default; Kimi gets the other contracts from their own installers.
# New in v0.1.0: Engines selectable; Kimi Desktop gets Crypto, Error and GitHub Contract skills.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage (from a normal PowerShell, not from inside an agent sandbox):
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Engines claude,codex
param(
    [string[]]$Engines = @('claude', 'codex', 'grok', 'kimi', 'antigravity', 'zcode')
)
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$engine = Join-Path $env:LOCALAPPDATA 'J. Apps\AI-Coding\crypto-contract'

Write-Host "1/3 Copy engine to $engine"
robocopy $source $engine /MIR /XD __pycache__ .crypto_contract .ruff_cache .pytest_cache /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with $LASTEXITCODE" }

Write-Host '2/3 pip install -e (CLI: crypto-contract / python -m crypto_contract)'
python -m pip install -q --disable-pip-version-check -e $engine
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }

Write-Host "3/3 install-skills for $($Engines -join ', ')"
Push-Location $engine
try {
    python -m crypto_contract install-skills --engines ($Engines -join ',')
    if ($LASTEXITCODE -ne 0) { throw 'install-skills failed' }
} finally { Pop-Location }

# Check the command a new terminal will start, from a neutral folder: inside the source
# folder Python would import the source and hide an outdated installation.
$initFile = Join-Path $source 'crypto_contract\__init__.py'
$expected = [regex]::Match((Get-Content -Raw -LiteralPath $initFile), '__version__\s*=\s*"([^"]+)"').Groups[1].Value
$command = Get-Command crypto-contract -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $expected) { throw "No __version__ found in $initFile" }
if (-not $command) { throw 'crypto-contract is not on PATH (is the Python Scripts folder missing there?)' }
$oldPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = $null
Push-Location $env:TEMP
try { $reported = (& $command.Source --version | Out-String).Trim() }
finally { Pop-Location; $env:PYTHONPATH = $oldPythonPath }
if (($reported -split '\s+')[-1] -ne $expected) {
    throw "Installed command is outdated: $($command.Source) reports '$reported', source is $expected"
}
Write-Host "Verified: $reported ($($command.Source))" -ForegroundColor Green

$chosen = ($Engines -join ',') -split '\s*,\s*'
$left = @('claude', 'codex', 'grok', 'kimi', 'antigravity', 'zcode') | Where-Object { $_ -notin $chosen }
if ($left) { Write-Warning "Skills, rules and hooks NOT updated for: $($left -join ', '). Run without -Engines to update all." }
Write-Host 'DONE - apps that are not installed were skipped; restart Kimi Desktop, Antigravity and ZCode, open new Claude/Codex/Grok sessions.'
