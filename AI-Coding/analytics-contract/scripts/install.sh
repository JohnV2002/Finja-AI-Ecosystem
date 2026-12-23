#!/usr/bin/env sh
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/analytics-contract / scripts/install.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 1.4.0
# Description: Install Analytics Contract and its agent skills on Unix systems.
# New in v1.4.0: Uses python3 and fails when the command is not the source version.
# New in v1.0.0: Editable package and Codex/Grok/Claude skill installation.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================

set -eu
module_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$module_root"
python3 -m analytics_contract install-skills

# The command itself: editable install, so it always runs this folder.
python3 -m pip install -q --disable-pip-version-check -e .

# Check the command a new shell will start, from a neutral folder.
expected=$(sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' analytics_contract/__init__.py)
reported=$(cd / && PYTHONPATH= analytics-contract --version) || { echo "analytics-contract is not on PATH or does not start" >&2; exit 1; }
if [ -z "$expected" ] || [ "${reported##* }" != "$expected" ]; then
  echo "Installed command is outdated: reports '$reported', source is $expected" >&2
  exit 1
fi
echo "Verified: $reported"
