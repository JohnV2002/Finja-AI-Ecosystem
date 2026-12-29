#!/usr/bin/env python3
# ==============================================================================
#                          Finja VPet Command Bridge
# ==============================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Author: J. Apps (JohnV2002 / Sodakiller1)
#   Version: 2.7.0
#   Description: HTTP bridge between Twitch bot and VPet Desktop Pet plugin.
#
#   ✨ New in 2.7.0:
#     • In Docker only the panel's own address may send commands (FINJA_CHAT_ALLOWED_ORIGINS);
#       bodies are limited to one short command
#
#   ✨ New in 2.5.0:
#     • Host and port come from FINJA_CHAT_HOST / FINJA_CHAT_BRIDGE_PORT (Docker);
#       the local default stays 127.0.0.1:8091.
#
#   ✨ New in 2.4.1:
#     • Module version aligned for OAuth storage remediation; bridge behavior
#       is unchanged
#
#   📜 Changelog 2.4.0:
#     • Module version aligned for the Twitch OAuth reliability release;
#       bridge behavior is unchanged
#
#   📜 Changelog 2.3.0:
#     • Version number aligned with the rest of the Chat module (unified
#       module version, changelog still stays per-file) -- no code changes
#       to this file
#
#   📜 Changelog 2.2.1:
#     • Complete English documentation
#     • Professional file header with version info
#     • Comprehensive inline comments for all functions
#     • Improved code organization and readability
#
#   📜 Changelog 2.2.0:
#     • Initial release of command bridge
#     • POST endpoint for receiving commands from bot
#     • GET endpoint for VPet plugin to poll commands
#     • Timestamp-based command deduplication
#
#   Architecture:
#     Bot (bot_merged.html) → HTTP POST → Command Bridge → HTTP GET → VPet
#
#   Endpoints:
#     POST /command - Receive command from bot
#     GET  /command - Retrieve latest command for VPet
#
#   Copyright (c) 2026 J. Apps
#   Licensed under the MIT License.
# ==============================================================================

import os
import time
from pathlib import Path

from flask import Flask, request, jsonify
from flask_cors import CORS

from jcomm import check_bind

# ==============================================================================
# Flask Application Setup
# ==============================================================================

# Initialize Flask application as command bridge
# No CSRF token needed: there are no cookies or logins, commands are only taken as JSON (which makes
# browsers ask first), and the origins below decide which pages may send them.
app = Flask(__name__)  # NOSONAR
app.config['MAX_CONTENT_LENGTH'] = 8192

# The bot panel runs on a different port, so its origin has to be allowed.
# Local default stays open; the container lists only the overlay/panel origins.
ALLOWED_ORIGINS = [item.strip() for item in os.getenv("FINJA_CHAT_ALLOWED_ORIGINS", "*").split(",") if item.strip()]
CORS(app, origins=ALLOWED_ORIGINS or "*")

# ==============================================================================
# Global State
# ==============================================================================

# In-memory storage for the latest command
# Contains the command string and Unix timestamp to prevent duplicate execution
# VPet plugin checks timestamp to determine if command is new
latest_command = {
    "command": None,      # Command string (e.g., "drink", "eat", "play")
    "timestamp": 0        # Unix timestamp of when command was received
}

# ==============================================================================
# API Endpoints
# ==============================================================================

@app.route('/command', methods=['POST'])
def receive_command():
    """
    Receives a command from the Twitch bot via HTTP POST.
    
    Expected JSON payload:
    {
        "command": "drink"  // Command to execute in VPet
    }
    
    Returns:
        200: Success with command confirmation
        400: Bad request (missing JSON or command field)
    
    Example:
        POST http://127.0.0.1:8091/command
        Body: {"command": "drink"}
        
        Response: {"status": "success", "command_received": "drink"}
    """
    global latest_command
    
    # Parse JSON from request body
    data = request.json
    
    # Validate that request contains valid JSON
    if not isinstance(data, dict) or not data:
        return jsonify({
            "status": "error",
            "message": "Request must be JSON"
        }), 400
    
    # Extract command from payload
    command = data.get('command')
    
    # Validate that command field exists and is not empty
    if set(data) == {"command"} and isinstance(command, str) and 0 < len(command) <= 1024:
        
        # Update global state with new command and current timestamp
        latest_command = {
            "command": command,
            "timestamp": int(time.time())
        }
        
        return jsonify({
            "status": "success",
            "command_received": command
        }), 200
    
    # Return error if command field is missing
    return jsonify({
        "status": "error",
        "message": "No command provided in payload"
    }), 400


@app.route('/command', methods=['GET'])
def get_command():
    """
    Retrieves the latest command for VPet Desktop Pet plugin.
    
    VPet plugin polls this endpoint periodically to check for new commands.
    The timestamp helps VPet determine if the command is new or already executed.
    
    Returns:
        200: Always returns latest command state
    
    Response format:
    {
        "command": "drink",      // Latest command string or null
        "timestamp": 1704380400  // Unix timestamp or 0 if no command
    }
    
    Example:
        GET http://127.0.0.1:8091/command
        
        Response: {"command": "drink", "timestamp": 1704380400}
    """
    return jsonify(latest_command)

# ==============================================================================
# Application Entry Point
# ==============================================================================

if __name__ == '__main__':
    """
    Starts the Flask development server on localhost:8091.
    
    Configuration:
        Host: 127.0.0.1 (localhost only, not accessible from network)
        Port: 8091 (different from bot and other services)
        Debug: False (production mode for stability)
    
    Note:
        This is a simple in-memory bridge suitable for local development.
        For production, consider using a proper message queue or database.
    """
    host = os.getenv("FINJA_CHAT_HOST", "127.0.0.1")
    port = int(os.getenv("FINJA_CHAT_BRIDGE_PORT", "8091"))
    check_bind(Path(__file__).parent, host, port)
    app.run(host=host, port=port, debug=False)
