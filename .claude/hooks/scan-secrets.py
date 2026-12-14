#!/usr/bin/env python3
"""PreToolUse hook for Edit|Write: refuse to write high-confidence secrets into files.

Reads the hook payload from stdin and scans tool_input.content (Write) or
tool_input.new_string (Edit; also each edit of a MultiEdit). The reason on stderr
names the kind of secret and the line, never the value.
Exit 0 allows; exit 2 blocks. Fails closed on an unreadable payload.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys

# Specific token formats: blocked in every file.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY( BLOCK)?-----")),
    ("AWS access key ID", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b")),
    ("GitHub fine-grained token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI-style API key", re.compile(r"\bsk-(proj-|svcacct-)?[A-Za-z0-9_-]{20,}")),
    ("Google/Gemini API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
]

# Hard-coded credentials assigned to a secret-sounding name.
SECRET_NAME = r"(?:api[_-]?key|apikey|secret|token|passw(?:or)?d|pwd|auth|bearer|credential|private[_-]?key)"
ASSIGNMENTS = [
    # apiKey = "....", "client_secret": "...."
    re.compile(rf"(?i){SECRET_NAME}[\w-]*[\"']?\s*[:=]\s*[\"']([^\"'\s]{{20,}})[\"']"),
    # GEMINI_API_KEY=.... (env / yaml style, unquoted)
    re.compile(rf"(?im)^\s*(?:export\s+)?[A-Z0-9_]*{SECRET_NAME}[A-Z0-9_]*\s*[=:]\s*([^\s\"'#]{{20,}})\s*$"),
    # Authorization: Bearer ....
    re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/-]{24,}=*)"),
]

PLACEHOLDER = re.compile(
    r"(?i)(your|example|placeholder|changeme|change_me|dummy|sample|fake|test|redacted|xxxx|\.\.\.|<|>|\$\{|\$\(|"
    r"process\.env|os\.environ|getenv|import\.meta)"
)
TEMPLATE_FILES = {".env.example", ".env.template", ".env.sample"}


def block(reason: str) -> None:
    print(f"Blocked by .claude/hooks/scan-secrets: {reason}", file=sys.stderr)
    sys.exit(2)


def entropy(s: str) -> float:
    counts = {c: s.count(c) for c in set(s)}
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


def looks_like_placeholder(value: str) -> bool:
    return bool(PLACEHOLDER.search(value)) or len(set(value)) <= 4


def line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def scan(text: str, template_file: bool) -> str | None:
    for label, pattern in PATTERNS:
        for m in pattern.finditer(text):
            if label != "private key block" and looks_like_placeholder(m.group(0)):
                continue
            return f"{label} on line {line_of(text, m.start())}"
    if template_file:
        return None  # .env.example holds placeholders by design
    for pattern in ASSIGNMENTS:
        for m in pattern.finditer(text):
            value = m.group(1)
            if looks_like_placeholder(value):
                continue
            if entropy(value) >= 3.5 and re.search(r"[A-Za-z]", value) and re.search(r"\d", value):
                return f"hard-coded high-entropy credential on line {line_of(text, m.start())}"
    return None


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        tool_input = payload.get("tool_input", {}) or {}
    except Exception:
        block("could not parse the hook payload (failing closed).")
        return

    chunks = [tool_input.get("content"), tool_input.get("new_string"), tool_input.get("new_source")]
    chunks += [e.get("new_string") for e in tool_input.get("edits", []) or [] if isinstance(e, dict)]
    name = os.path.basename(tool_input.get("file_path", "") or "")
    template_file = name in TEMPLATE_FILES

    for text in chunks:
        if isinstance(text, str) and text:
            finding = scan(text, template_file)
            if finding:
                block(
                    f"possible {finding} in {name or 'the file'}. "
                    "Load secrets from environment variables (.env, gitignored) instead of writing them to files."
                )
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        block(f"internal hook error ({type(exc).__name__}); failing closed.")
