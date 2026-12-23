#!/usr/bin/env bash
# ======================================================================
#                  GitHub Contract - Installer
# ======================================================================
#
#   Project: J. Apps - AI-Coding Tooling
#   Module:  github-contract / scripts
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 1.5.0
#   Description: Install skills/hooks/PATH (Linux/macOS).
#
#   New in 1.5.0:
#     - Installs the command too (pip) and fails when it is not the source version.
#
#   New in 1.1.0:
#     - Installs the cross-project AI-Coding identity
#
#   New in 1.0.1:
#     - Version-aligned installer; installation behavior is unchanged
#
#   New in 1.0.0:
#     - Initial production installer
#
#   Copyright (c) 2026 J. Apps
#   Licensed under the MIT License.
#
# ======================================================================
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -m github_contract install-skills

# The command itself: editable install, so it always runs this folder.
python3 -m pip install -q --disable-pip-version-check -e .

# Check the command a new shell will start, from a neutral folder.
expected=$(sed -n 's/^__version__ *= *"\([^"]*\)".*/\1/p' github_contract/__init__.py)
reported=$(cd / && PYTHONPATH= github-contract --version) || { echo "github-contract is not on PATH or does not start" >&2; exit 1; }
if [ -z "$expected" ] || [ "${reported##* }" != "$expected" ]; then
  echo "Installed command is outdated: reports '$reported', source is $expected" >&2
  exit 1
fi
echo "Verified: $reported"
echo "Done. github-contract --version"
