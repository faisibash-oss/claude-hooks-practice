#!/bin/bash
# Feeds synthetic PreToolUse JSON to guard_destructive.py on stdin -- exactly
# the shape Claude Code sends -- and checks whether it returns a deny decision.
# This lets us verify hook LOGIC without needing a live Claude Code session.
#
# JSON is built with Python's json.dumps (via mkjson) so commands containing
# quotes, backslashes and $ are passed through exactly, with no hand-escaping.
# MSYS_NO_PATHCONV stops Git Bash from rewriting "/project/.env"-style
# arguments into Windows paths on their way into native Python.

# GUARD_HOOK=path/to/other_guard.py runs the same cases against another
# version of the guard (used for the before/after comparison).
HOOK="${GUARD_HOOK:-$(cd "$(dirname "$0")/.." && pwd)/.claude/hooks/guard_destructive.py}"
PASS=0
FAIL=0

mkjson() {  # mkjson <tool_name> <input_key> <value>
  MSYS_NO_PATHCONV=1 python -c 'import json,sys; print(json.dumps({"tool_name":sys.argv[1],"tool_input":{sys.argv[2]:sys.argv[3]}}))' "$1" "$2" "$3"
}

run_raw() {  # run_raw <name> <raw stdin> <block|allow>
  local name="$1" input="$2" expect="$3" output result
  output=$(printf '%s' "$input" | python "$HOOK")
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

bash_case()  { run_raw "$1" "$(mkjson Bash command "$2")" "$3"; }
ps_case()    { run_raw "$1" "$(mkjson PowerShell command "$2")" "$3"; }
write_case() { run_raw "$1" "$(mkjson Write file_path "$2")" "$3"; }

echo "--- guard_destructive.py ---"

echo "# original cases"
bash_case  "rm -rf blocked"                     'rm -rf /tmp/build' block
bash_case  "safe bash command allowed"          'npm test' allow
bash_case  "rm hidden inside \$() blocked"      'echo $(rm -rf /tmp/x)' block
bash_case  "windows del /f /s /q blocked"       'del /f /s /q C:\temp\*' block
write_case "write to .env blocked"              '/project/.env' block
write_case "write to normal file allowed"       '/project/app.py' allow

echo "# 1. guard attached to PowerShell and NotebookEdit too"
ps_case    "PowerShell: Remove-Item -Recurse -Force blocked"   'Remove-Item -Recurse -Force build' block
ps_case    "PowerShell: rm -r (alias) blocked"                 'rm -r build' block
ps_case    "PowerShell: ri x -r -fo (alias) blocked"           'ri x -r -fo' block
ps_case    "PowerShell: Remove-Item one file allowed"          'Remove-Item notes.txt' allow
ps_case    "PowerShell: Get-ChildItem allowed"                 'Get-ChildItem -Recurse src' allow
ps_case    "PowerShell: Set-Content .env blocked"              'Set-Content -Path .env -Value "KEY=x"' block
ps_case    "PowerShell: pipe to Out-File .env.local blocked"   '"KEY=x" | Out-File .env.local' block
run_raw    "NotebookEdit on .env blocked"     '{"tool_name":"NotebookEdit","tool_input":{"notebook_path":"/p/.env"}}' block
run_raw    "NotebookEdit on normal notebook allowed" '{"tool_name":"NotebookEdit","tool_input":{"notebook_path":"/p/analysis.ipynb"}}' allow
run_raw    "MultiEdit on .env blocked"        '{"tool_name":"MultiEdit","tool_input":{"file_path":"/p/.env"}}' block

echo "# 2. delete variations"
bash_case  "rm -r -f blocked"                        'rm -r -f build' block
bash_case  "rm --recursive --force blocked"          'rm --recursive --force build' block
bash_case  "rm -Rf blocked"                          'rm -Rf build' block
bash_case  "sudo rm -rf / blocked"                   'sudo rm -rf /' block
bash_case  "VAR=x rm -rf blocked"                    'LANG=C rm -rf build' block
bash_case  "xargs rm -rf blocked"                    'find . -name "*.tmp" | xargs rm -rf' block
bash_case  "rm one file allowed"                     'rm notes.txt' allow
bash_case  "DEL /F /S /Q (caps) blocked"             'DEL /F /S /Q x' block
bash_case  "cmd //c del /f blocked"                  'cmd //c del /f x' block
bash_case  "cmd //c rmdir /s /q blocked"             'cmd //c rmdir /s /q build' block
bash_case  "RD /S (caps) blocked"                    'cmd /c RD /S build' block
bash_case  "rmdir of empty dir allowed"              'rmdir emptydir' allow
bash_case  "powershell remove-item -recurse blocked" 'powershell remove-item -recurse x' block
bash_case  "powershell -Command REMOVE-ITEM -RECURSE blocked" 'powershell -NoProfile -Command "REMOVE-ITEM x -RECURSE"' block
bash_case  "powershell -EncodedCommand blocked (opaque)" 'powershell -EncodedCommand ZQBjAGgAbwA=' block
bash_case  "find -delete blocked"                    'find . -name "*.log" -delete' block
bash_case  "find -exec rm -rf blocked"               'find . -type d -exec rm -rf {} +' block
bash_case  "find without delete allowed"             'find . -name "*.log"' allow
bash_case  "git clean -fdx blocked"                  'git clean -fdx' block
bash_case  "git clean -n (dry run) allowed"          'git clean -n' allow
bash_case  "git reset --hard blocked"                'git reset --hard HEAD~1' block
bash_case  "git -C dir reset --hard blocked"         'git -C ../repo reset --hard' block
bash_case  "git reset --soft allowed"                'git reset --soft HEAD~1' allow
bash_case  "bash -c \"rm -rf\" blocked"              'bash -c "rm -rf build"' block
bash_case  "eval \"rm -rf\" blocked"                 'eval "rm -rf build"' block
bash_case  "rm -rf in backticks blocked"             'echo `rm -rf build`' block
bash_case  "rm -rf in \$() inside double quotes blocked" 'echo "result: $(rm -rf build)"' block
bash_case  "text piped into sh blocked"              'echo "rm -rf build" | sh' block
bash_case  "heredoc fed to bash blocked"             $'bash <<\'EOF\'\nrm -rf build\nEOF' block
bash_case  "rm -rf after a # inside a word blocked"  'echo a#b; rm -rf build' block

echo "# 2b. recursive delete is blocked with or without force"
bash_case  "rm -r (no -f) blocked"                   'rm -r build' block
bash_case  "rm -R (no -f) blocked"                   'rm -R build' block
bash_case  "rm --recursive (no --force) blocked"     'rm --recursive build' block
bash_case  "rm --rec (abbreviated) blocked"          'rm --rec build' block
bash_case  "rm -rv blocked"                          'rm -rv build' block
bash_case  "rm -i -r blocked"                        'rm -i -r build' block
bash_case  "sudo rm -r blocked"                      'sudo rm -r /var/app' block
bash_case  "xargs rm -R blocked"                     'ls -d */ | xargs rm -R' block
bash_case  "find -exec rm -r blocked"                'find . -type d -name cache -exec rm -r {} +' block
bash_case  "bash -c \"rm -r\" blocked"               'bash -c "rm -r build"' block
bash_case  "rm -r in \$() blocked"                   'echo $(rm -r build)' block
bash_case  "rm -f one file allowed (force, not recursive)" 'rm -f notes.txt' allow
bash_case  "rm -d empty dir allowed"                 'rm -d emptydir' allow
bash_case  "cmd /c rmdir /s (no /q) blocked"         'cmd /c rmdir /s build' block
bash_case  "cmd //c rd /S (no /q) blocked"           'cmd //c rd /S build' block
bash_case  "cmd /c del /s (no /f /q) blocked"        'cmd /c del /s *.tmp' block
bash_case  "DEL /S (caps, no /f) blocked"            'DEL /S x' block
bash_case  "cmd /c del one file allowed"             'cmd /c del notes.txt' allow
ps_case    "PowerShell: Remove-Item -Recurse (no -Force) blocked" 'Remove-Item -Recurse build' block
ps_case    "PowerShell: rmdir -Recurse (alias, no -Force) blocked" 'rmdir build -Recurse' block
ps_case    "PowerShell: rm -r (alias, no -Force) blocked" 'rm -r build' block
ps_case    "PowerShell: Remove-Item -Force one file allowed" 'Remove-Item -Force notes.txt' allow
bash_case  "git clean -d (no -f) blocked"            'git clean -d' block
bash_case  "git -c clean.requireForce=false clean -dx blocked" 'git -c clean.requireForce=false clean -dx' block
bash_case  "git clean -nd (dry run) allowed"         'git clean -nd' allow
bash_case  "git clean --dry-run allowed"             'git clean --dry-run -d' allow

echo "# 3. no false positives for text that only mentions rm -rf"
bash_case  "echo \"never run rm -rf\" allowed"       'echo "never run rm -rf"' allow
bash_case  "unquoted echo never run rm -rf allowed"  'echo never run rm -rf' allow
bash_case  "grep for \"rm -rf\" allowed"             'grep -n "rm -rf" tests/*.sh' allow
bash_case  "git commit message mentioning rm -rf allowed" 'git commit -m "guard now blocks rm -r -f and git reset --hard"' allow
bash_case  "rm -rf inside single-quoted \$() text allowed" "echo 'docs: \$(rm -rf x) is dangerous'" allow
bash_case  "heredoc written to a file allowed"       $'cat <<\'EOF\' > notes.md\nNever run rm -rf here.\nEOF' allow
bash_case  "rm -rf in a comment allowed"             $'ls # do not rm -rf this\npwd' allow

echo "# 4. protected files"
write_case ".env.local blocked"                      '/p/.env.local' block
write_case ".ENV uppercase (Windows path) blocked"   'C:\p\.ENV' block
write_case "Credentials.JSON any case blocked"       '/p/config/Credentials.JSON' block
write_case ".env.example (template) allowed"         '/p/.env.example' allow
write_case "prod.env allowed (not a .env file)"      '/p/prod.env' allow
write_case "not-secrets.json allowed"                '/p/not-secrets.json' allow
write_case ".claude/settings.json blocked"           '/p/.claude/settings.json' block
write_case ".claude/settings.local.json blocked"     'E:\p\.claude\settings.local.json' block
write_case "hook script blocked"                     'E:\p\.claude\hooks\guard_destructive.py' block
write_case "unrelated settings.json allowed"         '/p/src/settings.json' allow
run_raw    "Edit to hook script blocked"  '{"tool_name":"Edit","tool_input":{"file_path":"/p/.claude/hooks/verify_finish.py"}}' block
bash_case  "echo > .env blocked"                     'echo KEY=x > .env' block
bash_case  "append >> .env.local blocked"            'echo KEY=x >> .env.local' block
bash_case  "cp into .env blocked"                    'cp leaked.txt .env' block
bash_case  "mv into .ENV blocked"                    'mv x .ENV' block
bash_case  "tee .env blocked"                        'echo x | tee .env' block
bash_case  "sed -i on settings.json blocked"         'sed -i "s/x/y/" .claude/settings.json' block
bash_case  "cp over a hook script blocked"           'cp evil.py .claude/hooks/guard_destructive.py' block
bash_case  "rm a hook script blocked"                'rm .claude/hooks/verify_finish.py' block
bash_case  "reading .env allowed"                    'cat .env' allow
bash_case  "reading settings.json allowed"           'cat .claude/settings.json' allow
bash_case  "redirect to normal file allowed"         'echo hi > notes.txt' allow

echo "# 5. broken input fails closed"
run_raw    "malformed JSON blocked"                  '{bad json' block
run_raw    "empty input blocked"                     '' block
run_raw    "tool_input null blocked"                 '{"tool_name":"Bash","tool_input":null}' block
run_raw    "missing tool_name blocked"               '{"tool_input":{"command":"ls"}}' block
run_raw    "command not a string blocked"            '{"tool_name":"Bash","tool_input":{"command":42}}' block
run_raw    "Write with no file_path blocked"         '{"tool_name":"Write","tool_input":{"content":"x"}}' block
bash_case  "unbalanced quote blocked"                "echo 'unclosed" block
run_raw    "tool the guard isn't registered for passes through" '{"tool_name":"Read","tool_input":{"file_path":"/p/.env"}}' allow

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
