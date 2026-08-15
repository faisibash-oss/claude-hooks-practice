#!/bin/bash
# Tests content_check.py against BOTH a real LibreOffice conversion and a
# simulated hang, to prove two separate things:
#   1. Real conversion + content check actually works.
#   2. On timeout, the FULL process tree is killed -- not just the PID we
#      spawned -- verified by PID-exact tracking (see check_pid_alive.py).

HOOK_DIR="$(cd "$(dirname "$0")/.." && pwd)/.claude/hooks"
FIXTURES="$(cd "$(dirname "$0")" && pwd)/fixtures"
PASS=0
FAIL=0

# Git Bash's own path-translation only works reliably when a path is its
# OWN standalone argument -- it can mangle paths embedded inside a larger
# combined string (e.g. "python /some/path"), and it doesn't apply to
# environment variable values at all. So every path we hand across the
# bash/native-Windows-Python boundary gets explicitly pre-converted here,
# rather than relying on that auto-translation at all.
to_winpath() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -m "$1"
  else
    echo "$1"
  fi
}

echo "--- content_check.py ---"

# --- Case 1: real conversion of a real file (skipped if LibreOffice isn't installed) ---
if command -v soffice >/dev/null 2>&1; then
  TMPDIR=$(mktemp -d)
  echo "This is a real test document for LibreOffice conversion." > "$TMPDIR/real_doc.txt"

  python "$HOOK_DIR/content_check.py" "$(to_winpath "$TMPDIR/real_doc.txt")" 60 soffice
  code=$?
  if [ "$code" -eq 0 ]; then
    echo "PASS: real .txt document converts and passes content check"
    PASS=$((PASS+1))
  else
    echo "FAIL: real conversion did not succeed (exit $code)"
    FAIL=$((FAIL+1))
  fi
  rm -rf "$TMPDIR"
else
  echo "SKIP: soffice not found on PATH -- real-conversion case skipped (hang/kill tests below don't need it)"
fi

# --- Case 2: missing input file is reported cleanly, not a hang ---
python "$HOOK_DIR/content_check.py" "$(to_winpath "/tmp/does-not-exist-$$.txt")" 5 soffice
code=$?
if [ "$code" -eq 2 ]; then
  echo "PASS: missing input file fails cleanly"
  PASS=$((PASS+1))
else
  echo "FAIL: missing input file gave unexpected exit $code"
  FAIL=$((FAIL+1))
fi

# --- Case 3: the real test -- simulated hang, verify FULL process tree dies ---
TMPDIR=$(mktemp -d)
echo "irrelevant content" > "$TMPDIR/whatever.txt"

PIDFILE="$TMPDIR/fake_child.pid"
# Env var values are NOT covered by Git Bash's path translation at all --
# convert explicitly, or native Windows Python reads a meaningless
# "/tmp/..." string and writes/looks in the wrong actual location.
export FAKE_SOFFICE_PIDFILE="$(to_winpath "$PIDFILE")"

start=$(date +%s)
python "$HOOK_DIR/content_check.py" "$(to_winpath "$TMPDIR/whatever.txt")" 3 "python $(to_winpath "$FIXTURES/fake_soffice_hang.py")"
code=$?
end=$(date +%s)
elapsed=$((end - start))

if [ "$code" -eq 2 ] && [ "$elapsed" -lt 10 ]; then
  echo "PASS: hung conversion times out promptly (${elapsed}s) instead of hanging forever"
  PASS=$((PASS+1))
else
  echo "FAIL: timeout did not fire as expected (exit $code, ${elapsed}s elapsed)"
  FAIL=$((FAIL+1))
fi

# Give the OS a moment, then check the EXACT child PID we tracked no
# longer exists -- precise by PID, so it can't self-match or depend on
# a tool showing full command lines.
sleep 1
if [ -f "$PIDFILE" ]; then
  child_pid=$(cat "$PIDFILE")
  orphan_found=$(python "$(to_winpath "$FIXTURES/check_pid_alive.py")" "$child_pid")
  if [ "$orphan_found" == "yes" ]; then
    echo "FAIL: orphaned child process (pid $child_pid) still running after timeout -- process tree was NOT fully killed"
    FAIL=$((FAIL+1))
  else
    echo "PASS: no orphaned child process survives (pid $child_pid confirmed gone) -- full process tree was killed, not just the launcher"
    PASS=$((PASS+1))
  fi
else
  echo "FAIL: pidfile was never written -- fake hang script may not have started correctly"
  FAIL=$((FAIL+1))
fi

unset FAKE_SOFFICE_PIDFILE
rm -rf "$TMPDIR"

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
