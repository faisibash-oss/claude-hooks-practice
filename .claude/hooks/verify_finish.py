#!/usr/bin/env python3
"""
Stop hook -- a "finish gate" that checks a deliverable's CONTENT, not just
that a file with the right name exists (the gap #3 problem from the job
posting: a filename-only check can be satisfied by an empty or wrong file).

Also demonstrates the recursion guard from gap #5. Claude Code's Stop event
includes a field called `stop_hook_active`: it's true when this Stop hook
has already forced Claude to keep going once this turn. If we ignore that
field and keep exiting 2, we can force Claude into an infinite "keep
working" loop -- exit 2, Claude continues, tries to stop again, we exit 2
again, forever. Checking stop_hook_active and exiting 0 the second time
around is the fix.
"""
import json
import os
import sys

EXPECTED_FILE = "deliverable.txt"
REQUIRED_SUBSTRING = "DONE:"


def main() -> None:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        sys.exit(0)

    # --- Recursion guard (gap #5) ---
    # If this Stop hook already fired once for this turn and forced Claude
    # to continue, don't force it again -- let the turn actually end.
    if data.get("stop_hook_active"):
        sys.exit(0)

    cwd = data.get("cwd", ".")
    path = os.path.join(cwd, EXPECTED_FILE)

    # --- Content-level check (gap #3) ---
    if not os.path.exists(path):
        print(f"Missing deliverable: {EXPECTED_FILE}", file=sys.stderr)
        sys.exit(2)  # block stopping -- Claude must keep working

    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        content = f.read()

    if REQUIRED_SUBSTRING not in content:
        print(
            f"{EXPECTED_FILE} exists but its CONTENT doesn't contain "
            f"'{REQUIRED_SUBSTRING}' -- filename alone isn't proof of doneness.",
            file=sys.stderr,
        )
        sys.exit(2)

    sys.exit(0)  # deliverable is real -- let Claude stop


if __name__ == "__main__":
    main()
