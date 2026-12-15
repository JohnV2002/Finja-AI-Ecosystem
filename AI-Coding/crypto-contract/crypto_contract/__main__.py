"""
======================================================================
                           Crypto Contract
======================================================================

  Project: J. Apps - AI-Coding Tooling
  Module:  crypto_contract / __main__.py
  Author:  J. Apps (JohnV2002 / Sodakiller1)
  Version: 0.6.0
  Description: Python module entry point for Crypto Contract.

  New in v0.1.0:
    - Exposes the CLI through python -m crypto_contract

----------------------------------------------------------------------

  Copyright (c) 2026 J. Apps
  Licensed under the MIT License.

======================================================================
"""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
