# Communication Contract 0.8.0 — Signed, declared service-to-service calls

**Project:** J. Apps - AI-Coding Tooling · **Module:** communication-contract · **Author:** J. Apps (JohnV2002 / Sodakiller1)  
**Version:** 0.8.0  
**Description:** How J. Apps services talk to each other: declared actions, one key per caller, RFC 9421 signed requests, strict JSON Schemas, size limits, permissions and replay protection.  
**New in 0.8.0:** `install-skills` also serves ZCode (Z.ai): skill, always-on rules and the gate hooks; the hook runner reads ZCode's `ApplyPatch` payload. CM-DRIFT-001 ignores a pure `__version__` bump.  
**New in 0.7.0:** Phase 6 inspection fixes. jcomm refuses JSON nested deeper than 33 levels before parsing (was a `RecursionError`), `NaN`/`Infinity`, dot segments (`/x/..`) and targets without a leading slash; `uniqueItems` compares by JSON equality. Scan rules for Java, Kotlin, C#, Go and PHP (routes, fail-open checks, identity headers, Bearer and API-key calls), identity taken from body fields, files that answer 401/403 count as authenticated, `X-Request-Id`-style headers are not identities. CM-DRIFT-001: vendored jcomm copies must match this runtime (headers ignored). Agent hooks: edited files are remembered, the Stop gate blocks a turn on critical/high findings, contract problems or drift (Claude Code, Codex, Grok).  
**New in 0.6.0:** endpoint control (C12): `listen` ports with a scope, `serves[].port`, `calls[].endpoint_env`, jcomm `check_bind` / `call_endpoint` (COMM-110), compose scan CM-PORT-001/002. Analytics (C13): `Receiver(observer=...)` and `call_event` produce Analytics Contract events for verdicts, refusals and latency.  
**New in 0.5.0:** `install-skills` also serves Antigravity (global plugin with skill and always-on rule); Grok, Kimi and Antigravity are default engines, apps that are not installed are skipped.  
**New in 0.4.0:** caller keys live in OpenBao (`keys.provider = openbao`, `bao_path = comm/<service>`); `scripts/comm-keys.sh` creates, rotates and pipes them to the hosts without ever showing them. `init` now writes `openbao`.  
**New in 0.3.1:** CM-SCHEMA-001 trusts files that check every request with a jcomm `Receiver`; smaller helpers (Sonar).  
**New in 0.3.0:** path placeholders (`/access/{uuid}`) and query parameters checked by `params_schema`, the Java signer (`runtime/java`), refusals with COMM codes.  
**New in 0.2.0:** engine (`detect`, `init`, `validate`, `scan`, `gate`, `plan`, `preflight`, `install-skills`), CM-* scan rules, the jcomm Python runtime, agent skills.  
**Copyright:** (c) 2026 J. Apps — Licensed under the MIT License.

Security Era phase 5. Design, inventory of today's links and the decisions are in
[`DESIGN.md`](DESIGN.md). It builds on the [Crypto Contract](../crypto-contract/README.md)
(keys, no custom crypto) and the [Error Contract](../error-contract/README.md)
(refusal codes).

## The rules in one table

| Rule | What it means |
|------|---------------|
| C1 declared links | the receiver lists every action in `serves`, the caller in `calls` |
| C2 one identity per caller | each calling service has its own key per receiver; never shared |
| C3 signed requests | RFC 9421 HTTP Message Signatures, `hmac-sha256`, profile `jcomm-v1` |
| C4 permissions | receiver allows actions per caller; default deny |
| C5 schemas | JSON Schema 2020-12, closed objects, bounded strings/arrays, `max_bytes` |
| C6 replay | 60 s window plus a nonce cache; idempotent state changes |
| C7 transport | TLS 1.3 off-host; plaintext only on loopback, container network or SSH tunnel, with a reason |
| C8 refusals | 401/403/404/409/413/422/503 with a COMM code (COMM-401 … COMM-860), no payload echo |
| C9 failure | timeouts, bounded retries, `fail_closed` or `fail_open` with a reason |
| C10 no custom crypto | HMAC-SHA256 and the OS random source from the standard library; keys from OpenBao |
| C11 logging | caller, action, verdict; never bodies, keys or signatures |
| C12 endpoints | a receiver listens only on ports declared in `listen`, no wider than their scope; a caller calls only the URL in its declared `endpoint_env` |
| C13 analytics | verdicts, refusals (COMM codes) and latency as Analytics Contract events through the project's sender; off unless analytics is on |

Mutual TLS was the other option for C2/C3; it breaks at TLS-terminating proxies
(Cloudflare, Coolify) and in the Java plugins' setup, so identity comes from
signed requests and TLS 1.3 protects the transport ([`DESIGN.md`](DESIGN.md) D1).

## The jcomm-v1 signature profile

```text
Content-Digest:  sha-256=:<base64 sha-256 of the body>:
Signature-Input: jcomm=("@method" "@path" "@query" "content-digest");created=<unix>;nonce="<22-64 base64url>";keyid="<caller>";alg="hmac-sha256";tag="jcomm-v1"
Signature:       jcomm=:<base64 HMAC-SHA256 over the RFC 9421 signature base>:
```

`@path` and `@query` (not `@target-uri`) keep signatures valid through SSH
tunnels and reverse proxies that change the host. The fixed test vector in
[`runtime/python/tests/test_jcomm.py`](runtime/python/tests/test_jcomm.py) is
the reference for every other language.

## Using jcomm (Python)

```python
from jcomm import Receiver, Refusal, env_keys, sign_request

# caller
headers = sign_request("POST", "/mc/v1/link/start", body, key_id="msr-velocity", key=key)

# receiver (one instance per process)
receiver = Receiver.from_contract(".", env_keys())   # keys from OpenBao once provider = openbao
try:
    accepted = receiver.check(request.method, request.path_qs, request.headers, body)
except Refusal as refusal:
    return json_response(refusal.to_dict(), status=refusal.status)   # status, COMM code, reason
# accepted.caller is the only trusted identity; accepted.data matches the schema
```

Endpoint control and analytics:

```python
from jcomm import call_endpoint, call_event, check_bind

check_bind(".", host, port)                  # before listening: port in listen, scope not widened (COMM-110)
base_url = call_endpoint("MSR_BOT_URL")      # before calling: https, or http only to loopback / a container name

# analytics on (Analytics Contract): one event per checked request, nothing when observer is None
receiver = Receiver.from_contract(".", keys, observer=sender.enqueue if sender.enabled else None,
                                  project_id="mistress-raccoon")
sender.enqueue(call_event("msr-plugins", "msr-bot", "mc.access.get.v1", elapsed_ms, status=200))
```

Events carry the action, the verified caller, the verdict, the COMM code and the
time; never paths, query values, bodies, headers, signatures or keys. Refusals are
`error` events with `affected_file` `communication_contract.json`; an observer that
fails never changes the verdict.

Install: `pip install ./runtime/python` (standard library only).

Path placeholders such as `/mc/v1/access/{uuid}` match one segment
(`[A-Za-z0-9._~-]{1,128}`). Path and query parameters arrive as one string map
in `accepted.params` and must match the action's `params_schema`; an action
without one refuses any query.

## Using jcomm (Java, caller side)

Copy [`runtime/java/de/jappshome/jcomm/JcommSigner.java`](runtime/java/de/jappshome/jcomm/JcommSigner.java)
into the calling project (JDK only, no dependencies):

```java
JcommSigner signer = JcommSigner.fromBase64Url("msr-velocity", keyFromConfig);
Map<String, String> headers = signer.sign("POST", uri, bodyBytes);   // add all three to the request
```

`java JcommVectorCheck.java` in `runtime/java` checks it against the frozen vector.

## communication_contract.json

```json
{
  "schema_version": "1.0",
  "service": "msr-bot",
  "keys": {"provider": "openbao", "bao_path": "comm/msr-bot", "env_prefix": "JCOMM_KEY_"},
  "replay_window_seconds": 60,
  "listen": [{"port": 8787, "scope": "loopback"}],
  "serves": [{
    "action": "mc.link.start.v1", "method": "POST", "path": "/mc/v1/link/start",
    "schema": "contracts/communication/mc.link.start.v1.json", "params_schema": null, "max_bytes": 2048,
    "callers": ["msr-velocity", "msr-lobby"], "transport": "ssh_tunnel",
    "transport_reason": "home servers reach ZAP through a restricted SSH key", "state_changing": true
  }],
  "calls": [{"service": "analytics", "action": "events.ingest.v1", "on_down": "fail_open",
             "reason": "analytics is optional", "endpoint_env": "ANALYTICS_ENDPOINT"}],
  "exceptions": [],
  "scan_exclude": []
}
```

`listen` scopes, narrowest first: `loopback`, `container_network`, `lan`, `public`
(every scope but `loopback` needs a `reason`). An action with transport `loopback` or
`ssh_tunnel` needs a `loopback` listener, `container_network` at most a
`container_network` one. `serves[].port` is needed once `listen` has more than one port.
URLs are runtime configuration: `calls[].endpoint_env` names the variable, never the value.

Language-neutral shape: [`schemas/communication_contract.schema.json`](schemas/communication_contract.schema.json).
Projects that talk to no other J. Apps service use `{"exempt": true, "reason": "..."}`.

## Keys (OpenBao)

OpenBao is the only place a caller key is made and kept: kv `secret/comm/<receiver>`,
one field per caller id, 32 bytes from the trust VM's OS random source (base64url).
Hosts get rendered copies, root- or owner-only, never in git, never in a hand-edited `.env`.
The receiver reads them as `JCOMM_KEY_<CALLER>` (`env_keys()`); a caller gets only its own key.

```bash
scripts/comm-keys.sh ensure msr-bot msr-velocity msr-lobby msr-smp   # create what is missing
scripts/comm-keys.sh receiver-env msr-bot | ssh receiver-host 'umask 077; cat > /opt/app/comm.env'
scripts/comm-keys.sh caller-key msr-bot msr-lobby | ssh caller-host 'umask 077; { printf MSR_BOT_KEY=; cat; } > ~/.config/app/lobby.env'
scripts/comm-keys.sh rotate msr-bot msr-lobby                        # then deliver both sides again
```

The script runs on the admin PC and uses the admin token on the trust VM (`TRUST_SSH`,
default `trust-vm`). `receiver-env` and `caller-key` refuse to write to a terminal. A rotation
keeps the old key as a kv version, so a failed roll-out can go back. Hosts that reach OpenBao
themselves can render the same path at start with a read-only AppRole instead.
`env-transitional` (keys typed into `.env`) stays valid only while a project migrates.

## CLI

| Command | Does | Exit 1 when |
|---------|------|-------------|
| `detect` | languages, HTTP servers and clients, contract state | — |
| `init` | writes an empty contract with the service id | — |
| `validate` | checks the contract and every action schema | violations |
| `scan` | CM-* rules over the whole project (test files skipped) | critical/high findings |
| `gate` | changed files only (`--all` for everything) plus the contract | critical/high findings or contract problems |
| `plan` | migration steps | — |
| `preflight` | session summary, writes `.communication_contract/ACTIVE.md` | — |
| `install-skills` | skill pack and always-active block for Codex, Grok, Claude, Kimi, Antigravity, ZCode | — |

## Scan rules

| Rule | Severity | Finds |
|------|----------|-------|
| CM-AUTH-001 | high | state-changing route in a file without any caller authentication |
| CM-AUTH-003 | high | auth skipped when no credential is configured (fails open) |
| CM-ID-001 | high | caller identity read from an `X-...-Id` style header or a body field (`service`, `caller`) |
| CM-SCHEMA-001 | medium | request body read without a schema |
| CM-TLS-001 | medium | `http://` to a host that is not local |
| CM-SIG-001 | medium | service call with a static Bearer token or `X-Api-Key` header |
| CM-DRIFT-001 | high | a vendored jcomm copy (Python package or `JcommSigner.java`) differs from this runtime |
| CM-PORT-001 | high | compose file publishes a port that `listen` does not declare |
| CM-PORT-002 | high | compose file publishes a port wider than its scope (`loopback` not on `127.0.0.1`, `container_network` in `ports`) |

Code rules cover Python, JS/TS, Java, Kotlin, C#, Go and PHP. Since 0.7.0 `install-skills`
also merges a PostToolUse and a Stop hook (`python -m communication_contract.hooks_runner`):
the Stop gate checks the files edited in the turn and blocks on critical/high findings,
contract problems or jcomm drift; three blocks without a new edit let the agent stop.

Contract-level checks: CM-SIZE-001 (`max_bytes`), CM-SHARED-001 (service ids),
CM-LINK-001 (declared actions), CM-PORT-003 (served actions on a declared port),
CM-ENDPOINT-001 (`endpoint_env` per call). Inline allow, reason required:
`# communication-contract: allow CM-SIG-001 GitHub API token (third party)`.

## Roll-out

1. ✅ 0.1.0 design and decisions (signed requests; pilot MSR plugins → MSR bot).
2. ✅ 0.2.0 engine, rules, jcomm Python runtime, skills.
3. ✅ 0.3.0 path parameters, Java signer, COMM codes.
4. ✅ 0.4.0 keys in OpenBao, `comm-keys.sh`.
5. ✅ Pilot live 2026-12-17: MSR plugins sign, the MSR bot checks with jcomm, one key per plugin.
6. ✅ 0.6.0 endpoint control and analytics events.
7. ✅ 0.7.0 Phase 6 inspection: jcomm hardening, rules for more languages, drift check, hooks.
8. Every other link when its project is worked on (no legacy baseline).

## License

**MIT** (c) 2026 J. Apps — full text: repository root [`LICENSE`](../../LICENSE).

## Support & Contact

J. Apps — issues and questions via the Finja-AI-Ecosystem GitHub repository.
