#!/usr/bin/env python3
"""
Standalone demo -- NOT part of the main hook. Proves the counterfactual:
if you only kill the PID you spawned (the naive "just add a timeout" fix
the job posting explicitly warns against), the child soffice.bin-style
process survives and keeps holding the lock.

Uses PID-exact tracking (via check_pid_alive.py) rather than fuzzy
name/command-line-text matching, since that approach behaves
inconsistently across Linux ps, Windows tasklist, and Git Bash's own
MSYS ps -- three tools with three different blind spots.
"""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(__file__)
LAUNCHER = os.path.join(HERE, "fake_soffice_hang.py")
CHECKER = os.path.join(HERE, "check_pid_alive.py")

pidfile = os.path.join(tempfile.gettempdir(), f"demo_fake_child_{os.getpid()}.pid")
env = dict(os.environ, FAKE_SOFFICE_PIDFILE=pidfile)

print("Spawning fake hung soffice, will only kill the launcher PID (naive fix)...")
proc = subprocess.Popen([sys.executable, LAUNCHER], env=env)

try:
    proc.communicate(timeout=3)
except subprocess.TimeoutExpired:
    print(f"Timed out. Naively killing only PID {proc.pid} (proc.kill(), not the process group)...")
    proc.kill()
    proc.wait()

time.sleep(1)

if not os.path.exists(pidfile):
    print("Couldn't find the child's pidfile -- fake launcher may not have started correctly.")
    sys.exit(1)

with open(pidfile) as f:
    child_pid = f.read().strip()

result = subprocess.run([sys.executable, CHECKER, child_pid], capture_output=True, text=True)
alive = result.stdout.strip() == "yes"

if alive:
    print(f"CONFIRMED BUG: orphaned child process (pid {child_pid}) still running")
    print("This is exactly why 'just add a timeout' isn't the real fix --")
    print("the launcher died, but its child (standing in for soffice.bin)")
    print("kept running and would still be holding the profile lock.")
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/PID", child_pid], capture_output=True)
    else:
        try:
            os.kill(int(child_pid), 9)
        except ProcessLookupError:
            pass
else:
    print(f"No orphan found for pid {child_pid} (unexpected for this demo).")

os.remove(pidfile)
