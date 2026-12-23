# Crypto Contract 0.9.0 — Security Era Plan and Engine

**Project:** Finja AI Ecosystem  
**Module:** AI-Coding / Crypto Contract  
**Author:** J. Apps (JohnV2002 / Sodakiller1)  
**Version:** 0.9.0  
**Description:** Architecture, decisions and the phase 1 engine of the J. Apps Security Era (roadmap Phase 4).  
**New in 0.9.0:** `install-skills` also serves ZCode (Z.ai): skill, always-on rules and the gate hooks; the hook runner reads ZCode's `ApplyPatch` payload.  
**New in 0.8.0:** Phase 6 inspection fixes. Scanner rules for Java, Kotlin, C#, PHP and Go (trust-all TLS, `CURLOPT_SSL_VERIFYPEER`, non-constant-time compares, non-crypto random tokens, Go password hashes); key files without extension (`id_rsa`, `id_ed25519`, `.ppk`); secrets in YAML, `.properties`, INI and connection strings (`CC-KEY-005`, `CC-KEY-006`). Fewer false alarms: interpolated nonces, f-string generated values, `*_tokens` counts, `test-` fixture values, random picks from a list. In test files only private keys and provider tokens block, everything else drops to low. `plan`, `preflight` and fixes name the right library per language (jcrypto is Python only). Agent hooks: edited files are remembered, the Stop gate blocks a turn on critical/high findings in them (Claude Code, Codex, Grok).  
**New in 0.7.0:** `install-skills` also serves Antigravity (global plugin with skill and always-on rule); Grok, Kimi and Antigravity are default engines, apps that are not installed are skipped.  
**New in 0.6.0:** data lifecycle per store (`retention_days`/`until`, `erasure`, `backup_days`) in `crypto_contract.json`, checked by `validate`, listed by `plan`/`preflight`, asked for by the skill.  
**New in 0.5.0:** `infra/trust-vm/firewall-hosts.sh` (SSH and OpenBao only from named hosts, auto-rollback) and Sir Fisholot transport — `infra/fisholot/` (trust VM mixer as forced SSH command writing to `/dev/random` without credit, watch VM feeder pulling the phone's spool over ADB/WLAN). Fully optional.  
**New in 0.4.0:** `infra/docker-vm/japps-images` — image pins of the deployed projects for Flare's update watch, behind a narrow sudo rule (image lines only).  
**Earlier in 0.3.0:** `bao_guard.py` — read-only OpenBao guard on the trust VM: project isolation, config drift against a reviewed baseline, published security advisories vs. the running version; docker host (phase 3b) and sealed backups.  
**Earlier in 0.2.0:** Watch VM (phase 3a): Docker install, PKI-backed TLS 1.3 relay, Analytics + Flare moved, Flare tokens renewed into OpenBao; Error Box defined.  
**Earlier in 0.1.0:** Plan and decisions of 2026-12-12; `crypto-contract` CLI (scanner, secrets audit, gate) and the `jcrypto` runtime.  
**Copyright:** (c) 2026 J. Apps — Licensed under the MIT License.

> Status: **phase 1 built** (engine + `jcrypto` + tests). This file stays the
> single source of truth for the plan; update it when decisions change.

## Quick start

```powershell
cd AI-Coding\crypto-contract
python -m pip install -e .                 # crypto-contract CLI (no dependencies)
python -m pip install -e .\runtime\python  # jcrypto runtime (cryptography, argon2-cffi)

crypto-contract detect PROJECT
crypto-contract init PROJECT               # writes crypto_contract.json
crypto-contract scan PROJECT
crypto-contract secrets PROJECT [MORE ...] # never prints values
crypto-contract gate PROJECT               # changed files; --all for everything
```

```python
import jcrypto
from jcrypto.keys import EnvKeySource

keys = EnvKeySource.from_env()          # JCRYPTO_KEK_<ID>, JCRYPTO_KEK_CURRENT
token = jcrypto.encrypt_text("kunde@example.org", keys=keys, context="customers.email:42")
email = jcrypto.decrypt_text(token, keys=keys, context="customers.email:42")
stored = jcrypto.hash_password("correct horse battery staple")
```

Layout: `crypto_contract/` (CLI and scanner), `runtime/python/jcrypto/`
(runtime library, own `pyproject.toml`), `skill-pack/crypto-contract/`
(agent skill and always-active rules), `tests/` and `runtime/python/tests/`.

## Why

J. Apps projects handle real customer data most of the time. Production `.env`
files have held weak passwords, and every project rolled its own crypto (or none).
The Security Era builds one shared, audited foundation **before Finja V3**, so
that V3 and every later project start on top of it.

Trigger: in December 2026 several large vendors jointly urged migration to the
NIST post-quantum standards. RSA and SHA-256 are **not** broken; the real risk is
"harvest now, decrypt later" against today's key exchange (RSA/ECDH). Symmetric
crypto (AES-256) and hashes stay safe.

## Ground rules (non-negotiable)

1. **No custom cryptography.** Only vetted libraries (Python `cryptography` on
   OpenSSL 3.5+, libsodium, liboqs only where needed) and a vetted key server.
2. **Hybrid key exchange:** X25519 + ML-KEM-768 everywhere a connection is built.
3. **Symmetric:** AES-256-GCM or XChaCha20-Poly1305. New hashes SHA-384/512,
   SHA3 or BLAKE2b; SHA-256/HMAC-SHA-256 remain allowed. Passwords: Argon2id.
4. **Crypto agility:** every encrypted record carries a header with format
   version and algorithm ID, so a later switch is config + re-encryption job.
5. **Randomness comes from the OS** (`secrets`, `getrandom`). Physical entropy is
   only ever mixed in, never the sole source.
6. **One project, one identity, own keys.** A compromised MSR must not reach
   Finja's memory or any other project's keys.
7. **No secrets in `.env` as the target state.** Projects hold one short-lived
   identity credential and fetch only their own secrets at start.

## Architecture: three tiers

```text
 TIER 1 — TRUST (own small VM, does nothing else)
 ┌────────────────────────────────────────────────┐
 │ OpenBao: keys, secrets, PKI, transit, audit    │ ← Entropy service mixes into
 │ rotation · policies · one identity per project │   the VM's kernel pool
 └───────────────┬────────────────────────────────┘
       mTLS over WireGuard (PSK), "give me MY key" only
                 │
 TIER 2 — WATCH  │                 TIER 3 — WORKLOADS
 Flare · Analytics · Error Box     Finja · MSR · Website · every project
 sees state, never secrets         encrypts locally with jcrypto
```

| Tier | Members | May | Must never |
|------|---------|-----|------------|
| Trust | Key server, entropy service, contract policies | hold master keys, issue identities, rotate, audit | run workloads, be reachable from the internet, hold customer data |
| Watch | Flare, Analytics Collector, Error Box (the Error Contract pipeline: projects raise structured codes instead of `print`, the collector counts them, Flare acts past a threshold) | read health, logs, audit counts; propose repairs | read secrets or keys; own a raw `docker.sock` (use a read-only socket proxy); repair without human approval |
| Workloads | Finja, MSR, Website, all other projects | fetch their own secrets, unwrap their own data keys | see another project's keys or secrets |

### Envelope encryption (why the trust VM is not a bottleneck)

The trust VM does **not** encrypt every record. Each project gets data keys
(DEKs) wrapped by a key-encryption key (KEK) that never leaves the trust VM.
Projects encrypt locally with `jcrypto`; the trust VM only wraps and unwraps.
Running projects cache unwrapped DEKs in memory, so a short trust-VM outage does
not stop them; only cold starts need it.

## Decisions (2026-12-12)

| # | Topic | Decision | Notes |
|---|-------|----------|-------|
| D1 | Where the trust VM runs | Small VM on the home TrueNAS, 2–4 GB RAM | Own hardware: a rented vServer host could read RAM. OpenBao needs well under 1 GB. Put its disk on an encrypted ZFS dataset. |
| D2 | Key server | **OpenBao** (open-source Vault fork, Linux Foundation) — recommended, confirm during phase 2 | Verify then: current version, Go ≥ 1.24 build (hybrid ML-KEM TLS by default), transit key types. |
| D3 | Unseal after reboot | **Shamir 3-of-5**, manual | Each reboot needs 3 shares. Rule: **no place holds more than one share** (see below). |
| D4 | Customer data | Differs per project: databases, JSON files, Docker volumes, external services | Contract needs a per-project data-store inventory (see below). |
| D5 | Where the watch tier runs | **Own small Debian VM** (2 GB) for Flare, Analytics Collector and Error Box, separate from the new Docker workload VM | A compromised or runaway workload cannot blind or stop its watchers. |
| D6 | Flare fix bridge (later) | Flare may propose and, after **human acceptance**, ship real fixes to production (error → fix → accepted → pushed) | Shape: the bridge never holds a shell or `docker.sock` on workload hosts. An accepted fix becomes a signed deploy request (jcrypto hybrid signature, human approval recorded); the workload host verifies the signature and applies only that change. Every step lands in the audit log. |

### Share distribution for D3

Five shares, threshold three, at most one per place, so no single breach unlocks
the vault:

1. Proton Pass (as a secure note; a passkey cannot hold a Shamir share)
2. Paper copy in a safe
3. Encrypted offline USB stick
4. A second, separate place or trusted person
5. Another physical location

Initialise with per-share encryption where possible (`-pgp-keys`), revoke the
initial root token after setup and regenerate it from shares only when needed.

## Data-store inventory (per project)

Each project's `crypto_contract.json` lists where customer data lives:

| Kind | Required protection |
|------|---------------------|
| `database` | Field-level encryption for personal fields via `jcrypto`; DB credentials from the trust VM, rotated |
| `json` | File-level envelope encryption; no plaintext copies in backups or logs |
| `docker_volume` | Encrypted host storage (LUKS2 / ZFS encryption) plus app-level encryption for personal data |
| `external` | Documented processor (GDPR Art. 28 agreement), what is sent, where, retention; tokens from the trust VM |

## Secret handling

| Secret class | Handling |
|--------------|----------|
| Database passwords | Dynamic, short TTL, rotated by the trust VM |
| Internal service credentials | mTLS certificates from the trust VM's PKI, auto-renewed |
| Third-party tokens (Discord, Twitch, APIs) | Stored in the trust VM with age tracking and rotation reminders; rotation is manual where the provider has no API |
| Encryption keys | KEKs in the trust VM only; DEKs wrapped |

Bootstrap ("secret zero"): each project gets exactly one identity credential
(certificate or AppRole with a wrapped secret ID) that only grants its own path.

## Transport

- TLS 1.3 with X25519MLKEM768 at the edge and between services.
- WireGuard between hosts (home ↔ rented vServer) **with pre-shared key**;
  plain WireGuard is not post-quantum safe.
- SSH with OpenSSH 10 (hybrid key exchange by default).
- Docker networks do not encrypt by themselves; encryption is explicit.

## Entropy service — Project Sir Fisholot 🐟

```text
Physical scene → phone camera → frame analysis → health tests
  → conditioning (SHA-256) → spool files on the phone
  → feeder on the watch VM (ADB over WLAN, key-authorised)
  → SSH key "sir-fisholot" on the trust VM (forced command: mix only)
  → written to /dev/random: mixed into the kernel pool, no entropy credit
```

- Mixing only: the output is at least as strong as the OS generator alone, even
  if the camera fails, the fish sleeps or someone manipulates the picture.
- It does not measurably strengthen a healthy kernel generator; it is an extra
  layer and an experiment, and stays optional.
- Transport (0.5.0): `infra/fisholot/`. `fisholot_mix.py` is the forced command
  of the trust VM key; it takes whole 32-byte blocks only (32 B to 64 KiB per
  call), refuses repeated or constant blocks, writes to `/dev/random` (no root,
  no credit) and keeps counts only in `~/.local/state/fisholot/stats.json`.
  `fisholot_feeder.py` (user unit `fisholot-feeder.service`) pulls finished
  spool files from the phone every minute, starts the collector app if needed
  and deletes files only after the mixer accepted them. SSH with a pinned host
  key and a forced command replaces the planned mTLS service: no extra
  listening daemon on the trust VM.
- Without the fish: phone off, camera dark, WLAN down or feeder stopped all mean
  "no extra mixing", never "less randomness". Flare shows Sir Fisholot's last
  delivery and warns only when the mixer refuses data.
- Collector app 1.1.0 (separate AndroidEntropy project, not in this repository) writes
  conditioned blocks to `files/spool/blocks-<ms>.bin`, keeps the screen on while
  collecting and accepts an `autostart` extra from the feeder.
- Long-running device: rooted Nokia 6 (TA-1021, Android 9, arm64, Magisk,
  Termux). Since 2026-12-12: ADB authorised by key (no auth bypass), USB
  debugging persistent, app v1.0.2 installed and starting cleanly.

## Data lifecycle per store (0.6.0)

Every entry in `data.stores` carries a lifecycle; for customer data it is required:

```json
"lifecycle": {
  "retention_days": null,        // 1..3650, or use "until"
  "until": "account_deleted",    // or "project_retired"; not both with retention_days
  "erasure": "command",          // command | documented_manual | automatic_expiry | not_personal | planned
  "backup_days": 14              // how long the data still lives in backups (0..3650)
}
```

`init` writes it undecided (`null` / `planned`); `plan` and `preflight` list every
undecided part until the human has decided it. The AIs ask, they never fill it in
themselves. That is the per-project data inventory, built one project at a time.

## Contract engine (built in 0.1.0)

Same style as the Error, GitHub and Analytics contracts:

| Command | Purpose | Exit 1 when |
|---------|---------|-------------|
| `detect` | languages, crypto libraries, data-store hints, env files, Docker | — |
| `init` | writes `crypto_contract.json` (profile `pq-hybrid-2026`) | — |
| `validate` | checks the contract; `data.customer_data` must be decided, customer-data stores need a `lifecycle` block | violations |
| `scan` | full source scan with 20 rules | critical/high findings |
| `secrets` | strength, cross-project reuse and git/Docker hygiene of `.env` and compose secrets; **never prints values** | weak, placeholder, reused, hygiene |
| `gate` | scan of changed files (git); `--all` for everything | critical/high findings |
| hooks (0.9.0) | `install-skills` merges a PostToolUse and a Stop hook (`python -m crypto_contract.hooks_runner`); Stop scans the files edited in the turn | critical/high findings in edited files; three blocks in a row without a new edit let the agent stop |
| `plan` | migration steps from contract + findings | — |
| `preflight` | session summary, writes `.crypto_contract/ACTIVE.md` | — |
| `install-skills` | skill + always-active rules for Codex, Grok, Claude | — |

Rules: `CC-TLS-001/002` (disabled verification, old TLS), `CC-CIPH-001..004`
(broken ciphers, ECB, static IV, unauthenticated modes), `CC-HASH-001/002`
(MD5/SHA-1, escalated in security context), `CC-RAND-001` (non-crypto RNG for
secrets), `CC-KEY-001..004` (private keys, hard-coded secrets, provider tokens,
credentials in URLs — always redacted), `CC-JWT-001`, `CC-PWD-001/002`,
`CC-RSA-001`, `CC-PQ-001` (classical public-key without hybrid), `CC-CMP-001`
(non-constant-time compare), `CC-LOG-001` (secrets in logs).

Exceptions always need a reason: `exceptions` / `scan_exclude` in
`crypto_contract.json`, or inline `crypto-contract: allow CC-XXX-000 <reason>`
(same line or the comment line above). Entries without a reason are ignored.

### jcrypto 0.1.0 (Python runtime)

| API | Algorithm |
|-----|-----------|
| `encrypt / decrypt / *_text / rewrap` | envelope: fresh AES-256-GCM data key per message, wrapped by a KEK (AES-256-GCM); `context` binds the value to its place; KEK rotation without touching the payload |
| `seal / open_sealed`, `HybridPrivateKey` | X25519 + ML-KEM-768, HKDF-SHA-384 over the full transcript, AES-256-GCM |
| `SigningKey / VerifyKey` | Ed25519 + ML-DSA-65; both must verify |
| `hash_password / verify_password / needs_rehash` | Argon2id, t=3, m=64 MiB, p=4 (RFC 9106) |
| `mac.mac / verify_mac / blind_index / digest` | HMAC-SHA-384, searchable blind index, SHA-2/SHA-3/BLAKE2 only |
| `tokens.*` | OS CSPRNG, minimum 128 bits |
| `keys.StaticKeySource / EnvKeySource` | key rings; OpenBao becomes another `KeySource` in phase 2/3 |

Every blob starts with magic, format version and suite ID, so algorithms can
change later without guessing. Errors are typed (`JCryptoError.reason`) and
carry no secret detail; projects map them to their own Error Contract codes.
Requires `cryptography` with ML-KEM/ML-DSA (verified with 51.0.1 on OpenSSL 4.1).

## Phases

| Phase | Work | Status |
|-------|------|--------|
| 1 | Contract spec, `jcrypto` (Python), scanner, secret scan across all projects; replace weak production passwords immediately | 🟡 engine + jcrypto built; password replacement pending |
| 2 | Trust VM on TrueNAS: OpenBao, Shamir unseal, audit, PKI, WireGuard, off-NAS snapshot backups (scripts: `infra/trust-vm`) | ✅ 2026-12-12: VM hardened, OpenBao 2.7.3 (raft, TLS 1.3 + X25519MLKEM768), Shamir 3-of-5, config-only audit, admin token (root revoked), daily write-only off-site snapshots, WireGuard with PSK to the hub, PKI with auto-renewed server cert. 2026-12-13: daily read-only `bao_guard.py` (isolation, drift, advisories; own metadata-only token) |
| 3a | **Watch VM** (D5): hardened Debian 13, Docker with pinned repo key, zram instead of disk swap. Analytics Collector and Flare core moved off the old Docker host; old addresses kept alive by relays, the Flare hop runs over TLS 1.3 (X25519MLKEM768) with a PKI certificate renewed weekly; exposed Flare agent tokens renewed, source of truth in OpenBao | ✅ 2026-12-12 |
| 3b | **New Docker host, built clean** (roadmap 4.4): hardened Debian on an encrypted dataset, Docker with user-namespace remap, read-only socket proxy, secrets only from OpenBao (one identity per project), TLS from the PKI (scripts: `infra/docker-vm`) | 🟡 2026-12-13: hardened Debian 13 (`harden.sh`), Docker with userns-remap, one CIDR-bound OpenBao AppRole per project with short-lived tokens, `.env` rendered to RAM only (`japps-secrets`), one `japps-project@` unit per project, Flare agents with narrow sudo rules; `japps-images` lets Flare's update watch see the deployed base-image pins. 2026-12-15: no workload container mounts the Docker socket; Flare's worker broker on the watch VM reaches Docker only through a rule-based proxy (Flare 2.15.0, worker shape only, everything else 403). Still open: encrypted dataset |
| 4 | Move projects one by one onto the new host (MSR on the hub joins OpenBao through the tunnel); weak and reused secrets are replaced by new OpenBao secrets on the way, not edited in `.env`; retire the old Docker VM | ✅ 2026-12-13: eight projects moved, Finja V2 sealed for V3 (jcrypto archive, key in OpenBao) and switched off, old Docker VM archived, wiped and deleted. Rotation of provider secrets still open |
| 5 | Flare control plane (roadmap 4.6); entropy transport + feeder | 🟡 collector app exists |
| 6 | Data lifecycle: retention, deletion, backups | 🟡 2026-12-13: Minecraft backups sealed with jcrypto onto their own disk, private key only in OpenBao (`infra/backup`). 2026-12-15 (0.6.0): every data store in `crypto_contract.json` carries `lifecycle` (retention, erasure, backup age); undecided parts are plan items, decided per project when it is worked on |
| → | Finja V3 | 🔒 |

## Open points

- Trust VM availability: if the NAS is down, cold starts of projects on the
  rented vServer cannot fetch secrets. Accept for now; consider a read replica later.
- Key-server backups must not live only on the same NAS; encrypted snapshot
  off-site, shares kept separately.
- Per-project list of data stores (D4) and their lifecycle: collected by the
  contract itself, one project at a time when it is worked on (the human decides).

## License

**MIT** (c) 2026 J. Apps — full text: repository root
[`LICENSE`](../../LICENSE).

## Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
