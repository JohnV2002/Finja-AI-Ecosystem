# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / scripts/install.ps1
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.4.0
# Description: Install Crypto Contract (engine copy, CLI, skills) and give Kimi the sibling contract skills.
# New in v0.1.0: Engines selectable; Kimi Desktop gets Crypto, Error and GitHub Contract skills.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Usage (from a normal PowerShell, not from inside an agent sandbox):
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Engines claude,codex,kimi,grok
param(
    [string[]]$Engines = @('claude', 'codex', 'kimi')
)
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$engine = Join-Path $env:LOCALAPPDATA 'J. Apps\AI-Coding\crypto-contract'
$kimiSkills = Join-Path $env:APPDATA 'kimi-desktop\daimon-share\daimon\skills'

Write-Host "1/4 Copy engine to $engine"
robocopy $source $engine /MIR /XD __pycache__ .crypto_contract .ruff_cache .pytest_cache /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed with $LASTEXITCODE" }

Write-Host '2/4 pip install -e (CLI: crypto-contract / python -m crypto_contract)'
python -m pip install -q --disable-pip-version-check -e $engine
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }

Write-Host "3/4 install-skills for $($Engines -join ', ')"
Push-Location $engine
try {
    python -m crypto_contract install-skills --engines ($Engines -join ',')
    if ($LASTEXITCODE -ne 0) { throw 'install-skills failed' }
} finally { Pop-Location }

if ($Engines -contains 'kimi') {
    Write-Host '4/4 Error + GitHub Contract skills for Kimi'
    foreach ($name in 'error-contract', 'github-contract') {
        $from = Join-Path $env:USERPROFILE ".claude\skills\$name"
        $to = Join-Path $kimiSkills $name
        if (-not (Test-Path $from)) { Write-Warning "missing $from (install that contract for Claude first)"; continue }
        if (Test-Path $to) { Remove-Item -Recurse -Force $to }
        Copy-Item -Recurse $from $to
        Write-Host "   installed $name"
    }
    Write-Host 'Kimi contract skills:'
    Get-ChildItem $kimiSkills -Directory | Where-Object Name -match 'contract' | ForEach-Object { '   ' + $_.Name }
} else {
    Write-Host '4/4 Kimi not selected - skipped'
}
python -m crypto_contract --version
Write-Host 'DONE - restart Kimi Desktop and open new Claude/Codex sessions.'
