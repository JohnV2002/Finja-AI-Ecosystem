# 🛡️ GitHub Contract v1.5.0

*Your code goes public without taking your PC with it.*

[![Version](https://img.shields.io/badge/version-1.5.0-blue.svg)](../../README.md)
[![Python](https://img.shields.io/badge/python-3.10%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](../../LICENSE)

GitHub Contract is a **cross-project local AI-coding plugin** built for the
J. Apps workflow. It keeps every public module recognizably part of its actual
project: complete ecosystem headers, one honest module version, a proper README
and absolutely no private paths or secrets slipping into GitHub.

It runs for Codex, Claude Code and Grok through ambient lifecycle hooks, and it can also be
used directly as a CLI. The scanner checks the files; the installed skill tells
the coding agent how to fix them without flattening Finja's personality.

---

## ✨ What It Protects

- **Ecosystem headers everywhere:** Python, HTML, JavaScript, TypeScript, CSS,
  PowerShell, Batch, Shell, PHP, C/C++, YAML, TOML, SVG, Dockerfiles and more.
- **One module version:** Every source header and package manifest agrees on
  `MAJOR.FEATURES.BUGS`.
- **Per-file history:** Each file may describe its own `New in` changes while
  still sharing the module version.
- **No private machine leaks:** Absolute Windows/macOS/Linux user paths, UNC
  shares, private LAN and VPN addresses (incl. CGNAT and IPv6 ULA), LAN host
  names, provider tokens, private keys, credentials in URLs, secret assignments
  and committed `.env` files are flagged. The secret rules mirror the Crypto
  Contract's CC-KEY rules; reports mask the secret value.
- **Finja HTML is understood:** Existing `<!-- ... -->` ecosystem banners are
  first-class headers, including Finja's established author format.
- **Agent guardrails:** Session preflight and stop hooks keep the policy active
  without relying on someone remembering a prompt.

---

## 🧠 The Contract

Every commentable source file in a covered project carries:

```text
Actual project · Module · Author · Version · Description · New in
Copyright (c) J. Apps · MIT License
```

The syntax follows the file type:

| File type | Header style |
|-----------|--------------|
| Python | Module docstring (`""" ... """`) |
| HTML / SVG | HTML comment (`<!-- ... -->`) |
| Batch / CMD | `@REM` banner |
| Shell / PowerShell / YAML / TOML | `#` comment banner |
| JavaScript / TypeScript / CSS / C-family | Block or line comments |

JSON and other formats that cannot legally contain comments are not forced to
carry an invalid header. Their package version is still checked where
applicable.

---

## 🚀 Install

From the plugin folder:

```powershell
cd <repo-path>\AI-Coding\github-contract
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Or install directly through Python:

```powershell
python -m pip install -e .
python -m github_contract install-skills
```

Open a new terminal and verify it:

```powershell
github-contract --version
```

Codex users review and trust the hook once with `/hooks`, then restart Codex
Desktop and open a new task. Claude Code and Grok users start a new session.

The complete setup and update flow lives in [`INSTALL.md`](INSTALL.md).

---

## 💻 Daily Commands

```text
github-contract detect .
github-contract preflight .
github-contract gate .                      # changed files only (git); --all for everything
github-contract scan . --version 1.5.0
github-contract check-version . --version 1.5.0
```

Generate a header when a new file joins a module:

```text
github-contract header --kind html --version 1.5.0 \
  --project "Finja - Twitch Interactivity Suite" \
  --title "Finja Overlay" --module "finja-chat / overlay.html" \
  --description "OBS browser source"
```

Header kinds: `py`, `bat`, `html`, `hash` (sh, ps1, yaml, toml, properties),
`slash` (js, ts, java, kt, gradle, cs, go, rs), `dash` (sql, lua), `block` (css, c).

The scan returns findings with file, line, severity and a concrete repair hint.
It must be run from the module root so version boundaries stay meaningful.

Which files are scanned:

- Inside a git repository the file list comes from `git ls-files --cached
  --others --exclude-standard`, so `.gitignore`'d folders such as private
  downloads, editor state or local AI-tool configs are not scanned. Git is told
  to trust only that repository via `safe.directory`, which keeps NAS shares
  working without trusting every repository.
- Outside git, or when git is not available, the scanner walks the folder.
- Binary files are never read as text: known binary extensions (images, fonts,
  archives, executables, PDFs, media, databases) and any file with a NUL byte in
  its first 8 KB are skipped. The scan output says how many were skipped.

## 🧾 Rules

| Rule | Severity | Finds |
|------|----------|-------|
| `private_key_block`, `provider_token`, `oauth_password`, `bearer_literal` | critical | key material and provider tokens (AWS, GitHub, Slack, OpenAI, Anthropic, Discord, Google, GitLab, Hugging Face) |
| `url_credentials`, `hardcoded_secret`, `env_secret` | critical | `scheme://user:pass@`, `password = "…"`, `API_KEY=…` (placeholders and runtime lookups pass) |
| `env_file_committed` | critical | a `.env` that is tracked or not ignored (`.env.example` is fine) |
| `version_drift`, `manifest_version_drift`, `version_inconsistent` | critical | headers or pyproject / Cargo / package.json / Gradle versions that differ |
| `private_path`, `lan_address` | high | drive, UNC and home paths; LAN / VPN addresses |
| `missing_header`, `header_missing_version` | high | source file without the ecosystem banner or its Version |
| `invalid_config`, `invalid_scan_exclude`, `invalid_exceptions` | high | `github_contract.json` broken, or an entry without a reason |
| `lan_host` | medium | `.lan`, `.local`, `.internal`, `.home.arpa` names |
| `unreadable_file`, `large_file_skipped` | medium | files that could not be checked (never hidden) |
| `readme_missing_*` | medium / low | License heading or MIT, Support heading or contact, version in the title |

### Exceptions — always with a reason

`github_contract.json` in the module root:

```json
{
  "scan_exclude": [{"path": "vendor/**", "reason": "third-party code"}],
  "exceptions": [{"rule": "lan_address", "path": "tests/test_net.py", "reason": "classifier fixtures"}]
}
```

Inline, on the line or the comment line above it:
`# github-contract: allow lan_address fixture for the LAN classifier`.
Entries and allows without a reason are ignored (and reported).

### Gate and hooks

`gate` reports only files changed against `HEAD` plus untracked ones, so old
debt does not block new work; `scan` and `gate --all` show everything. The Stop
hook (Codex, Grok, Antigravity, ZCode) uses the same gate and blocks on **every**
critical or high finding. If the scanner itself fails, it blocks once with the
error type instead of passing silently. In Claude Code the hook checks only the
files edited in that session, each in its own module and also outside the
session folder; your own open changes never block it, and after three blocks
without a new edit it lets go. Files written by shell commands are not tracked. CI (`.github/workflows/github-contract.yml`)
runs the tests and scans this module on every change.

---

## 📁 Project Structure

| Path | Purpose |
|------|---------|
| `github_contract/` | Detection, scanning, headers, CLI and lifecycle hooks |
| `skill-pack/` | Installed skill and always-active agent policy |
| `scripts/` | Windows and Unix installers |
| `test_scanner.py`, `test_rules.py` | Regression tests for every rule, the gate and the Stop hook |
| `github_contract.json` | This module's own reasoned exclusions |

Machine-specific installation state belongs in `~/.github_contract/`, never in
the public repository.

---

## 📋 Version History

### v1.5.0

- `install-skills` also serves ZCode (Z.ai): skill in `~/.zcode/skills`, rules in `~/.zcode/AGENTS.md`, SessionStart/Stop hooks merged into `~/.zcode/cli/config.json`.
- Claude Code hooks (SessionStart, PostToolUse, Stop) merged into `~/.claude/settings.json`; the Stop gate covers the files edited in the session.
- The installers also install the command and fail when it is not the source version.

### v1.4.1

- Drive-letter and UNC rules no longer mistake string escapes for private paths, such as a newline escape right after `except Exception as e:` in a test string.

### v1.4.0

Phase 6 Contract Inspection fixes:

- Secret rules aligned with the Crypto Contract: provider tokens, every private key block, credentials in any URL scheme, unquoted `.env` secrets, committed `.env` files. Placeholders are judged by the value; a word like "example" elsewhere on the line no longer hides a secret. Snippets mask the secret.
- CGNAT / Tailscale, IPv6 ULA and link-local addresses, LAN host names.
- `github_contract.json` (`scan_exclude`, `exceptions`) and inline allows, each with a reason.
- Folders named `cache` or `gallery` are scanned again.
- Package versions in pyproject, Cargo, package.json, gradle.properties and build.gradle(.kts) take part in the version check.
- Kotlin, Gradle, properties, mjs/cjs, scss, sql, lua, gd, swift, dart, rb need headers; new header kinds `hash`, `slash`, `dash`, `block`.
- UTF-16 files are read; unreadable and oversized files are reported instead of counted as binary.
- README: real License / Support headings and the version in the title.
- `gate` (changed files); the Stop hook blocks on every critical/high finding and on scanner failure (once).
- Tests for every rule and a CI workflow.

### v1.3.0

- `install-skills` also serves Kimi Desktop (skill folder) and Antigravity (global plugin with skill, always-on rule, SessionStart/Stop hooks). Default engines: grok, codex, claude, kimi, antigravity; apps that are not installed are skipped.
- The hook runner answers Antigravity in its own format and never blocks a cancelled turn.

### v1.2.0

- Skip binary files by extension and NUL-byte check, so images and fonts no longer produce fake private-path hits.
- Respect `.gitignore` inside git repositories via `git ls-files`; fall back to a folder walk outside git.
- Read each file once for all checks.

### v1.1.1

- Validate the exact Git remote host instead of matching `github.com` substrings.
- Reject deceptive hosts, paths and query strings while retaining HTTPS, SSH and SCP-style remotes.
- Opted contract tooling out of recursive Error Contract onboarding.

### v1.1.0

- Separated the plugin's AI-Coding identity from the target project's identity.
- Added `--project` so generated headers name the real project or suite.
- Replaced the Finja-specific generator default with neutral `J. Apps Project`.

### v1.0.1

- Fixed absolute drive paths in Markdown escaping the leak scanner.
- Fixed public `/users/` API URLs being reported as private home directories.
- Added regression coverage for Finja's existing HTML banners.
- Ignored generated `.error_contract` and `.github_contract` state.
- Expanded header coverage to the source and configuration types used by Finja.
- Removed the duplicate module license and private installation path.

### v1.0.0

- Added module detection, header generation and version-unity checks.
- Added secret/private-path scanning and README validation.
- Added Codex and Grok skills, lifecycle hooks and local CLI installation.

---

## 📜 License

**MIT** © 2024–2026 J. Apps — this module uses the repository root
[`LICENSE`](../../LICENSE). No duplicate license copy is kept here.

## 🆘 Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
