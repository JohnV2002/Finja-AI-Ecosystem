# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / scripts/install.ps1
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.8.0
# Description: Install Crypto Contract (engine copy, CLI, skills, rules) for the selected agents.
# New in v0.7.0: Antigravity and Grok by default; Kimi gets the other contracts from their own installers.
# New in v0.1.0: Engines selectable; Kimi Desktop gets Crypto, Error and GitHub Contract skills.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage (from a normal PowerShell, not from inside an agent sandbox):
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Engines claude,codex
param(
    [string[]]$Engines = @('claude', 'codex', 'grok', 'kimi', 'antigravity')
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

python -m crypto_contract --version
Write-Host 'DONE - apps that are not installed were skipped; restart Kimi Desktop and Antigravity, open new Claude/Codex/Grok sessions.'
