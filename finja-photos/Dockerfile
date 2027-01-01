# ======================================================================
#          Finja Photos – Dockerfile
# ======================================================================
#
#   Project: Finja - Twitch Interactivity Suite
#   Module:  finja-photos
#   Author:  J. Apps (JohnV2002 / Sodakiller1)
#   Version: 1.1.0
#
#   Description: The photo service: asks Immich and passes small copies on.
#   It has no volume and keeps nothing.
#
#   New in v1.0.0: First version; digest-pinned base image, hash-checked
#   wheels, an unprivileged user and port 8092.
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
    && addgroup --system photos \
    && adduser --system --ingroup photos photos

# Application files stay owned by root: the service cannot change its own code.
COPY photos_api.py immich.py trips.py analytics_sender.py ./
COPY analytics_contract.json communication_contract.json ./
COPY contracts/communication ./contracts/communication
COPY core ./core
COPY jcomm ./jcomm

USER photos
EXPOSE 8092
CMD ["uvicorn", "photos_api:app", "--host", "0.0.0.0", "--port", "8092", "--no-access-log"]
