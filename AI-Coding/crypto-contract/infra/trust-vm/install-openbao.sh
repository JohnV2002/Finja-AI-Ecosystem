#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/install-openbao.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.8.0
# Description: Download, verify (GPG + SHA-256) and install the OpenBao .deb on the trust VM.
# New in v0.2.0: downloads are HTTPS-only, also after redirects (--proto/--proto-redir =https).
# Earlier in v0.1.0: Pinned release key fingerprint; refuses to install on any mismatch.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
#   ssh trust-vm 'sudo BAO_VERSION=2.7.3 bash -s' < install-openbao.sh
set -euo pipefail

: "${BAO_VERSION:?set BAO_VERSION, e.g. 2.7.3}"
# Primary key fingerprint published on openbao.org/docs/install (key file openbao-gpg-pub-20240618.asc).
BAO_KEY_FPR="66D15FDD87287219C8E15478D200CD702853E6D0"
KEY_URL="https://openbao.org/assets/openbao-gpg-pub-20240618.asc"
REL="https://github.com/openbao/openbao/releases/download/v${BAO_VERSION}"
DEB="openbao_${BAO_VERSION}_linux_amd64.deb"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"

curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSLO "$KEY_URL"
gpg --batch --quiet --import openbao-gpg-pub-20240618.asc
if ! gpg --batch --with-colons --fingerprint | grep -q "^fpr:::::::::${BAO_KEY_FPR}:"; then
    echo "ABORT: OpenBao key fingerprint does not match the pinned value" >&2
    exit 1
fi

curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSLO "$REL/checksums.txt"
curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSLO "$REL/checksums.txt.gpgsig"
curl --proto '=https' --proto-redir '=https' --tlsv1.2 -fsSLO "$REL/$DEB"
gpg --batch --verify checksums.txt.gpgsig checksums.txt
grep " ${DEB}\$" checksums.txt | sha256sum -c -

apt-get install -y -q "./$DEB"
bao version
