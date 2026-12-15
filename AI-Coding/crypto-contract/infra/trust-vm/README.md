# Trust VM v0.2.0 — OpenBao host

**Project:** J. Apps - AI-Coding Tooling · **Module:** crypto-contract/infra/trust-vm · **Version:** 0.6.0

Small Debian 13 VM (2 vCPU, 2 GB RAM, 20 GB disk on an encrypted dataset)
that runs only OpenBao. Addresses and user names are passed at run time and
never committed.

## Order

| Step | Script / action | Who |
|------|-----------------|-----|
| 1 | Debian 13 netinst, only "SSH server", root password empty | human |
| 2 | Dedicated SSH key in `authorized_keys`, temporary `/etc/sudoers.d/90-setup` | human |
| 3 | `harden.sh` — key-only SSH with PQ-first KEX, ufw LAN-only, swap removed, sysctl, no core dumps, security updates without auto-reboot | agent |
| 4 | `install-openbao.sh` — pinned GPG key, signed checksums, SHA-256, then `.deb` | agent |
| 5 | `configure-openbao.sh` — raft storage, TLS 1.3 only (X25519MLKEM768 negotiated), bootstrap cert, API port LAN-only | agent |
| 6 | `bao operator init -key-shares=5 -key-threshold=3`, unseal, `bao login` | **human only** — shares never pass through an agent |
| 7 | `bootstrap-openbao.sh` + `policies/admin.hcl` — engines `secret/` (kv-v2) and `transit/`, admin policy, orphan periodic admin token piped into `bao login`, root token revoked | agent |
| 8 | Weekly token renewal timer (user unit `bao-token-renew.timer`) | agent |
| 9 | `setup-backup.sh` — daily raft snapshot by system user `bao-backup` with a snapshot-only token, pushed via `rrsync -wo` (write-only: no read-back, no delete); the target prunes after 30 days | agent |
| 10 | Hourly recursive ZFS snapshot of the VM's dataset on the host, kept 2 weeks | human/agent in the NAS UI |
| 11 | `wireguard.sh` — point-to-point tunnel with PSK; the trust VM dials out (no inbound port at home, keepalive 25 s). Trust side: only the hub may reach TCP 8200 on `wg0`. Hub side: every new connection arriving from the tunnel is dropped (INPUT and FORWARD). Keys never leave their host; the PSK is piped host to host | agent |
| 12 | `setup-pki.sh` — root CA (`pki/`, 10 y) and intermediate (`pki_int/`, 5 y), ECDSA P-384, keys generated inside OpenBao. Role `trust-server` for OpenBao itself, role `service` (`*.japps.internal`, max 30 d) for phase 3. Server cert 90 d with all LAN/tunnel SANs, renewed weekly by `bao-cert-renew.timer` with a token that can only issue that cert; reload does not seal | agent |
| 13 | Remove `/etc/sudoers.d/90-setup` | agent |
| 14 | `setup-bao-guard.sh` + `policies/bao-guard.hcl` — daily read-only guard as user timer, own orphan periodic token, reviewed baseline (no sudo needed) | agent |
| 15 | `firewall-hosts.sh` — narrows the ufw rules from the whole LAN to named hosts: SSH only from the admin PC and the watch VM, OpenBao (8200) only from the admin PC, watch VM and docker VM; the hub rule on `wg0` and the default deny stay. Saves the old rules and rolls back automatically after 5 minutes unless `MODE=confirm` runs. Applied 2026-12-15 | human (sudo) |

Clients trust the root CA (`/etc/openbao/ca.crt` on the VM, `pki/ca/pem` from the
API). Windows Schannel clients report "revocation status unknown" because the CRL
is served over HTTPS by the same CA; OpenSSL-based clients are unaffected.

The audit device is declared in `openbao.hcl`: OpenBao 2.x refuses audit devices
created through the API, so no token can turn auditing off.

Run a script from the admin PC:

```bash
tr -d '\r' < harden.sh | ssh trust-vm 'sudo LAN_CIDR=<lan>/24 ADMIN_USER=<user> bash -s'
```

## Guard (`bao_guard.py`)

Runs daily as `bao-guard.timer` (user unit) and only reads metadata: its token
gets 403 on every secret, transit and AppRole credential path. Exit 0 = ok,
1 = findings, 2 = unchecked (a check could not run; never reported as ok).
Summary in `~/.local/state/bao-guard/last.json`, details in the user journal.

| Rule | Checks |
|------|--------|
| `BG-ISOLATION` | every `project-*` policy reads exactly `secret/data/projects/<name>`, nothing else, no wildcards, no write |
| `BG-PRIVILEGED` | no other policy (except `admin`) gets sudo, sys/ write, auth/identity write, transit key import/restore or wildcards on sensitive mounts |
| `BG-APPROLE` | role policies are exactly the project's policy, SecretID and token CIDR-bound, token TTL ≤ 1 h; roles added/removed |
| `BG-VERSION`, `BG-AUTH`, `BG-MOUNTS`, `BG-AUDIT`, `BG-RAFT`, `BG-POLICY` | drift against the reviewed baseline (server version, auth/secret/audit mounts, raft peers, policy texts) |
| `BG-ACME`, `BG-LISTENER`, `BG-UNAUTH`, `BG-SEAL` | ACME off, every listener with TLS, unauthenticated root/rekey endpoints disabled, unsealed active node |
| `BG-ADVISORY` | GitHub security advisories of OpenBao matched against the running version; plugin advisories only when the plugin is mounted |

After a deliberate change (upgrade, new project) review it and run
`~/.local/lib/bao-guard/bao_guard.py --write-baseline`; it refuses while a
high finding is open. Reporting to Flare (counts only) follows with the Flare feed.

## Unseal after every reboot

A reboot seals OpenBao (by design). Three share holders run `bao operator unseal`
on the VM. Unattended upgrades never reboot automatically for that reason.

## License

**MIT** © 2026 J. Apps — full text: repository root [`LICENSE`](../../../../LICENSE).

## Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
