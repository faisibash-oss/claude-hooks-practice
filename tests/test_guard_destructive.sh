#!/bin/bash
# Feeds synthetic PreToolUse JSON to guard_destructive.py on stdin -- exactly
# the shape Claude Code sends -- and checks whether it returns a deny decision.
# This lets us verify hook LOGIC without needing a live Claude Code session.

HOOK="$(cd "$(dirname "$0")/.." && pwd)/.claude/hooks/guard_destructive.py"
PASS=0
FAIL=0

run_case() {
  local name="$1"
  local input="$2"
  local expect="$3"  # "block" or "allow"

  output=$(echo "$input" | python "$HOOK")
  if echo "$output" | grep -q '"permissionDecision":[[:space:]]*"deny"'; then
    result="block"
  else
    result="allow"
  fi

  if [ "$result" == "$expect" ]; then
    echo "PASS: $name"
    PASS=$((PASS+1))
  else
    echo "FAIL: $name (expected $expect, got $result) -- output: $output"
    FAIL=$((FAIL+1))
  fi
}

echo "--- guard_destructive.py ---"

run_case "rm -rf blocked" \
  '{"tool_name":"Bash","tool_input":{"command":"rm -rf /tmp/build"}}' "block"

run_case "safe bash command allowed" \
  '{"tool_name":"Bash","tool_input":{"command":"npm test"}}' "allow"

run_case "rm hidden inside \$() blocked" \
  '{"tool_name":"Bash","tool_input":{"command":"echo $(rm -rf /tmp/x)"}}' "block"

run_case "windows del /f /s /q blocked" \
  '{"tool_name":"Bash","tool_input":{"command":"del /f /s /q C:\\\\temp\\\\*"}}' "block"

run_case "write to .env blocked (shell-bypass gap closed)" \
  '{"tool_name":"Write","tool_input":{"file_path":"/project/.env"}}' "block"

run_case "write to normal file allowed" \
  '{"tool_name":"Write","tool_input":{"file_path":"/project/app.py"}}' "allow"

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
