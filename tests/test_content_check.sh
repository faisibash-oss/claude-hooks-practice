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

# --- Case 5: profile URL is a proper file:/// URL and launcher paths may contain spaces ---
# A fake soffice inside a folder WITH A SPACE, given as a quoted command
# line. It exits 3 unless -env:UserInstallation is a usable file:/// URL
# pointing at a real directory. Before the fix this failed twice over:
# the launcher string was split on whitespace, and on Windows the URL was
# built as "file://C:\...".
TMPDIR=$(mktemp -d)
mkdir -p "$TMPDIR/Program Files/Fake Office"
cp "$FIXTURES/fake_soffice_ok.py" "$TMPDIR/Program Files/Fake Office/soffice.py"
echo "a document in a folder with spaces" > "$TMPDIR/Program Files/my doc.txt"
PY_EXE=$(python -c "import sys; print(sys.executable)")
LAUNCHER="\"$PY_EXE\" \"$(to_winpath "$TMPDIR/Program Files/Fake Office/soffice.py")\""

python "$HOOK_DIR/content_check.py" "$(to_winpath "$TMPDIR/Program Files/my doc.txt")" 20 "$LAUNCHER"
code=$?
if [ "$code" -eq 0 ]; then
  echo "PASS: launcher path with spaces runs, and gets a valid file:/// profile URL"
  PASS=$((PASS+1))
else
  echo "FAIL: conversion via fake soffice in a spaced path failed (exit $code)"
  FAIL=$((FAIL+1))
fi
rm -rf "$TMPDIR"

# --- Case 5b: profile URL alone (no spaces anywhere) ---
# Same fake soffice, but in a folder with NO spaces, so the only thing that
# can fail is the profile URL. On Windows the old "file://C:\..." form fails
# this case; the pathlib form passes. (On Linux both forms happen to be valid.)
TMPDIR=$(mktemp -d)
cp "$FIXTURES/fake_soffice_ok.py" "$TMPDIR/soffice_ok.py"
echo "plain document" > "$TMPDIR/plain.txt"
python "$HOOK_DIR/content_check.py" "$(to_winpath "$TMPDIR/plain.txt")" 20 "python $(to_winpath "$TMPDIR/soffice_ok.py")"
code=$?
if [ "$code" -eq 0 ]; then
  echo "PASS: fake soffice accepts the profile URL (proper file:/// form)"
  PASS=$((PASS+1))
else
  echo "FAIL: fake soffice rejected the profile URL (exit $code)"
  FAIL=$((FAIL+1))
fi
rm -rf "$TMPDIR"

# --- Case 6: direct checks of the two helpers ---
# _profile_url must give file:///... that round-trips back to the same
# directory (spaces included); _launcher_argv must keep an existing
# executable path with spaces as ONE argument, not split it.
TMPDIR=$(mktemp -d)
mkdir -p "$TMPDIR/dir with space"
touch "$TMPDIR/dir with space/soffice.exe"
helper_out=$(python - "$(to_winpath "$HOOK_DIR")" "$(to_winpath "$TMPDIR/dir with space")" <<'PYEOF'
import os, sys, urllib.parse, urllib.request
sys.path.insert(0, sys.argv[1])
from content_check import _profile_url, _launcher_argv
d = os.path.abspath(sys.argv[2])
url = _profile_url(d)
parsed = urllib.parse.urlparse(url)
back = urllib.request.url2pathname(parsed.path)
ok_url = url.startswith("file:///") and parsed.netloc == "" and os.path.normcase(back) == os.path.normcase(d) and "%20" in url
exe = os.path.join(d, "soffice.exe")
ok_argv = _launcher_argv(exe) == [exe]
print("url_ok" if ok_url else f"url_bad {url}")
print("argv_ok" if ok_argv else f"argv_bad {_launcher_argv(exe)}")
PYEOF
)
if echo "$helper_out" | grep -q '^url_ok$'; then
  echo "PASS: _profile_url gives file:///... that round-trips to the same folder (spaces as %20)"
  PASS=$((PASS+1))
else
  echo "FAIL: _profile_url -- $helper_out"
  FAIL=$((FAIL+1))
fi
if echo "$helper_out" | grep -q '^argv_ok$'; then
  echo "PASS: _launcher_argv keeps an executable path with spaces as one argument"
  PASS=$((PASS+1))
else
  echo "FAIL: _launcher_argv -- $helper_out"
  FAIL=$((FAIL+1))
fi
rm -rf "$TMPDIR"

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
