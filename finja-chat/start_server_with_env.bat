@REM ======================================================================
@REM                  Finja's Song Request Server Launcher
@REM ======================================================================
@REM
@REM   Project: Finja - Twitch Interactivity Suite
@REM   Author: J. Apps (JohnV2002 / Sodakiller1)
@REM   Version: 2.7.0
@REM   Description: Batch script to start Spotify song request server.
@REM
@REM   ✨ New in 2.7.0:
@REM     • Settings come from OpenBao (FINJA_CHAT_BAO_DIR); private\.env is no longer read
@REM
@REM   ✨ New in 2.4.1:
@REM     • Module version aligned; launcher behavior is unchanged
@REM
@REM   📜 Changelog 2.4.0:
@REM     • Module version aligned; launcher behavior is unchanged
@REM
@REM   📜 Changelog 2.3.0:
@REM     • Merged Production + GitHub tracks (2026-07-19)
@REM     • .env now lives in private/ (never synced to GitHub)
@REM     • FINJA_BRIDGE flag restored from Production
@REM
@REM   📜 Changelog 2.2.1 (GitHub track):
@REM     • Improved error handling and user feedback
@REM     • Python version detection with fallbacks
@REM     • Dependency check before starting server
@REM
@REM   📜 Changelog 2.1.0 (Production track):
@REM     • Automatic .env loading via python-dotenv
@REM     • Python launcher (py) with version preference
@REM     • Uvicorn auto-reload for development
@REM
@REM   Copyright (c) 2026 J. Apps
@REM   Licensed under the MIT License.
@REM
@REM ======================================================================

@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
python spotify_request_server_env.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo [ERROR] The song request server stopped with an error, see above.
pause
exit /b 1
