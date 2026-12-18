#!/usr/bin/env bash
# ============================================================================
# Project: J. Apps - AI-Coding Tooling
# Module: AI-Coding/crypto-contract / infra/trust-vm/harden.sh
# Author: J. Apps (JohnV2002 / Sodakiller1)
# Version: 0.8.0
# Description: Baseline hardening for the J. Apps VMs (Debian 13 trust/watch/docker, Ubuntu 24.04 Minecraft).
# New in v0.2.0: optional SWAP_MODE=zram (RAM-only swap); KEX list filtered to what this OpenSSH supports
#   (a rejected config is removed again); optional PUBLIC_PORTS opened in the same ufw run; disk swap units masked.
# Earlier in v0.1.0: SSH key-only + PQ-first KEX, ufw LAN-only, no swap, sysctl, unattended security updates.
# Copyright (c) 2026 J. Apps - Licensed under the MIT License.
# ============================================================================
#
# Run as root on the VM, values come from the environment (never committed):
#   ssh trust-vm 'sudo LAN_CIDR=<lan>/24 ADMIN_USER=<user> bash -s' < harden.sh
# Optional SWAP_MODE=zram (watch VM): compressed swap in RAM only, so nothing is
# paged to disk but small Docker hosts survive memory spikes. Default: off.
# Optional PUBLIC_PORTS="25565/tcp 19132/udp": services meant for everyone, opened
# before ufw is enabled so there is no outage window. Default: none.
# Idempotent: safe to run again after changes.
set -euo pipefail

: "${LAN_CIDR:?set LAN_CIDR, e.g. the home LAN in CIDR form}"
: "${ADMIN_USER:?set ADMIN_USER, the only account allowed to log in via SSH}"
export DEBIAN_FRONTEND=noninteractive
step() { printf '\n==> %s\n' "$*"; }

step "Packages"
apt-get update -q
apt-get -y -q full-upgrade
apt-get -y -q install ufw unattended-upgrades apt-listchanges systemd-timesyncd needrestart \
    curl ca-certificates gnupg

step "Swap off (secrets must never be paged to disk)"
for dev in $(swapon --show=NAME --noheadings); do
    swapoff "$dev"
    wipefs -q -a "$dev"   # no signature left, so nothing can re-enable it (also not gpt-auto)
done
sed -i -E 's|^([^#][^ \t]+[ \t]+none[ \t]+swap[ \t].*)$|# trust-vm: swap disabled # \1|' /etc/fstab
# gpt-auto still creates a swap unit from the partition TYPE after wipefs; mask it so boot is not "degraded".
# Only units of swap that is NOT active (zram appears under several alias names, e.g. by-diskseq).
for unit in $(systemctl list-units --type=swap --all --plain --no-legend | awk '$3 != "active" {print $1}'); do
    systemctl mask "$unit" >/dev/null
done
if [ "${SWAP_MODE:-off}" = "zram" ]; then
    step "zram swap (RAM only, never on disk)"
    apt-get -y -q install zram-tools
    printf 'ALGO=zstd\nPERCENT=50\nPRIORITY=100\n' > /etc/default/zramswap
    systemctl restart zramswap
fi

step "SSH: key only, one user, PQ-first key exchange"
cat > /etc/ssh/sshd_config.d/10-trust-hardening.conf <<EOF
# Managed by crypto-contract infra/trust-vm/harden.sh
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
AuthenticationMethods publickey
AllowUsers ${ADMIN_USER}
MaxAuthTries 3
LoginGraceTime 20
ClientAliveInterval 300
ClientAliveCountMax 2
X11Forwarding no
AllowAgentForwarding no
AllowTcpForwarding local
PermitTunnel no
HostKey /etc/ssh/ssh_host_ed25519_key
EOF
# Hybrid PQ first; curve25519 stays until every admin client speaks ML-KEM/sntrup.
# Only algorithms this OpenSSH knows: an unknown name makes sshd refuse to start (Ubuntu 24.04 has no ML-KEM).
KEX=""
for alg in mlkem768x25519-sha256 sntrup761x25519-sha512 sntrup761x25519-sha512@openssh.com curve25519-sha256 curve25519-sha256@libssh.org; do
    ssh -Q kex | grep -qx "$alg" && KEX="${KEX:+$KEX,}$alg"
done
printf 'KexAlgorithms %s\n' "$KEX" >> /etc/ssh/sshd_config.d/10-trust-hardening.conf
if ! sshd -t; then
    rm -f /etc/ssh/sshd_config.d/10-trust-hardening.conf   # never leave a config that blocks the next sshd start
    echo "sshd rejected the hardening config; removed it, SSH unchanged" >&2
    exit 1
fi
systemctl reload ssh

step "Firewall: deny inbound except SSH from the LAN (and PUBLIC_PORTS)"
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw allow from "$LAN_CIDR" to any port 22 proto tcp comment 'SSH from LAN'
for port in ${PUBLIC_PORTS:-}; do
    ufw allow "$port" comment 'public service'
done
ufw --force enable

step "Kernel hardening"
cat > /etc/sysctl.d/90-trust-hardening.conf <<'EOF'
# Managed by crypto-contract infra/trust-vm/harden.sh
kernel.kptr_restrict = 2
kernel.dmesg_restrict = 1
kernel.unprivileged_bpf_disabled = 1
net.core.bpf_jit_harden = 2
kernel.yama.ptrace_scope = 2
kernel.kexec_load_disabled = 1
kernel.sysrq = 0
fs.suid_dumpable = 0
fs.protected_fifos = 2
fs.protected_regular = 2
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.rp_filter = 1
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.all.accept_redirects = 0
net.ipv4.conf.default.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv6.conf.default.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.conf.all.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv4.conf.all.log_martians = 1
EOF
sysctl -q --system

step "No core dumps (they would contain key material)"
printf '* hard core 0\n' > /etc/security/limits.d/90-no-core.conf
mkdir -p /etc/systemd/coredump.conf.d
printf '[Coredump]\nStorage=none\nProcessSizeMax=0\n' > /etc/systemd/coredump.conf.d/90-none.conf

step "Automatic security updates, never an automatic reboot (a reboot seals OpenBao)"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
EOF
cat > /etc/apt/apt.conf.d/52trust-vm <<'EOF'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
EOF
mkdir -p /etc/needrestart/conf.d
# List only: restarting OpenBao would seal it, restarts happen on purpose.
printf "\$nrconf{restart} = 'l';\n" > /etc/needrestart/conf.d/90-trust-vm.conf

step "Time sync (TLS and audit timestamps depend on it)"
systemctl enable --now systemd-timesyncd
timedatectl set-ntp true

step "Root account locked"
passwd -l root >/dev/null

step "Summary"
ufw status verbose | sed -n '1,12p'
sshd -T | grep -E '^(permitrootlogin|passwordauthentication|allowusers|kexalgorithms) '
printf 'swap: %s\n' "$(swapon --show --noheadings | wc -l) active"
timedatectl show -p NTPSynchronized
aa-status --enabled 2>/dev/null && echo "apparmor: enabled" || echo "apparmor: not enabled"
[ -f /var/run/reboot-required ] && echo "REBOOT REQUIRED (kernel update)" || echo "no reboot required"
echo DONE
