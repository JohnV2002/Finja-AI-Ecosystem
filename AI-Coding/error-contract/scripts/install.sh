#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/error-contract / scripts/install.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 1.7.0
# Description: Installs Error Contract skills, hooks and the PATH wrapper.
# New in v1.7.0: Installs the command too (pip) and fails when it is not the source version.
# New in v1.0.0: Initial Linux and macOS installer for Codex and Grok.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================

# Install Error Contract (Linux/macOS): skills, AGENTS, hooks, PATH shim.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
echo "Engine root: $ROOT"
python3 -m error_contract install-skills

# The command itself: editable install, so it always runs this folder.
python3 -m pip install -q --disable-pip-version-check -e .

# Check the command a new shell will start, from a neutral folder.
expected=$(sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' error_contract/__init__.py)
reported=$(cd / && PYTHONPATH= error-contract --version) || { echo "error-contract is not on PATH or does not start" >&2; exit 1; }
if [ -z "$expected" ] || [ "${reported##* }" != "$expected" ]; then
  echo "Installed command is outdated: reports '$reported', source is $expected" >&2
  exit 1
fi
echo "Verified: $reported"
echo ""
echo "Done. Open a new shell and run: error-contract --version"
echo "Codex: run 'codex' then '/hooks' and trust Error Contract hooks."
