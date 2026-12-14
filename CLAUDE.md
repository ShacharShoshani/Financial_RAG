@AGENTS.md

## Claude Code notes

- Safety hooks in `.claude/hooks/` are registered in `.claude/settings.json`. A hook block (exit 2) is final: report it to the user instead of rephrasing the command to get around it.
- Personal permission overrides go in `.claude/settings.local.json` (gitignored). The user edits it, not you.
