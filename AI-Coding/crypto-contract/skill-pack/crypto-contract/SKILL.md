---
name: crypto-contract
description: >
  J. Apps Crypto Contract (profile pq-hybrid-2026). Use whenever code touches
  encryption, hashing, passwords, tokens, signatures, TLS, keys, secrets, .env
  files, customer or personal data, Docker secrets, or randomness. No custom
  crypto: projects call jcrypto. Post-quantum hybrid (X25519 + ML-KEM-768,
  Ed25519 + ML-DSA-65); secret values are never printed.
metadata:
  short-description: "Post-quantum crypto and secrets foundation for every project"
---

<!--
Project: J. Apps - AI-Coding Tooling
Module: crypto-contract / skill-pack / SKILL.md
Author: J. Apps (JohnV2002 / Sodakiller1)
Version: 0.9.0
Description: Agent procedure for the Crypto Contract.
New in v0.1.0: First skill.
Copyright (c) 2026 J. Apps - Licensed under the MIT License.
-->

# Crypto Contract

One shared, audited crypto foundation for all J. Apps projects. Projects handle
real customer data, so the rules are strict and there is no legacy baseline:
new and changed code complies immediately; old code is migrated deliberately.

## Before touching crypto, secrets or customer data

1. `crypto-contract detect PROJECT` and read the root `crypto_contract.json`.
   Missing: `crypto-contract init PROJECT`, then ask the human whether the
   project holds customer data (`data.customer_data`) and where (`data.stores`).
   Never guess that decision.
   For every store also ask its lifecycle (`data.stores[].lifecycle`): how long
   the data stays (`retention_days` or `until`: `account_deleted` /
   `project_retired`), how one person's data is erased (`erasure`: `command`,
   `documented_manual`, `automatic_expiry`, `not_personal`) and how long backups
   keep it (`backup_days`). Undecided values stay `null`/`planned` and show up
   in `plan`; never invent them. This is how the per-project data inventory
   grows: one project at a time, whenever it is worked on.
2. `crypto-contract plan PROJECT` for the migration items.

## Writing code

- Call **jcrypto** only (Python: `pip install` from `runtime/python`):
  - store data: `jcrypto.encrypt / encrypt_text` with a `context` naming where
    the value lives (`"customers.email:<id>"`), key rotation via `rewrap`
  - look up encrypted values: `jcrypto.mac.blind_index`
  - passwords: `jcrypto.hash_password / verify_password / needs_rehash`
  - tokens and generated secrets: `jcrypto.tokens`
  - data for another host or a backup: `jcrypto.seal / open_sealed`
  - signatures: `jcrypto.SigningKey / VerifyKey`
- Other languages: jcrypto has no runtime there yet. Use the library `crypto-contract plan .`
  names for the language (Java/Kotlin: Tink, SecureRandom, `MessageDigest.isEqual`; C#: `AesGcm`,
  `RandomNumberGenerator`, `FixedTimeEquals`; PHP: libsodium, `password_hash(PASSWORD_ARGON2ID)`,
  `random_bytes`, `hash_equals`; JS/TS: `node:crypto` aes-256-gcm, `randomBytes`, `timingSafeEqual`;
  Go: `cipher.NewGCM`, `x/crypto/argon2`, `crypto/rand`, `subtle.ConstantTimeCompare`).
- Never implement or combine primitives yourself, never MD5/SHA-1 for security,
  never `random`/`Math.random` for secrets, never static IVs, never ECB, never
  disable TLS verification, never JWT `none`.
- Keys and secrets come from runtime configuration (transitional: environment
  via `EnvKeySource`; target: the trust-tier key server). Never commit them.
- Never print or log secret values. Report names, fingerprints or set/unset.
- Map `JCryptoError.reason` to the project's own Error Contract codes; do not
  forward crypto error details to users.

## Before saying done

1. `crypto-contract gate PROJECT` (critical/high in changed files block).
2. `crypto-contract secrets PROJECT` if env or compose files changed.
3. Report remaining findings honestly. Exceptions need a `reason` in
   `crypto_contract.json` (`exceptions` / `scan_exclude`) or an inline
   `crypto-contract: allow CC-XXX-000 <reason>` comment.
