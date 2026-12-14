#!/usr/bin/env python3
"""PreToolUse hook for Read|Edit|Write: keep the agent away from secrets and its own guardrails.

Reads the hook payload from stdin and inspects tool_input.file_path.
- Blocks any access to .env / .env.* (except .env.example, .env.template, .env.sample),
  *.pem, *.key, id_rsa* (and other SSH private keys), secrets/** and .git/**.
- Blocks Edit/Write (Read is allowed) on .claude/settings.json, .claude/settings.local.json
  and .claude/hooks/**, so the agent can't switch off its own hooks.
Exit 0 allows; exit 2 blocks with the reason on stderr. Fails closed on an unreadable payload.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import PurePosixPath

ENV_ALLOWED = {".env.example", ".env.template", ".env.sample"}
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}


def block(reason: str) -> None:
    print(f"Blocked by .claude/hooks/protect-sensitive-files: {reason}", file=sys.stderr)
    sys.exit(2)


def resolve(path: str, cwd: str) -> str:
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.join(cwd, path)
    # realpath also resolves symlinks, so a link to .env is caught too.
    return os.path.realpath(path)


def secret_reason(path: str) -> str | None:
    p = PurePosixPath(path)
    name = p.name
    if name == ".env" or (name.startswith(".env.") and name not in ENV_ALLOWED):
        return "environment files hold real secrets; use the matching .env.example instead"
    if name.endswith(".pem") or name.endswith(".key"):
        return "private key/certificate files are off limits"
    if re.match(r"id_(rsa|dsa|ecdsa|ed25519)", name) and not name.endswith(".pub"):
        return "SSH private keys are off limits"
    if "secrets" in p.parts[:-1]:
        return "files under secrets/ are off limits"
    if ".git" in p.parts[:-1] or name == ".git":
        return "the .git directory must only be changed through git commands"
    return None


def guardrail_reason(path: str, project_dir: str) -> str | None:
    try:
        rel = PurePosixPath(os.path.relpath(path, project_dir))
    except ValueError:
        return None
    if rel.parts[:1] != (".claude",):
        return None
    if rel.as_posix() in {".claude/settings.json", ".claude/settings.local.json"}:
        return "Claude Code settings are guardrails; ask the user to change them"
    if rel.parts[:2] == (".claude", "hooks"):
        return "hook scripts are guardrails; ask the user to change them"
    return None


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        tool = payload.get("tool_name", "")
        tool_input = payload.get("tool_input", {}) or {}
        raw = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        cwd = payload.get("cwd") or os.getcwd()
    except Exception:
        block("could not parse the hook payload (failing closed).")
        return
    if not raw:
        sys.exit(0)

    project_dir = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    path = resolve(raw, cwd)

    reason = secret_reason(path)
    if reason:
        block(f"{tool} on {os.path.basename(path)}: {reason}.")
    if tool in WRITE_TOOLS:
        reason = guardrail_reason(path, project_dir)
        if reason:
            block(f"{tool} on {os.path.relpath(path, project_dir)}: {reason}.")
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        block(f"internal hook error ({type(exc).__name__}); failing closed.")
