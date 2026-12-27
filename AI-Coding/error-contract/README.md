# Error Contract v1.8.0

*If it can fail, it gets a real name.*

[![Version](https://img.shields.io/badge/version-1.8.0-blue.svg)](../../README.md)
[![Python](https://img.shields.io/badge/python-3.10%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](../../LICENSE)

Error Contract is a **cross-project local AI-coding plugin** built for the
J. Apps workflow. It keeps Codex, Grok and Claude from turning error paths into
a pile of `print(e)`, swallowed exceptions and mystery `999` fallbacks.

It detects the project it is working in, resolves the correct error namespace,
checks changed files and blocks new violations before an agent calls the job
finished. Finja uses `FINJA-xxx`; unrelated projects can keep their own prefix
without polluting Finja's number space.

---

## ✨ What It Does

- **Knows the project:** Resolves the right prefix, owner, parent and module from
  a dynamic registry instead of a hard-coded folder list.
- **Keeps codes unique:** A public repo-root `error_contract.json` prevents one
  `FINJA-820` from meaning three different things in core, chat and OBS.
- **Catches lazy error paths:** Finds swallowed exceptions, empty catches,
  dropped promises, raw error printing, broad catches and generic throws in
  Python, JavaScript/TypeScript, Java, Kotlin and C#.
- **Says what it did not check:** Source files in languages without rules are
  reported as `language_unchecked`, never as a clean result.
- **Guards agent edits:** Session, post-edit and stop hooks make the contract
  ambient for Claude Code, Codex, Grok, Antigravity and ZCode.
- **Defines the error event:** The only error data that may leave a process is
  `code`, `fingerprint`, `affected_file` and `line`; the Analytics Contract
  reuses it.
- **Respects existing systems:** It detects a project's own exception classes
  and extends them instead of inventing a second framework.
- **Stays private:** Machine state remains local; canonical shared namespaces
  contain only logical project paths and no machine-specific locations.

---

## 🧠 How It Fits Together

```text
agent starts in a project
        ↓
resolve project → prefix + ownership + source of truth
        ↓
agent edits code → remember changed files
        ↓
stop gate → scan only new findings against the baseline
        ↓
clean: finish     violation: block and explain
```

The package has three parts:

| Part | Job |
|------|-----|
| **CLI engine** | Detects projects, scans code, manages the registry and reserves codes. |
| **Agent skill** | Teaches Codex, Grok and Claude how to follow the contract correctly. |
| **Lifecycle hooks** | Run preflight and the baseline-aware stop gate automatically. |

This is a development guardrail, not a replacement for Finja's runtime error
inbox or dashboard.

---

## 🚀 Install

From this folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Or install through Python:

```powershell
python -m pip install -e .
python -m error_contract install-skills
```

Then open a new terminal and check the command:

```powershell
error-contract --version
```

Codex users must review and trust the installed hooks once with `/hooks`, then
restart Codex Desktop and open a new task. Grok users only need a fresh session
or a hook reload.

For the complete multi-machine setup and update flow, see
[`INSTALL.md`](INSTALL.md).

---

## 💻 Daily Commands

```text
error-contract preflight .
error-contract resolve .
error-contract slap .
error-contract gate . --force
error-contract projects
```

`gate --force` checks the files git reports as changed, or all files if there are none
(`--all-files` always, `--file PATH` for one file). The first line of the result says which.

Register a project only after its ownership and prefix are confirmed:

```text
error-contract register PATH --id PROJECT --prefix FINJA \
  --mode own_prefix|inherit_parent|module_under_parent
```

Reserve or add a dedicated code instead of teaching `999` another unrelated
meaning:

```text
error-contract propose . --band tool --message "what failed" --reserve
error-contract create . TwitchOauthInvalidError --band session \
  --message "Twitch OAuth is invalid"
```

Number ranges are data, not a hard ceiling in the engine. A repository can add
a future category at any range and immediately create codes in it:

```text
error-contract category . brand_new_things --prefix FINJA \
  --range 1400-1499 --description "Entirely new feature family"
error-contract create . CompletelyNewThingError \
  --band brand_new_things --message "The new subsystem failed"
```

---

## 🚫 Excluding Third-Party and Intentional Code

Some files must not follow the contract: minified vendor libraries, obfuscated
builds, or story text that prints to the console on purpose. List them in the
repository-root `error_contract.json`, next to the legend. Every entry needs a
reason:

```json
"scan_exclude": [
  { "path": "public/scripts/lottie-player.js", "reason": "Minified third-party LottieFiles player; replaced as a whole on update." },
  { "path": "vendor/**", "reason": "Vendored libraries, not edited here." }
]
```

- `path` is a glob relative to the project root. `*` and `?` stay inside one
  folder, `**` spans folders, and a trailing `/` means the whole folder.
- Excluded files are not scanned by `scan`, `slap`, `gate` or `baseline`.
- `scan` and `slap` always print how many files each rule excluded and its
  reason. A rule that matches nothing is flagged so stale entries get removed.
- An entry without a `reason`, or with an absolute or `../` path, is rejected:
  it is not applied, and it becomes an `invalid_scan_exclude` finding.
- `error-contract create` and other legend rewrites keep `scan_exclude`.

Own runtime code does not belong on this list. Fix it instead.

---

## 🔎 Rules

| Rule | Severity | Languages | Finds |
|------|----------|-----------|-------|
| `bare_except` | critical | Python | `except:` without re-raise |
| `swallowed_exception` | critical | Python | `except Exception: pass`, `...`, `continue`, `suppress(Exception)` |
| `empty_catch` | critical | JS/TS, Java, Kotlin, C# | `catch { }`, also with only a comment inside |
| `swallowed_promise` | high | JS/TS | `.catch(() => {})`, `.catch(() => null)` |
| `except_print` | high | Python | broad except that only prints |
| `traceback_print` | high | Python, Java, Kotlin | `traceback.print_exc()`, `e.printStackTrace()` |
| `raw_print` / `console_log` | high / medium | all | printing an error; other raw console output |
| `broad_except_unstructured` | medium | all | broad catch that neither re-raises nor passes the error on |
| `generic_raise` | medium | all | `raise RuntimeError`, `throw new Error`, `throw new RuntimeException` |
| `registry_*` | high / critical | all | numbered classes that disagree with the legend |
| `language_unchecked` | low | Go, Rust, GDScript, Lua, … | files the engine has no rules for |

One intentional catch gets an inline exception with a reason, on its line or
the line above, in any comment syntax:

```js
// error-contract: allow empty_catch localStorage is optional in private mode
try { localStorage.setItem(key, value); } catch { }
```

Without a reason the comment does not count. Numbered error classes in Java,
Kotlin, C# and JS/TS (`CODE_NUM = 100`) are checked against the legend just
like Python classes.

### Error event

Errors that leave a process (Analytics, webhooks, dashboards elsewhere) carry
exactly four fields:

| Field | Content |
|-------|---------|
| `code` | `PREFIX-123` |
| `fingerprint` | First 40 hex characters of the SHA-256 of code, module, file, function and kind, joined by a vertical bar; `env-auth-` / `env-config-` prefix for credential and settings problems |
| `affected_file` | project-relative path |
| `line` | line number |

`error_contract/event.py` is the reference implementation; a test keeps it
identical to the Analytics Contract sender. `for_dashboard()` stays local: it
holds message, context and trace.

---

## 🧩 Prefixes, Owners and Modules

| Concept | Meaning |
|---------|---------|
| **Prefix** | The brand's number space, such as `FINJA` or `AST`. |
| **Code** | A globally unique number inside one prefix. |
| **Owner** | The project or component that reserved the code. |
| **Module** | The runtime tag, for example `finja-chat` or `obs`. |
| **Class file** | Where the exception lives; it may stay module-local. |

Finja Chat can therefore use `FINJA-xxx` with `module=finja-chat`, while an
unrelated game keeps `AST-xxx`. Not every exception class has to move into
Finja core.

---

## 📁 Project Structure

| Path | Purpose |
|------|---------|
| `error_contract/` | Python engine and CLI |
| `skill-pack/` | Skills and standing rules installed for coding agents |
| `hooks/` | Codex and Grok lifecycle hook definitions |
| `<repo>/error_contract.json` | Public legend containing every namespace, owner and code |
| `examples/` | Safe demo projects for onboarding and scaffolding |
| `scripts/` | Windows and Unix installers |
| [`ERROR_CONTRACT.md`](ERROR_CONTRACT.md) | Short standing rules for humans and agents |
| [`AMBIENT.md`](AMBIENT.md) | Hook architecture, capabilities and limitations |

Project-local `.error_contract/` contains regenerated preflight state. Its
`baseline.json` stores fingerprints of existing scanner findings so only new
debt blocks completion. The fingerprints do not depend on line numbers, so
editing above old debt does not make it new. The folder is not a registry and must remain ignored.
The user-level `~/.error_contract/` contains project registration and legacy
fallback ledgers; neither location belongs in a public commit.

Contract tooling can explicitly opt out of recursive Error Contract onboarding
with `[tool.error-contract] exempt = true` in `pyproject.toml`. Exempt projects
do not receive an error namespace, local state folder or automatic stop gate.

---

## 📋 Version History

### v1.8.0

- The Stop gate checks every edited file in the project it lies in, with that project's baseline and prefix, wherever the session sits. The block message names each project and its folder. Before, edits outside the session folder were never checked.
- A clean project settles only its own edits; the session stays dirty for the others.
- A missing baseline is seeded by the gate without the session's edits; the Stop hook no longer runs a preflight that absorbed them.
- Edits by `NotebookEdit`, Antigravity (`write_to_file`, `replace_file_content`) and MCP tools with a file path are recorded; before, they were lost.
- An MCP tool that only sounds like an edit and names no file no longer triggers a check of all files. A real edit tool without its path still does.

### v1.7.1

- The Stop gate matches edited files whether the project is spelled as a mapped drive, as its UNC share or through a link. Before, old findings of the whole repository counted as new.
- Edits that all belong to other projects skip the gate (`no_edits_in_this_project`) instead of checking every file; the session stays dirty for the project they belong to.
- Relative paths from hooks are stored with the project they were made in.
- `error-contract gate . --force` ignores the stored session: it checks git's changes, or all files if git reports none, and leaves the session state alone. Every gate result names what was checked.

### v1.7.0

- `install-skills` also serves ZCode (Z.ai): skill in `~/.zcode/skills`, rules in `~/.zcode/AGENTS.md`, SessionStart/PostToolUse/Stop hooks merged into `~/.zcode/cli/config.json`.
- The hook runner reads ZCode's `ApplyPatch` payload.

### v1.6.1

- Codex `hooks.json` is always merged on reinstall, so handlers of other contracts (Crypto Contract 0.8.0) stay.

### v1.6.0

- Rules for Java, Kotlin and C#; one-line `except: pass` / `except Exception: pass`, exception tuples, `contextlib.suppress(Exception)`, empty and comment-only catches, `catch { }`, dropped promises and generic throws are found.
- Languages without rules are reported as `language_unchecked` instead of passing as clean.
- Inline exceptions with a reason: `error-contract: allow <rule> <reason>`.
- Numbered error classes in Java, Kotlin, C# and JS/TS are checked against the legend.
- Baseline keys no longer depend on line numbers; 1.5.0 baselines migrate automatically. A baseline seeded late never absorbs the session's own findings; edited files are matched exactly.
- Claude Code hooks (SessionStart, PostToolUse, Stop) merged into `~/.claude/settings.json`.
- The Stop gate blocks once when it crashes; the loop guard resets on every new edit. Fixed a gate crash for projects without a registry entry.
- Error event 1.0 (`error_contract/event.py`), kept identical to the Analytics sender by a test.
- Reports and `--json` are always UTF-8; skip folders count only inside the project.
- One test per rule and language, and a CI workflow.

### v1.5.0

- `install-skills` also serves Kimi Desktop (skill folder) and Antigravity (global plugin `~/.gemini/config/plugins/error-contract`: skill, always-on rule, SessionStart/PostToolUse/Stop hooks). Default engines: grok, codex, claude, kimi, antigravity; apps that are not installed are skipped.
- The hook runner understands Antigravity payloads (`conversationId`, `toolCall`) and answers in its format (`injectSteps`, Stop `decision: continue`).

### v1.4.0

- Added `scan_exclude` in the root `error_contract.json`: per-project exclusions that each need a reason.
- `scan`, `slap`, `gate` and the preflight brief report what was excluded and why; stale rules are flagged.
- Entries without a reason are rejected and reported as `invalid_scan_exclude` findings.
- Legend rewrites by the ledger keep `scan_exclude` and other project keys.

### v1.3.2

- Added an explicit, project-local exemption for contract tooling.
- Made resolve, preflight and the automatic gate skip exempt projects cleanly.
- Prevented Error Contract and GitHub Contract from recursively onboarding one another.

### v1.3.1

- Stopped generating repetitive `ERROR_CONTRACT.md` files in every submodule.
- Defined the root JSON legend as mandatory and Markdown guidance as optional.

### v1.3.0

- Made numeric categories dynamic and owned by each namespace in the root legend.
- Added `error-contract category` for future ranges such as `1400-1499`.
- Removed the engine-level numeric ceiling for project-defined categories.

### v1.2.0

- Moved the canonical code legend to public `<repository-root>/error_contract.json`.
- Added multi-namespace legends so monorepos can document FINJA, MILK, AST and others together.
- Made scaffolding create and maintain the public root legend automatically.
- Renamed local implementation indexes to `contracts/error_contract.module.json`.

### v1.1.0

- Added a canonical namespace registry as the shared code Grundbuch.
- Replaced copied per-module taxonomies with small local implementation manifests.
- Added atomic `error-contract create` for registry reservation plus local class creation.
- Removed absolute paths from generated manifests, baselines and preflight briefs.
- Made local AGENTS/CLAUDE pointer files opt-in.

### v1.0.0

- Added cross-project detection, resolution, scanning and scaffolding.
- Added dynamic project ownership and parent inheritance.
- Added the prefix-wide code ledger with module-local exception support.
- Added Codex and Grok lifecycle hooks with a baseline-aware stop gate.
- Added agent skill installation and a local PATH wrapper.

---

## 📜 License

**MIT** © 2024–2026 J. Apps — this module uses the repository root
[`LICENSE`](../../LICENSE). No second license copy is kept here.

## 🆘 Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
