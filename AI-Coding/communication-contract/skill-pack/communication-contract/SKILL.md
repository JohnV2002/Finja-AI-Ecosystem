---
name: communication-contract
description: >
  J. Apps Communication Contract. Use whenever code makes or answers a call
  between two J. Apps services: HTTP APIs, webhooks, bridges, job or queue
  messages, service tokens, API keys between services, request signing,
  request schemas, body size limits, replay protection or service identity.
  Requests are signed with jcomm (RFC 9421, one key per caller).
metadata:
  short-description: "Signed, declared and schema-checked service-to-service calls"
---

<!-- Communication Contract skill · J. Apps · Version 0.7.0 · MIT -->

# Communication Contract

How J. Apps services talk to each other. Builds on the Crypto Contract (keys,
no custom crypto) and the Error Contract (refusal codes). No legacy baseline:
new and changed links comply immediately; old links migrate when touched.

## Before changing a link

1. `communication-contract detect PROJECT` and read `communication_contract.json`.
   Missing: `communication-contract init PROJECT`, then ask the human which
   services this one serves and calls. Never invent links or callers.
2. `communication-contract plan PROJECT` for the migration items.

## Rules

- **Declare every action** in the receiver's `serves` (method, path, schema,
  `max_bytes`, `callers`, `transport`, `state_changing`) and in the caller's
  `calls` (`on_down`: `fail_closed`, or `fail_open` with a reason).
- **One identity per caller.** Each calling service has its own key per
  receiver (≥ 32 bytes from the OS, stored in OpenBao at `secret/comm/<receiver>`;
  `.env` only while `keys.provider` is `env-transitional`). Never share a key between
  services. Create, rotate and deliver keys only with `scripts/comm-keys.sh` (values go
  through pipes, never onto a terminal, into chat, logs or git).
- **Sign every request** with jcomm (`sign_request`) and check it on the
  receiver with `Receiver.check` (signature, 60 s window, nonce replay cache,
  permission, schema). The caller is `Accepted.caller` — never a header or
  body field such as `X-...-Id`.
- **Schemas:** JSON Schema 2020-12, closed objects
  (`additionalProperties: false`), `maxLength` on strings, `maxItems` on
  arrays, only keywords jcomm enforces. Version actions: `area.verb.v1`.
- **Refusals:** 401/403/404/409/413/422/503 from `Refusal.status`, body
  `Refusal.to_dict()` (status, COMM code, reason). Never echo
  the payload, never send stack traces.
- **Transport:** TLS 1.3 off-host. Plaintext only on loopback, a container
  network or inside an SSH tunnel, declared with `transport_reason`.
- **Retries** reuse the same body and get a fresh signature; state-changing
  actions are idempotent by a message ID in the body.
- **Logging:** caller, action, verdict. Never bodies, keys or signatures.
- **Endpoints:** declare every listening port in `listen` (`port`, `scope`
  loopback / container_network / lan / public, `reason` unless loopback) and
  call `check_bind(root, host, port)` before listening. Compose files publish
  loopback ports only as `127.0.0.1:<port>:<port>`. Each call names its URL
  variable in `calls[].endpoint_env` and reads it with `call_endpoint`; URLs
  are runtime configuration, never committed.
- **Analytics:** while the project's analytics is on, pass its sender's
  `enqueue` as `Receiver(observer=..., project_id=...)` and record outgoing
  calls with `call_event`. Off means no observer and no extra work.

## Java and other languages

The jcomm-v1 profile is fixed: components `@method @path @query
content-digest`, parameters `created`, `nonce`, `keyid`, `alg="hmac-sha256"`,
`tag="jcomm-v1"`, label `jcomm`. Any implementation must reproduce the test
vector in `runtime/python/tests/test_jcomm.py`. Java callers copy
`runtime/java/de/jappshome/jcomm/JcommSigner.java` (JDK only).

Paths with placeholders (`/mc/v1/access/{uuid}`) need a `params_schema`
(closed object of strings) covering path and query parameters.

## Before saying done

`communication-contract gate .` (changed files) or `gate . --all`.
