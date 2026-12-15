# Crypto Contract v0.6.0 — Install Guide

**Project:** J. Apps - AI-Coding Tooling
**Version:** 0.6.0

From this module, in a normal PowerShell window (agent apps may redirect their
AppData writes into a private sandbox, so Kimi would not see them):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Default engines are Claude, Codex and Kimi; add Grok with
`-Engines claude,codex,kimi,grok`. The script

1. copies the engine to `%LOCALAPPDATA%\J. Apps\AI-Coding\crypto-contract`,
2. installs the CLI (`crypto-contract`, or `python -m crypto_contract`),
3. installs the skill and the always-active block (`CLAUDE.md`, Codex `AGENTS.md`),
4. copies the Crypto, Error and GitHub Contract skills into Kimi Desktop.

## Activate

| Agent | What to do after installing |
|-------|-----------------------------|
| Claude Code | Start a new session; the rules sit in `~/.claude/CLAUDE.md`, the skill in `~/.claude/skills`. |
| Codex | Start a new task; rules in `~/.codex/AGENTS.md`. Trust changed hooks once via `/hooks`. |
| Kimi Desktop | Quit and restart the app. Kimi loads skills by description; it has no global rules file, so paste `skill-pack/crypto-contract/ALWAYS_ACTIVE.md` into Kimi's custom instructions if it should always apply. |
| Grok | Reload hooks or start a new session. |

Re-run the script after every update of the contract; it overwrites the old
skill copies and updates the marked block in place.

## Runtime library

Projects install `jcrypto` themselves:

```powershell
python -m pip install -e .\runtime\python
```

## Verify

```powershell
python -m unittest discover -s tests
cd runtime\python; python -m unittest discover -s tests
crypto-contract gate . --all
```

## License

**MIT** © 2026 J. Apps — full text: repository root
[`LICENSE`](../../LICENSE).

## Support & Contact

- **Email:** contact@jappshome.de
- **Website:** [jappshome.de](https://jappshome.de)
- **Support:** [Buy Me a Coffee](https://buymeacoffee.com/J.Apps)
