# ======================================================================
#          Finja Web Crawler – Dockerfile
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-web-crawler
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 3.0.0
#
#   Description: The search service: asks a few official sources through Tor.
#   No Docker access, no browser, no questions kept.
#
#   New in v3.0.0: one image instead of three; digest-pinned base image,
#   hash-checked wheels, an unprivileged user and port 8090.
#
#   Copyright (c) 2026 J. Apps – Licensed under the MIT License.
# ======================================================================

ARG BASE_IMAGE=python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements.lock \
    && addgroup --system crawler \
    && adduser --system --ingroup crawler crawler

# Application files stay owned by root: the service cannot change its own code.
COPY search_api.py sources.py crawler_stats.py analytics_sender.py ./
COPY analytics_contract.json communication_contract.json ./
COPY contracts/communication ./contracts/communication
COPY core ./core
COPY jcomm ./jcomm

USER crawler
EXPOSE 8090
CMD ["uvicorn", "search_api:app", "--host", "0.0.0.0", "--port", "8090", "--no-access-log"]
