#!/usr/bin/env python3
"""
Usage: check_pid_alive.py <pid>
Prints 'yes' if that exact PID is still alive (and not a zombie), else 'no'.

PID-exact, not name/text-based -- this is what makes it reliable across
Linux, Windows, and Git Bash: it never has to parse a process's command
line or image name, so it can't self-match a checker script whose own
source happens to contain a matching string, and it doesn't depend on
tasklist showing full command lines (which it doesn't, by default).
"""
import os
import subprocess
import sys

pid = int(sys.argv[1])

if os.name == "nt":
    r = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True,
    )
    alive = str(pid) in r.stdout
else:
    try:
        os.kill(pid, 0)  # signal 0: existence check only, doesn't actually kill
    except ProcessLookupError:
        alive = False
    except PermissionError:
        alive = True  # exists, just not ours -- still alive
    else:
        # Exists in the process table -- but a zombie is already dead and
        # holds no resources, so exclude that state specifically.
        try:
            with open(f"/proc/{pid}/stat") as f:
                state = f.read().split()[2]
            alive = state != "Z"
        except FileNotFoundError:
            alive = False

print("yes" if alive else "no")
