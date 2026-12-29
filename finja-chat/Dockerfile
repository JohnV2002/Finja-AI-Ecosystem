# Project: Finja Chat System
# Module: container / Dockerfile
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 2.7.1
# Description: One non-root image for the overlay pages, the song-request server and the VPet bridge.
# New in v2.7.0: Dependencies come hash-checked from requirements.lock; no private volume any more.
# New in v2.5.0: First container image (base image is a required digest-pinned build argument).
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.

ARG BASE_IMAGE
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FINJA_CHAT_HOST=0.0.0.0

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && addgroup --system chat \
    && adduser --system --ingroup chat chat \
    && mkdir -p /srv/static

COPY core ./core
COPY jcomm ./jcomm
COPY communication_contract.json ./
COPY analytics_sender.py analytics_contract.json authorize_spotify.py chat_stats.py spotify_request_server_env.py command_bridge.py ./
COPY index_merged.html bot_merged.html commands.html twitch_auth.js quickstart.svg /srv/static/

USER chat
EXPOSE 8088 8091 8099
CMD ["python", "spotify_request_server_env.py"]
