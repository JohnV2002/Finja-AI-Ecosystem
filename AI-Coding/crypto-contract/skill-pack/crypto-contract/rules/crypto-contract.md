# Crypto Contract

For code touching crypto, secrets or customer data, follow the root
`crypto_contract.json` (profile pq-hybrid-2026). Use jcrypto only, never custom
crypto; keys and secrets come from runtime configuration and are never printed.
Run `crypto-contract gate .` before saying done.
