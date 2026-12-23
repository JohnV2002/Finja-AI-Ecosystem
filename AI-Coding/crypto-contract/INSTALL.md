# Crypto Contract v0.9.0 — Install Guide

**Project:** J. Apps - AI-Coding Tooling
**Version:** 0.9.0

From this module, in a normal PowerShell window (agent apps may redirect their
AppData writes into a private sandbox, so Kimi would not see them):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
```

Default engines are Claude, Codex, Grok, Kimi, Antigravity and ZCode; apps that are not
installed are skipped. Pick some with `-Engines claude,codex`. The script

1. copies the engine to `%LOCALAPPDATA%\J. Apps\AI-Coding\crypto-contract`,
2. installs the CLI (`crypto-contract`, or `python -m crypto_contract`),
3. installs the skill and the always-active block (`CLAUDE.md`, Codex/Grok `AGENTS.md`,
   Antigravity plugin, Kimi skill folder). Error, GitHub and Analytics Contract install
   their own Kimi and Antigravity copies.
4. merges the crypto gate hooks (PostToolUse marks edited files, Stop blocks the turn on
   critical/high findings in them) into `~/.claude/settings.json`, `~/.codex/hooks.json` and
   `~/.grok/hooks/crypto-contract.json` and ZCode's `~/.zcode/cli/config.json`. Other hooks in those files stay.

## Activate

| Agent | What to do after installing |
|-------|-----------------------------|
| Claude Code | Start a new session; the rules sit in `~/.claude/CLAUDE.md`, the skill in `~/.claude/skills`, the hooks in `~/.claude/settings.json`. |
| Codex | Start a new task; rules in `~/.codex/AGENTS.md`. Trust changed hooks once via `/hooks`. |
| Kimi Desktop | Quit and restart the app. Kimi loads skills by description; it has no global rules file, so paste `skill-pack/crypto-contract/ALWAYS_ACTIVE.md` into Kimi's custom instructions if it should always apply. |
| Grok | Reload hooks or start a new session. |
| Antigravity | Restart the app. Each contract is a global plugin in `~/.gemini/config/plugins/<contract>/` (skill, always-on rule in `rules/AGENTS.md`). |
| ZCode | Start a new session; rules in `~/.zcode/AGENTS.md`, skill in `~/.zcode/skills`, hooks in `~/.zcode/cli/config.json`. |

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
