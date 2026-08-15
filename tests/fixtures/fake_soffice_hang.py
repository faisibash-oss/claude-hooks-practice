#!/usr/bin/env python3
"""
Fake hung 'soffice' for testing. Spawns a real native child process that
sleeps far longer than any reasonable timeout -- mirroring soffice's real
launcher -> soffice.bin relationship -- and writes that CHILD's exact PID
to a file (path given via the FAKE_SOFFICE_PIDFILE env var) so the test
can later check, precisely by PID, whether that specific process still
exists. This avoids fuzzy name/command-line-text matching entirely, which
behaves inconsistently across Linux ps, Windows tasklist, and Git Bash's
own MSYS ps -- three different tools with three different blind spots.

Pure Python (not a bash script) so the same code path spawns a genuinely
native child process on every platform, matching how the real hook spawns
soffice.exe directly rather than through a shell.
"""
import os
import subprocess
import sys
import tempfile

pidfile = os.environ.get(
    "FAKE_SOFFICE_PIDFILE",
    os.path.join(tempfile.gettempdir(), "fake_soffice_child.pid"),
)

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])

with open(pidfile, "w") as f:
    f.write(str(child.pid))

print(f"fake soffice: spawned child pid {child.pid}, wrote to {pidfile}", file=sys.stderr)
child.wait()
