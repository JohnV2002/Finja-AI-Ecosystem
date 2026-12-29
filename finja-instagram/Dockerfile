# ======================================================================
#          Finja Instagram Reels – Dockerfile
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-instagram
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 2.0.0
#
#   Description: Chromium without a window and the small service that
#   moves it. All traffic leaves through the VPN container next to it.
#
#   New in v2.0.0: digest-pinned base image, hash-checked wheels, only the
#   named files; the service cannot change its own code.
#
#   Copyright (c) 2026 J. Apps – Licensed under the MIT License.
# ======================================================================

ARG BASE_IMAGE=python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium fonts-liberation fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && groupadd --system browser \
    && useradd --system --gid browser --no-create-home browser

# Application files stay owned by root: the service cannot change its own code.
COPY instagram_api.py browser_api.py reel_stats.py analytics_sender.py ./
COPY analytics_contract.json communication_contract.json ./
COPY core ./core
COPY jcomm ./jcomm
COPY --chmod=0755 entrypoint.sh ./

USER browser
EXPOSE 8061
ENTRYPOINT ["/app/entrypoint.sh"]
