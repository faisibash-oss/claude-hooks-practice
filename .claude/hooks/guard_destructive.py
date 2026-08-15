#!/usr/bin/env python3
"""
PreToolUse guard hook.

Registered against BOTH the "Bash" matcher and the "Write|Edit" matcher
(see .claude/settings.json) -- pointed at this SAME script. That's the fix
for the "shell commands bypass tool-level guards" gap: a guard scoped only
to Write/Edit never sees a raw shell call, because Bash is a structurally
different tool with its own hook matcher. Covering both matchers with the
same logic closes that hole.

Claude Code sends the event as JSON on stdin. We read tool_name to figure
out which path we're on, inspect tool_input, and if something's unsafe we
print a JSON permissionDecision of "deny" and exit 0 -- Claude Code reads
that JSON and blocks the call. (Exit code 2 would also block on its own,
even without JSON; we use the JSON form here because it lets us attach a
human-readable reason Claude will see.)
"""
import json
import re
import sys

# Destructive Bash / PowerShell-in-Bash patterns.
# These are intentionally simple substring/regex checks for a practice
# project -- a production version would want the same kind of hardening
# the real job posting flags (the `if` field's Bash-parsing rules, `$()`
# and backtick expansion, etc.)
DESTRUCTIVE_BASH_PATTERNS = [
    r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f",     # rm -rf, rm -fr
    r"\brm\s+-[a-zA-Z]*f[a-zA-Z]*r",     # rm -fr variants
    r"\bdel\s+/[fFsSqQ]",                # Windows del /f /s /q
    r"\bRemove-Item\b.*-Recurse",        # PowerShell recursive delete
]

# Files a Write/Edit tool call should never touch in this practice project.
PROTECTED_FILE_SUFFIXES = [".env", "credentials.json", "secrets.json"]


def check_bash(tool_input: dict) -> str | None:
    command = tool_input.get("command", "")
    for pattern in DESTRUCTIVE_BASH_PATTERNS:
        if re.search(pattern, command):
            return f"Blocked destructive Bash command (matched: {pattern})"
    return None


def check_write_or_edit(tool_input: dict) -> str | None:
    file_path = tool_input.get("file_path", "")
    for suffix in PROTECTED_FILE_SUFFIXES:
        if file_path.endswith(suffix):
            return f"Blocked write/edit to protected file: {file_path}"
    return None


def main() -> None:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Can't parse the event -- fail open rather than block everything.
        sys.exit(0)

    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input", {})

    reason = None
    if tool_name == "Bash":
        reason = check_bash(tool_input)
    elif tool_name in ("Write", "Edit"):
        reason = check_write_or_edit(tool_input)

    if reason:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }))

    sys.exit(0)


if __name__ == "__main__":
    main()
