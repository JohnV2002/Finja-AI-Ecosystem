# =====================================================================
#  Project: Finja Cloud Musik API Docker - Dockerfile
#  Module: finja-music-docker-spotify
#  Author: J. Apps (JohnV2002 / Sodakiller1)
#  Version: 1.7.1
#  Description: Dockerfile for the Music API service.
#
#  ✨ New in 1.5.0:
#    • Digest-pinned Python 3.14; dependencies are hash-checked wheels from
#      requirements.lock, so no compiler and no second stage are needed
#    • Song data is mounted and never becomes part of the image
#
#  📜 Changelog 1.3.0:
#    • Ships core/ (structured errors), the Analytics Contract sender, its
#      contract file and listening_stats.py
#
#  📜 Changelog 1.2.0:
#    • Version number aligned with the rest of the module (2026-07-20) --
#      no functional changes in this file specifically
#
#  📜 Changelog 1.1.0:
#    • Fixed SonarQube issue docker:S7019 (Shell form to Exec form)
#    • Translated comments to English
#    • Updated copyright to 2026
#
# ---------------------------------------------------------------------
#  Copyright (c) 2026 J. Apps
#  Licensed under the MIT License.
# =====================================================================

ARG BASE_IMAGE=python:3.14-slim@sha256:a2b82f3c48559aa0a8446d9af49826b6e2b2016f4cd2afabfe6013ec53729170
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && addgroup --system appgroup \
    && adduser --system --ingroup appgroup appuser \
    && mkdir -p Nowplaying Memory SongsDB \
    && chown appuser:appgroup Nowplaying Memory SongsDB

# Application files stay owned by root: the service cannot change its own code.
COPY app.py authorize_spotify.py listening_stats.py analytics_sender.py ./
COPY config_min.json analytics_contract.json communication_contract.json ./
COPY contracts/communication ./contracts/communication
COPY core ./core
COPY jcomm ./jcomm

USER appuser
EXPOSE 8022
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8022", "--no-access-log"]
