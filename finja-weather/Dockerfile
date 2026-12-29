# ======================================================================
#          Finja Weather API – Dockerfile
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-weather
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 1.3.0
#
#   New in v1.3.0: digest-pinned base image, hash-checked wheels from
#   requirements.lock, an unprivileged user and port 8095.
#
#   New in v1.1.0: ships core/ (structured errors), the Analytics Contract
#   sender, its contract file and weather_stats.py.
#
# ----------------------------------------------------------------------
#
#   Copyright (c) 2026 J. Apps
#   Licensed under the MIT License
#
# ----------------------------------------------------------------------
#
#   Description:
#     Builds the weather microservice container.
#     Supports Open-Meteo (default) and Google Weather API.
#     No user data, no consent storage.
#
# ======================================================================

ARG BASE_IMAGE=python:3.14-slim@sha256:a2b82f3c48559aa0a8446d9af49826b6e2b2016f4cd2afabfe6013ec53729170
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && addgroup --system weather \
    && adduser --system --ingroup weather weather

# Application files stay owned by root: the service cannot change its own code.
COPY weather_api.py providers.py weather_stats.py analytics_sender.py ./
COPY analytics_contract.json communication_contract.json ./
COPY contracts/communication ./contracts/communication
COPY core ./core
COPY jcomm ./jcomm

USER weather
EXPOSE 8095
CMD ["uvicorn", "weather_api:app", "--host", "0.0.0.0", "--port", "8095", "--no-access-log"]
