# Communication Contract 0.8.0 — Design

**Project:** J. Apps - AI-Coding Tooling · **Module:** communication-contract · **Author:** J. Apps (JohnV2002 / Sodakiller1)  
**Version:** 0.8.0  
**Description:** How J. Apps services talk to each other: declared links, service identities, signed requests, schemas, size limits, permissions and replay protection.  
**New in 0.8.0:** ZCode as an agent; CM-DRIFT-001 ignores a pure version bump.  
**New in 0.7.0:** jcomm hardening, scan rules for more languages, CM-DRIFT-001, agent hooks (Phase 6 inspection).  
**New in 0.6.0:** C12 endpoint control and C13 analytics events.  
**New in 0.2.0:** decisions recorded, engine and jcomm runtime shipped (see README).  
**New in 0.1.0:** first design draft (Security Era phase 5), inventory of today's links.  
**Copyright:** (c) 2026 J. Apps — Licensed under the MIT License.

Status: **decided 2026-12-16** (D1 = A signed requests, D2 = MSR pilot). Enforced by the 0.2.0 engine and jcomm runtime.

## 1. Scope

Covered: every message one J. Apps service sends to another J. Apps service —
HTTP API calls, webhooks between our own services, job/queue messages and SSH
forced commands.

Not covered (on purpose):

- End-user login (Firebase ID tokens, dashboard sessions). That is user auth.
- Calls to third-party APIs (OpenRouter, Discord, GitHub). Only the outbound
  rules (TLS, timeouts, no secrets in logs) apply to them.

The contract builds on the others: the Crypto Contract supplies keys and
primitives (no custom crypto), the Error Contract supplies the error codes,
the Analytics Contract supplies the privacy rules for what may be logged.

## 2. Inventory (2026-12-16)

| Link | Transport | Caller identity today | Schema / limits | Replay protection |
|------|-----------|----------------------|-----------------|-------------------|
| MSR plugins (Velocity + Lobby, Java) → MSR bot `/mc/v1` on ZAP | HTTP inside an SSH tunnel with a restricted key | **one Bearer token shared by both plugins** | partial | none |
| 6 projects (MSR, German Lonelys, roleplay, finja-canvas, finja-chat, Flare) → Analytics Collector | HTTP | **one ingest token shared by all senders**; no token configured = no auth at all | event schema 1.0, validated | `event_id` dedupe |
| Flare discord-service → Flare platform | Docker network | `X-Flare-Discord-Token` plus **`X-Flare-Approver-Id` header that is trusted as-is** | partial | none |
| Flare agents → platform (resolver, symbol) | Docker network | one token per agent (good) | versioned pydantic envelope with limits (good) | none |
| Watch VM → VMs (`flare-host-read`), Watch VM → Trust VM (Fisholot) | SSH forced commands | one SSH key per purpose (good) | fixed command set (good) | n/a |
| Services → OpenBao | TLS | Bao tokens / AppRole | Bao API | Bao |

What already works well: per-purpose SSH keys with forced commands, Flare's
versioned envelope with field limits, `compare_digest` everywhere, the
collector's `event_id` dedupe.

Gaps the contract closes:

1. Shared credentials: one token used by several callers, so the receiver
   cannot tell them apart and one leak exposes all.
2. Identity claims in plain headers or bodies (`X-...-Id`) that nobody verifies.
3. "Has the token" means "may do everything": no per-action permissions.
4. No replay protection on state-changing calls.
5. Untyped bodies (`payload: dict`), missing body size limits.
6. Missing auth fails open (collector without a token accepts everything).

## 3. Rules (draft)

**C1 — Declared links.** The receiving project's `communication_contract.json`
lists every action it serves; the calling project lists every action it calls.
Undeclared actions are refused.

**C2 — One identity per caller.** Every caller service has its own credential
per receiver. A credential is never shared between two services. Identity comes
only from the verified credential, never from a header or body claim.
Credentials live in OpenBao (`.env` only while transitional).

**C3 — Signed requests.** Every request carries an HTTP Message Signature
(RFC 9421, `hmac-sha256`, `keyid` = caller service). Covered components:
`@method`, `@target-uri`, `content-digest` (RFC 9530, sha-256), and the
signature parameters `created`, `nonce`, `keyid`, `alg`. One key per caller
and receiver, at least 256 bits from the OS, stored in OpenBao.

**C4 — Permissions.** The receiver maps caller → allowed actions. Default deny,
least privilege.

**C5 — Schemas and limits.** One JSON Schema (draft 2020-12) per action and
version (`mc.join.check.v1`): `additionalProperties: false`, `maxLength` on
every string, `maxItems` on every array, `max_bytes` checked before parsing.
JSON Schema keeps it language-neutral (Python, Java, JS).

**C6 — Replay protection.** Each request carries a fresh 128-bit OS-random
nonce and a creation time. The receiver rejects anything older than 60 s or
with a nonce it has seen in that window. State-changing actions are idempotent
by message ID; retries reuse the ID.

**C7 — Transport.** TLS 1.3 with the Crypto Contract profile off-host.
Plaintext only on loopback, a container network or inside an SSH tunnel,
declared with a reason.

**C8 — Uniform refusals.** 401 unknown caller or bad signature, 403 action not
allowed, 409 replay, 413 too large, 422 schema violation; each with a code of
the COMM namespace (COMM-401 … COMM-860, registered in the root legend). No stack traces, no echo of the payload.

**C9 — Failure behaviour.** Callers set timeouts, bounded retries (same message
ID) and back-off. Each action declares fail-closed or fail-open with a reason
(example: the MSR join check is fail-open, `on-bot-down=allow`).

**C10 — No custom crypto.** Signatures and MACs come from jcrypto or the
platform's standard library; keys from OpenBao.

**C11 — Logging.** Log message ID, caller, action and verdict. Never bodies,
tokens or signatures.

**C12 — Endpoint control.** A receiver declares every port it listens on in
`listen`, with a scope (`loopback`, `container_network`, `lan`, `public`; all but
loopback with a reason). Each served action runs on a declared port no wider than
its transport allows. jcomm `check_bind` refuses to start an undeclared listener
(COMM-110); the engine checks compose files for undeclared or widened published
ports. Callers name the runtime variable with the receiver's URL in
`calls[].endpoint_env`; `call_endpoint` accepts https, plain http only to loopback
or a container service name, and no credentials, query or fragment in the URL.

**C13 — Analytics.** Verdicts, refusals and latency become Analytics Contract
events (`comm.request` at the receiver, `comm.call` at the caller) through the
project's own sender. Refusals reuse their COMM code as the error code. No
observer, no events and no extra work; a failing observer never changes a verdict.

## 4. Engine (planned, same shape as the other contracts)

`communication-contract detect | init | validate | plan | gate`, plus scan rules:

| Rule | Finds |
|------|-------|
| CM-AUTH-001 | route or handler without an auth dependency |
| CM-AUTH-002 | credential compared with `==` instead of a constant-time compare |
| CM-AUTH-003 | auth that is skipped when the credential is not configured (fail-open) |
| CM-ID-001 | identity taken from a request header or body claim |
| CM-SCHEMA-001 | untyped body (`payload: dict`, `await request.json()` without a schema) |
| CM-SIZE-001 | no body size limit |
| CM-TLS-001 | `http://` to a host that is not local |
| CM-SHARED-001 | one credential name used by more than one caller (contract level) |
| CM-PORT-001/002 | compose file publishes an undeclared port, or wider than its scope |
| CM-PORT-003, CM-ENDPOINT-001 | served action without a declared port; call without `endpoint_env` (contract level) |

Runtime helpers: Python `jcomm` (sign, verify, replay cache, schema check), a
Java reference class for the MSR plugins, JS later.

## 5. Decisions (taken 2026-12-16: D1 = A, D2 = MSR plugins → MSR bot)

**D1 — How requests prove their caller.** Options:

- **A. Signed requests (recommended):** HTTP Message Signatures (RFC 9421,
  a published standard) with HMAC-SHA256, one key per caller, `keyid` names
  the caller. Signature covers method, path, body digest, creation time and
  nonce. Works through SSH tunnels, Cloudflare and reverse proxies; easy in
  Python, Java and JS; HMAC-SHA256 stays safe against quantum computers.
- B. Mutual TLS with client certificates from the OpenBao PKI. Strong and
  standard, but breaks at TLS-terminating proxies (Cloudflare, Coolify) and
  makes the Java plugins' setup harder.
- C. Keep Bearer tokens, but one per caller plus a nonce/time header.
  Simplest, but a leaked token can be replayed forever until rotated, and the
  body is not bound to the token.

**D2 — Pilot link.** Recommended: MSR plugins → MSR bot (`/mc/v1`). It crosses
the internet, uses Java and Python (proves language independence), and has the
shared-token gap. Alternative: senders → Analytics Collector (most callers, but
fire-and-forget and low risk).

## 6. Roll-out

1. ✅ 0.1.0 — this design (decisions D1, D2).
2. ✅ 0.2.0 — engine (contract file, validate, scan rules, skill text) and the `jcomm` Python runtime.
3. ✅ 0.3.0 — path parameters (`params_schema`), Java signer for the MSR plugins, COMM codes.
4. ✅ 0.4.0 — keys in OpenBao (`secret/comm/<receiver>`), made and piped by `scripts/comm-keys.sh`.
5. ✅ Pilot link live 2026-12-17 (MSR plugins → MSR bot).
6. ✅ 0.6.0 — endpoint control (C12) and analytics events (C13).
7. ✅ 0.7.0 — Phase 6 inspection: jcomm hardening, more languages, drift check, hooks.
8. Every other link when its project is worked on — the same
   "no legacy baseline, migrate when touched" rule as the Crypto Contract.

## License

**MIT** (c) 2026 J. Apps — full text: repository root [`LICENSE`](../../LICENSE).

## Support & Contact

J. Apps — issues and questions via the Finja-AI-Ecosystem GitHub repository.
