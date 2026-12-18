# Crypto Contract — ALWAYS ACTIVE

When code touches encryption, hashing, passwords, tokens, signatures, TLS, keys,
secrets, `.env`/compose files or customer data, resolve the Crypto Contract:

```text
crypto-contract detect .
crypto-contract init .      # only when crypto_contract.json is missing
crypto-contract plan .
crypto-contract gate .      # before saying done
```

- No custom crypto. Python projects call `jcrypto` (profile `pq-hybrid-2026`); other
  languages use the vetted library `plan` names (Tink, libsodium, node:crypto, Go x/crypto).
- Hybrid post-quantum: X25519 + ML-KEM-768 for key exchange and sealing,
  Ed25519 + ML-DSA-65 for signatures, AES-256-GCM for data, Argon2id for passwords.
- Randomness comes from the OS only. Never MD5/SHA-1 for security, never ECB,
  static IVs, disabled TLS verification or JWT `none`.
- Secrets and keys are runtime configuration, never committed, never printed
  or logged. Secret audits report names and verdicts only.
- Whether a project holds customer data is the human's decision; ask. Ask the
  same for each data store's lifecycle (retention, erasure, backup age) and
  record it in `crypto_contract.json`; never invent it.
- Exceptions require a written reason. No legacy baseline: new and changed
  code complies immediately. A Stop hook runs the gate on the files you edited;
  treat its block as mandatory.
