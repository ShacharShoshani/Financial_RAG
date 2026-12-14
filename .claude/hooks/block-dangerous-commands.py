#!/usr/bin/env python3
"""PreToolUse hook for Bash: block destructive or secret-leaking shell commands.

Reads the hook payload from stdin and inspects tool_input.command.
Exit 0 allows the command; exit 2 blocks it, with the reason on stderr.
Fails closed: a payload that can't be read is blocked.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys

# Commands that may wrap the real command: `sudo rm ...`, `env X=1 git ...`.
WRAPPERS = {"sudo", "env", "command", "nohup", "time", "nice", "xargs", "exec", "builtin"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
OPERATORS = {";", "&&", "||", "|", "&", "(", ")", "|&", ";;", "\n"}

RM_DANGEROUS_TARGETS = {
    "/", "/*", "~", "~/", "~/*", "$HOME", "$HOME/", "$HOME/*", "${HOME}", "${HOME}/", "${HOME}/*",
    ".", "./", "./*", "..", "../", "../*", "*",
}

# Commands that print, copy or send a file's contents.
READERS = {
    "cat", "less", "more", "head", "tail", "grep", "egrep", "fgrep", "rg", "ag", "bat", "nl",
    "strings", "xxd", "hexdump", "od", "base64", "awk", "sed", "sort", "uniq", "cut", "tac",
    "diff", "vim", "vi", "nano", "view", "open", "curl", "wget", "nc", "ncat", "openssl",
}
# Copy-like commands: only their source arguments (all but the last) are checked,
# so `cp .env.example .env` stays allowed.
COPIERS = {"cp", "mv", "scp", "rsync", "ln", "tar", "zip"}

ENV_ALLOWED = {".env.example", ".env.template", ".env.sample"}

RCE_PATTERNS = [
    # curl ... | sh, wget -qO- ... | sudo bash
    re.compile(r"\b(curl|wget)\b[^|;&]*\|\s*(sudo\s+(-\S+\s+)*)?(env\s+)?(ba|z|da|k|fi)?sh\b"),
    # sh <(curl ...), bash -c "$(curl ...)", eval "$(wget ...)"
    re.compile(r"\b((ba|z|da|k)?sh|eval|source|\.)\s+(-c\s+)?[\"']?(<\(|\$\(|`)\s*(curl|wget)\b"),
]


def block(reason: str) -> None:
    print(f"Blocked by .claude/hooks/block-dangerous-commands: {reason}", file=sys.stderr)
    sys.exit(2)


def tokenize(command: str) -> list[str]:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""  # be conservative: don't let a `#` hide anything
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: fall back to a rough split
        return re.findall(r"[;&|()<>]+|[^\s;&|()<>]+", command)


def segments(tokens: list[str]) -> list[list[str]]:
    """Split tokens into simple commands at shell operators."""
    result: list[list[str]] = [[]]
    for tok in tokens:
        if tok in OPERATORS or re.fullmatch(r"[;&|()]+", tok):
            result.append([])
        else:
            result[-1].append(tok)
    return [s for s in result if s]


def strip_prefix(seg: list[str]) -> list[str]:
    """Drop wrappers and VAR=value assignments in front of the real command."""
    i = 0
    while i < len(seg):
        tok = seg[i].lstrip("`$")
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", tok):
            i += 1
        elif tok in WRAPPERS:
            i += 1
            while i < len(seg) and seg[i].startswith("-"):  # wrapper flags, e.g. sudo -E
                i += 1
        else:
            break
    out = seg[i:]
    if out:
        out = [out[0].lstrip("`$")] + out[1:]
    return out


def short_flags(args: list[str]) -> set[str]:
    flags: set[str] = set()
    for a in args:
        if a.startswith("-") and not a.startswith("--"):
            flags.update(a[1:])
    return flags


def is_sensitive_path(arg: str) -> bool:
    # Handle `--data-binary @.env` and `file=@.env` style arguments too.
    arg = arg.split("=")[-1].lstrip("@")
    name = os.path.basename(arg.rstrip("/"))
    if name == ".env" or (name.startswith(".env.") and name not in ENV_ALLOWED):
        return True
    if name.endswith((".pem", ".key")):
        return True
    if re.match(r"id_(rsa|dsa|ecdsa|ed25519)", name) and not name.endswith(".pub"):
        return True
    parts = arg.split("/")
    return "secrets" in parts[:-1] or (arg.endswith("/") and parts[-2:-1] == ["secrets"])


def check_rm(args: list[str]) -> None:
    flags = short_flags(args)
    recursive = "r" in flags or "R" in flags or "--recursive" in args
    force = "f" in flags or "--force" in args
    if not (recursive and force):
        return
    targets = [a for a in args if not a.startswith("-")]
    for t in targets:
        if t in RM_DANGEROUS_TARGETS or re.fullmatch(r"/+\*?", t):
            block(f"`rm -rf` on a top-level or home/project path ({t}). Delete specific paths instead.")


def check_git(args: list[str]) -> None:
    # Skip git's global options to find the subcommand: git -C dir -c k=v push ...
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace"} else 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1 :]
    flags = short_flags(rest)

    if sub == "push":
        lease = any(a.startswith("--force-with-lease") for a in rest)
        hard_force = "--force" in rest or "f" in flags
        plus_refspec = any(a.startswith("+") for a in rest)
        to_protected = any(
            re.fullmatch(r"(\+)?([^:]*:)?(refs/heads/)?(main|master)", a) for a in rest if not a.startswith("-")
        )
        if (hard_force or plus_refspec or lease) and to_protected:
            block("force push to main/master is never allowed.")
        if (hard_force or plus_refspec) and not lease:
            block("force push without --force-with-lease. Ask the user, and use --force-with-lease.")
        if "--mirror" in rest:
            block("`git push --mirror` can overwrite or delete remote branches. Ask the user first.")
    elif sub == "reset" and "--hard" in rest:
        block("`git reset --hard` discards uncommitted work. Ask the user first (or use `git stash`).")
    elif sub == "clean" and ("f" in flags or "--force" in rest) and ({"d", "x", "X"} & flags):
        block("`git clean -fd`/`-fdx` permanently deletes untracked files. Ask the user first.")
    elif sub == "checkout" and "--" in rest and rest[rest.index("--") + 1 :][:1] in (["."], ["./"], [":/"]):
        block("`git checkout -- .` discards all uncommitted changes. Ask the user first.")
    elif sub == "checkout" and rest in (["."], ["./"]):
        block("`git checkout .` discards all uncommitted changes. Ask the user first.")


def check_segment(seg: list[str], depth: int) -> None:
    seg = strip_prefix(seg)
    if not seg:
        return
    cmd, args = os.path.basename(seg[0]), seg[1:]

    if cmd == "rm":
        check_rm(args)
    elif cmd == "git":
        check_git(args)
    elif cmd == "mkfs" or cmd.startswith("mkfs."):
        block("`mkfs` formats a filesystem.")
    elif cmd == "dd" and any(re.match(r"of=/dev/", a) for a in args):
        block("`dd` writing to a device can destroy a disk.")
    elif cmd == "chmod":
        recursive = "R" in short_flags(args) or "--recursive" in args
        if recursive and any(a in {"777", "0777", "a+rwx", "ugo+rwx"} for a in args):
            block("`chmod -R 777` makes everything world-writable.")

    if cmd in READERS and any(is_sensitive_path(a) for a in args if not a.startswith("-")):
        block(f"`{cmd}` on a secrets file (.env, *.pem, *.key, id_rsa, secrets/). Use .env.example instead.")
    if cmd in COPIERS:
        sources = [a for a in args if not a.startswith("-")][:-1]
        if any(is_sensitive_path(a) for a in sources):
            block(f"`{cmd}` of a secrets file (.env, *.pem, *.key, id_rsa, secrets/).")

    # Recurse into `bash -c "..."` and `eval "..."`.
    if depth < 3:
        inner = None
        if cmd in SHELLS and "-c" in args:
            idx = args.index("-c")
            inner = args[idx + 1] if idx + 1 < len(args) else None
        elif cmd == "eval":
            inner = " ".join(args)
        if inner:
            check_command(inner, depth + 1)


def check_command(command: str, depth: int = 0) -> None:
    for pattern in RCE_PATTERNS:
        if pattern.search(command):
            block("piping downloaded content into a shell runs remote code. Download, inspect, then run.")
    tokens = tokenize(command)
    # Input redirection from a secrets file: `wc < .env`.
    for i, tok in enumerate(tokens[:-1]):
        if tok == "<" and is_sensitive_path(tokens[i + 1]):
            block("redirecting a secrets file into a command.")
    for seg in segments(tokens):
        check_segment(seg, depth)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        command = payload.get("tool_input", {}).get("command", "")
    except Exception:
        block("could not parse the hook payload (failing closed).")
        return
    if isinstance(command, str) and command.strip():
        check_command(command)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # fail closed on bugs in this hook
        block(f"internal hook error ({type(exc).__name__}); failing closed.")
