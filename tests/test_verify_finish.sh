#!/bin/bash
# Feeds synthetic Stop-event JSON to verify_finish.py and checks the exit
# code: 2 means "blocked, keep working", 0 means "allowed to stop".

HOOK="$(cd "$(dirname "$0")/.." && pwd)/.claude/hooks/verify_finish.py"
WORKDIR=$(mktemp -d)
PASS=0
FAIL=0

# Git Bash's mktemp returns a POSIX-style path (e.g. /tmp/tmp.XXXX). A
# native Windows Python doesn't understand that format, so it looks in the
# wrong place and always reports "missing" -- even when the file is right
# there. cygpath -m converts it to a Windows path Python can actually read
# (e.g. C:/Users/.../AppData/Local/Temp/tmp.XXXX), using forward slashes so
# it drops into JSON without needing backslash-escaping.
to_winpath() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -m "$1"
  else
    echo "$1"
  fi
}

run_case() {
  local name="$1"
  local input="$2"
  local expect="$3"  # "block" or "allow"

  echo "$input" | python "$HOOK" 2>/dev/null
  code=$?
  if [ "$code" -eq 2 ]; then
    result="block"
  else
    result="allow"
  fi

  if [ "$result" == "$expect" ]; then
    echo "PASS: $name"
    PASS=$((PASS+1))
  else
    echo "FAIL: $name (expected $expect, got $result, exit $code)"
    FAIL=$((FAIL+1))
  fi
}

echo "--- verify_finish.py ---"

mkdir -p "$WORKDIR/case_missing"
run_case "missing deliverable blocks" \
  "{\"cwd\":\"$(to_winpath "$WORKDIR/case_missing")\"}" "block"

mkdir -p "$WORKDIR/case_wrong_content"
echo "just some notes, not a real completion" > "$WORKDIR/case_wrong_content/deliverable.txt"
run_case "file exists but wrong content still blocks (filename-only check would miss this)" \
  "{\"cwd\":\"$(to_winpath "$WORKDIR/case_wrong_content")\"}" "block"

mkdir -p "$WORKDIR/case_correct"
echo "DONE: task complete" > "$WORKDIR/case_correct/deliverable.txt"
run_case "correct content allows stop" \
  "{\"cwd\":\"$(to_winpath "$WORKDIR/case_correct")\"}" "allow"

mkdir -p "$WORKDIR/case_recursion"
run_case "stop_hook_active=true allows stop even with missing file (recursion guard)" \
  "{\"cwd\":\"$(to_winpath "$WORKDIR/case_recursion")\",\"stop_hook_active\":true}" "allow"

rm -rf "$WORKDIR"

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
