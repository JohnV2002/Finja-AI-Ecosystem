# 📊 Analytics Contract v1.4.0

*Observe every project. Depend on nothing.*

[![Version](https://img.shields.io/badge/version-1.4.0-blue.svg)](../../README.md)
[![Python](https://img.shields.io/badge/python-3.10%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](../../LICENSE)

Analytics Contract is the language-neutral analytics foundation for J. Apps
projects. It recognizes the project, its Error Contract inbox, its runtimes and
the measurements that are actually useful. It then gives Codex, Grok and Claude
one stable contract for adding analytics while code is built or migrated.

Analytics is **off by default**. A project must start and work normally when no
collector exists, its endpoint is unavailable, or analytics remains disabled.

## Foundation

```text
project detection
        ↓
Error Contract / inbox detection
        ↓
analytics_contract.json (enabled=false)
        ↓
project-specific metric plan
        ↓
language-native instrumentation using one shared event envelope
        ↓
optional collector and future AI adapter
```

There is no legacy debt baseline. The contract is the target state: existing
projects receive a migration plan, while new and substantially changed runtime
code receives relevant instrumentation immediately.

## What It Detects

- Programming languages and project identity
- Error Contract and Error Inbox integration
- Docker/container workloads and CPU, memory, restart needs
- Web/API traffic and loading times
- Render loops, FPS and frame duration
- Workers, jobs and queue depth
- Database operation outcomes and duration
- AI/model request outcomes and latency

It does not instrument every function. It selects meaningful user, API, job,
pipeline, external-service and rendering boundaries.

## Safe Runtime Contract

- `analytics.enabled` defaults to `false`.
- Disabled means no endpoint discovery, queue, timer, worker or network activity.
- The endpoint defaults to the `ANALYTICS_ENDPOINT` environment variable.
- Transport failures never enter the business path or recursively create Error
  Contract events.
- Queues are bounded and requests use short timeouts.
- Error analytics reuse the existing structured error event instead of counting
  failures twice.
- Error payloads may include code, privacy-safe fingerprint, project-relative
  affected file and line. Retries reuse `event_id`; new occurrences do not.
- Producers validate before enqueueing; collectors repeat validation before storage.
- Tags use a fixed reviewed allowlist and extensions are bounded `x_` fields.
- Source, stack traces, absolute paths, secrets, prompts, personal data and raw
  SQL are excluded by default.

## Who May Write (v1.4.0)

Every batch is signed with **jcomm** (Communication Contract: RFC 9421,
HMAC-SHA256). Each project has its own key for the collector, kept in OpenBao
(`comm/analytics-collector`) and handed to the project at runtime as
`ANALYTICS_KEY` (base64url, at least 32 bytes). The key id is the project id from
`analytics_contract.json`; the collector stores a batch only when every event
names the project that signed it. The old shared bearer token
(`auth_token_env`) is gone: `validate` and `gate` report it.

- Off-host endpoints must use `https://`. Plain `http://` is accepted only for
  loopback or a single-label container name on the same Docker network.
  `ANALYTICS_CA_FILE` names the J. Apps CA when the collector's certificate
  comes from the internal PKI.
- The sender survives every delivery problem: transport errors, broken
  responses and surprises in its own worker thread are reported once through
  `on_failure` and retried with the same `event_id`.
- **One rule:** the engine's `validate-event`, every generated sender and the
  collector decide each event the same way (the engine runs the template's
  validator; the collector's tests compare model and sender case by case).

## Stable API 1.0

The fixed protocol lives in:

- [`schemas/event.schema.json`](schemas/event.schema.json) — event envelope
- [`schemas/contract.schema.json`](schemas/contract.schema.json) — project config
- [`schemas/api.openapi.yaml`](schemas/api.openapi.yaml) — ingestion and query API

Projects send batches to `POST /v1/events`. A later adapter uses
`POST /v1/query` to investigate time series and related structured errors. Human
questions are translated by the adapter; they are not baked into the transport.

## CLI

```powershell
analytics-contract detect .
analytics-contract init .
analytics-contract plan .
analytics-contract validate .
analytics-contract gate .        # contract rules + sender drift; exit 1 on problems
```

`gate` also finds every copied sender in the project (any file defining
`AnalyticsSender`) and fails when it differs from this version's template:
regenerate it with `analytics-contract sender --force` instead of editing it.

`init` creates `analytics_contract.json` without overwriting an existing human
configuration unless `--force` is explicitly passed.

## Flare Onboarding (v1.1.0)

New contracts carry a `flare` block: the signal-gateway rules (repeated errors,
CPU/RAM thresholds, `env-` fingerprints that need a person), the apply mode
(`host_agent`, `self_install`, `analysis_only`) and the words on the repair card.
Flare's `scripts/onboard_project.py` turns it into the project's Flare profile.

`analytics-contract sender --lang python --project-name "My App" --version 1.0.0`
writes the canonical, dependency-free sender into the project (`analytics_sender.py`
by default): off until `ANALYTICS_ENABLED` is set, validated and bounded,
only code/fingerprint/project-relative file/line per error, CPU and RAM from
`/proc/self`, lifecycle events. Hook it up with `record_dashboard_error(dict)`,
`record_exception(exc)` or `AnalyticsLogHandler`, then call `start()` at boot.
Other languages get a template when their first project is onboarded.

## Install

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

See [`INSTALL.md`](INSTALL.md) for Codex, Grok and Claude setup.

## Project Structure

| Path | Purpose |
|---|---|
| `analytics_contract/` | Detection, config, event validation and CLI |
| `schemas/` | Stable public config, event and API schemas |
| `skill-pack/` | Agent rules for automatic planning and instrumentation |
| `scripts/` | Windows and Unix installation |
| `test_analytics_contract.py` | Cross-language and safety regressions |
| `test_sender_and_flare.py` | Sender (jcomm signing, TLS rule, worker), drift, gate, Flare block |

## Version History

### v1.4.0

- `install-skills` also serves ZCode (Z.ai): skill in `~/.zcode/skills` and rules in `~/.zcode/AGENTS.md`.

### v1.3.0

- Senders sign with jcomm, one key per project (`ANALYTICS_KEY`); the shared
  bearer token is gone. Off-host endpoints need `https://` (`ANALYTICS_CA_FILE`
  for the internal CA).
- The sender's worker survives broken responses (`http.client.HTTPException`)
  and any surprise in its loop.
- One validator: the engine uses the template's rules (module, unit, timestamps,
  numbers, extensions, `line ≥ 1`, `affected_file` ≤ 512) exactly like the
  collector.
- `analytics-contract gate`: contract rules plus drift of copied senders.
- CI workflow `.github/workflows/analytics-contract.yml`.

### v1.2.0

- `install-skills --engines`: Codex, Grok, Claude, Kimi Desktop and Antigravity (global plugin with skill and always-on rule); apps that are not installed are skipped.

### v1.1.0

- `flare` block in new contracts (validated against Flare's profile limits).
- `analytics-contract sender --lang python`: canonical sender template.

### v1.0.1

- Defined testable zero-work behavior while analytics is disabled or offline.
- Separated delivery idempotency (`event_id`) from error grouping (`fingerprint`).
- Added bounded tag and extension validation at producer and collector boundaries.
- Separated Contract SemVer from event schema and collector API versions.
- Added mandatory acceptance requirements for future language-native adapters.

### v1.0.0

- Added language-neutral project and Error Inbox detection.
- Added disabled-by-default, fail-silent project configuration.
- Added metric planning for Docker, web, rendering, jobs, databases and models.
- Added stable ingestion/query API and privacy-safe error linkage.
- Added Codex, Grok and Claude skills for migration and new-code instrumentation.

## License

**MIT** © 2024–2026 J. Apps — full text: repository root
[`LICENSE`](../../LICENSE). No duplicate license copy is kept here.

## Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)

