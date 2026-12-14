#!/usr/bin/env python3
"""PostToolUse hook for Edit|Write: format the file that was just changed.

No formatter is configured in this repository yet (no Ruff/Black config in
core/ingestion_worker/pyproject.toml, no Prettier/Biome in core/web_app), so this
hook is a no-op. To wire one in, add the tool to the project first, then map file
extensions to a command in FORMATTERS below. Each command receives the absolute
file path as its last argument and runs from the given directory, for example:

    FORMATTERS = {
        # after `uv add --dev ruff` in core/ingestion_worker:
        (".py",): ("core/ingestion_worker", ["uv", "run", "ruff", "format"]),
        # after `npm install -D prettier` in core/web_app:
        (".ts", ".tsx", ".css", ".json", ".html"): ("core/web_app", ["npx", "--no-install", "prettier", "--write"]),
    }

Formatting failures never block: this hook always exits 0 and only reports problems on stderr.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

FORMATTERS = {
    (".py",): ("core/ingestion_worker", ["uv", "run", "ruff", "format"]),
    (".ts", ".tsx", ".css", ".json", ".html"): ("core/web_app", ["npx", "--no-install", "prettier", "--write"]),
}


def main() -> None:
    if not FORMATTERS:
        return
    try:
        payload = json.load(sys.stdin)
        file_path = (payload.get("tool_input", {}) or {}).get("file_path", "")
    except Exception:
        return
    if not file_path or not os.path.isfile(file_path):
        return

    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
    for extensions, (workdir, command) in FORMATTERS.items():
        if file_path.endswith(extensions):
            try:
                subprocess.run(
                    [*command, os.path.abspath(file_path)],
                    cwd=os.path.join(project_dir, workdir),
                    capture_output=True,
                    timeout=25,
                    check=True,
                )
            except Exception as exc:
                print(f"post-edit-format: {command[0]} failed on {os.path.basename(file_path)}: {exc}", file=sys.stderr)
            return


if __name__ == "__main__":
    main()
    sys.exit(0)
