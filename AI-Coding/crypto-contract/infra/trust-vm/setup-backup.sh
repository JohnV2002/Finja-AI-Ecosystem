#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/setup-backup.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.9.0
# Description: Daily OpenBao raft snapshot, pushed write-only to an off-site host.
# New in v0.1.0: bao-backup system user, snapshot-only token, rrsync -wo target, systemd timer.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as the admin user (needs the admin token in ~/.vault-token and sudo):
#   tr -d '\r' < setup-backup.sh | ssh trust-vm \
#     'BACKUP_TARGET=<user>@<host> TARGET_HOSTKEY="<known_hosts line>" bash -s'
# Prints the backup user's public key; install it on the target with
#   restrict,command="/usr/bin/rrsync -wo <dir>" <key>
# Snapshots are encrypted by OpenBao's barrier: useless without 3 unseal shares.
set -euo pipefail
: "${BACKUP_TARGET:?user@host of the off-site target}"
: "${TARGET_HOSTKEY:?known_hosts line of the target (verified out of band)}"
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
HOME_DIR=/var/lib/bao-backup

echo "==> System user and SSH key"
id bao-backup >/dev/null 2>&1 || sudo useradd --system --home-dir "$HOME_DIR" --create-home \
    --shell /usr/sbin/nologin bao-backup
sudo install -d -o bao-backup -g bao-backup -m 700 "$HOME_DIR/.ssh" "$HOME_DIR/snapshots"
sudo test -f "$HOME_DIR/.ssh/id_ed25519" || \
    sudo -u bao-backup ssh-keygen -q -t ed25519 -N "" -C "bao-backup@trust-vm" -f "$HOME_DIR/.ssh/id_ed25519"
printf '%s\n' "$TARGET_HOSTKEY" | sudo -u bao-backup tee "$HOME_DIR/.ssh/known_hosts" >/dev/null
printf 'BACKUP_TARGET=%s\n' "$BACKUP_TARGET" | sudo tee /etc/default/bao-backup >/dev/null

echo "==> Snapshot-only policy and token (value piped, never printed)"
bao policy write raft-snapshot - <<'EOF'
path "sys/storage/raft/snapshot" { capabilities = ["read"] }
EOF
if ! sudo test -s "$HOME_DIR/token"; then
    bao token create -orphan -policy=raft-snapshot -period=720h -display-name=bao-backup -field=token \
        | sudo sh -c "umask 077; cat > '$HOME_DIR/token'; chown bao-backup:bao-backup '$HOME_DIR/token'"
fi

echo "==> Backup script"
sudo tee /usr/local/sbin/bao-backup >/dev/null <<'EOF'
#!/usr/bin/env bash
# Managed by crypto-contract infra/trust-vm/setup-backup.sh
set -euo pipefail
. /etc/default/bao-backup
export BAO_ADDR=https://127.0.0.1:8200 BAO_CACERT=/etc/openbao/ca.crt
BAO_TOKEN="$(cat /var/lib/bao-backup/token)"; export BAO_TOKEN
bao token renew >/dev/null
dir=/var/lib/bao-backup/snapshots
file="$dir/openbao-$(date -u +%Y%m%dT%H%M%SZ).snap"
bao operator raft snapshot save "$file"
( cd "$dir" && sha256sum "$(basename "$file")" > "$file.sha256" )
rsync -e "ssh -i /var/lib/bao-backup/.ssh/id_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes" \
    "$file" "$file.sha256" "${BACKUP_TARGET}:"
find "$dir" -name 'openbao-*' -mtime +7 -delete
echo "backup ok: $(basename "$file") $(stat -c %s "$file") bytes"
EOF
sudo chmod 755 /usr/local/sbin/bao-backup

echo "==> systemd service + daily timer"
sudo tee /etc/systemd/system/bao-backup.service >/dev/null <<'EOF'
[Unit]
Description=OpenBao raft snapshot to off-site target
After=network-online.target openbao.service
Wants=network-online.target

[Service]
Type=oneshot
User=bao-backup
ExecStart=/usr/local/sbin/bao-backup
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/var/lib/bao-backup
EOF
sudo tee /etc/systemd/system/bao-backup.timer >/dev/null <<'EOF'
[Unit]
Description=Daily OpenBao snapshot

[Timer]
OnCalendar=*-*-* 03:15
RandomizedDelaySec=15m
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now bao-backup.timer >/dev/null 2>&1

echo "==> Public key for the target:"
sudo cat "$HOME_DIR/.ssh/id_ed25519.pub"
