# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/communication-contract / scripts/install.ps1
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.6.0
# Description: Install Communication Contract (engine copy, CLI, skills).
# New in v0.5.0: Grok and Antigravity by default; missing apps are skipped.
# New in v0.2.0: Engine copy, CLI, skills for the selected engines.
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
$engine = Join-Path $env:LOCALAPPDATA 'J. Apps\AI-Coding\communication-contract'

Write-Host "1/3 Copy engine to $engine"
robocopy $source $engine /MIR /XD __pycache__ .communication_contract .ruff_cache .pytest_cache /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with $LASTEXITCODE" }

Write-Host '2/3 pip install -e (CLI: communication-contract / python -m communication_contract)'
python -m pip install -q --disable-pip-version-check -e $engine
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }

Write-Host "3/3 install-skills for $($Engines -join ', ')"
Push-Location $engine
try {
    python -m communication_contract install-skills --engines ($Engines -join ',')
    if ($LASTEXITCODE -ne 0) { throw 'install-skills failed' }
} finally { Pop-Location }

python -m communication_contract --version
Write-Host 'DONE - apps that are not installed were skipped; restart Kimi Desktop and Antigravity, open new Claude/Codex/Grok sessions.'
