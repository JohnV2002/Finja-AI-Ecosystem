# Communication Contract v0.8.0 — Install Guide

**Project:** J. Apps - AI-Coding Tooling
**Version:** 0.8.0

From this module, in a normal PowerShell window (agent apps may redirect their
AppData writes into a private sandbox):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Default engines are Claude, Codex, Grok, Kimi, Antigravity and ZCode; apps that are not
installed are skipped. Pick some with `-Engines claude,codex`. The script

1. copies the engine to `%LOCALAPPDATA%\J. Apps\AI-Coding\communication-contract`,
2. installs the CLI (`communication-contract`, or `python -m communication_contract`),
3. installs the skill and the always-active block (`CLAUDE.md`, Codex `AGENTS.md`),
4. merges the communication gate hooks into `~/.claude/settings.json`, `~/.codex/hooks.json`,
   `~/.grok/hooks/communication-contract.json` and ZCode's `~/.zcode/cli/config.json` (other hooks in those files stay).

## Activate

| Agent | What to do after installing |
|-------|-----------------------------|
| Claude Code | Start a new session; rules in `~/.claude/CLAUDE.md`, skill in `~/.claude/skills`. |
| Codex | Start a new task; rules in `~/.codex/AGENTS.md`. |
| Kimi Desktop | Restart the app; paste `skill-pack/communication-contract/ALWAYS_ACTIVE.md` into Kimi's custom instructions if it should always apply. |
| Grok | Reload hooks or start a new session. |
| Antigravity | Restart the app. Each contract is a global plugin in `~/.gemini/config/plugins/<contract>/` (skill, always-on rule in `rules/AGENTS.md`). |
| ZCode | Start a new session; rules in `~/.zcode/AGENTS.md`, skill in `~/.zcode/skills`, hooks in `~/.zcode/cli/config.json`. |

Re-run the script after every update; it replaces the skill copies and updates
the marked block in place.

## Runtime library

Projects install `jcomm` themselves (standard library only):

```powershell
python -m pip install -e .\runtime\python
```

## Verify

```powershell
python -m unittest discover -s tests
cd runtime\python; python -m unittest discover -s tests
```

## License

**MIT** (c) 2026 J. Apps — full text: repository root [`LICENSE`](../../LICENSE).

## Support & Contact

J. Apps — issues and questions via the Finja-AI-Ecosystem GitHub repository.
