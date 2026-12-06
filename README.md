# Claude Code Hooks — Practice Project

A small, working hooks setup built to practice the exact mechanics behind
real Claude Code hook-migration work: blocking guards, content-level
"finish" checks, and Stop-hook recursion safety.

## What's built

Only the first two scripts are registered as hooks in
`.claude/settings.json`. The other two are helper modules / command-line
tools that a hook or gate script could call.

**`.claude/hooks/guard_destructive.py`** — PreToolUse hook.
Registered against two matcher groups that point at the same script:
`Bash|PowerShell` (shell commands) and
`Write|Edit|MultiEdit|NotebookEdit` (file-writing tools). Blocks:
- Destructive deletes, in common spellings and any capitalisation.
  Recursive deletes are blocked **with or without force**: any
  recursive `rm` (`rm -r`, `rm -R`, `rm --recursive`, with or without
  `-f`), `del /s` (and `del /f`, `del /q`), `rmdir /s` (with or without
  `/q`), `Remove-Item -Recurse` with or without `-Force` (and its
  aliases `ri`, `rm`, `del`, `rmdir` in PowerShell), `find -delete` /
  `find -exec rm -r`, any `git clean` except `-n` / `--dry-run`, and
  `git reset --hard`, including when wrapped in
  `sudo`/`xargs`, hidden in `$()` or backticks, or passed to
  `bash -c`, `eval`, `cmd /c` or `powershell -Command`.
- Writes to protected files, by any write tool or by shell
  (`>`, `>>`, `cp`, `mv`, `tee`, `sed -i`, `Set-Content`, `Out-File`, …):
  `.env` and `.env.*` (templates such as `.env.example` are allowed),
  `credentials.json`, `secrets.json`, `.claude/settings.json`,
  `.claude/settings.local.json`, and everything under `.claude/hooks/`.
  Matching is case-insensitive and treats `\` like `/`.
- Anything it can't read: invalid JSON, missing fields, a command it
  can't parse, or an internal error is **denied**, not allowed.

Covering every write-capable tool is the point: a guard scoped only to
Write/Edit never sees a Bash call, and a Bash guard never sees a
PowerShell call, because each is a different tool with its own matcher.

Shell commands are parsed (comments and heredoc bodies stripped,
substitutions followed, split into simple commands) rather than grepped,
so text that merely *mentions* a dangerous command, e.g.
`grep -n "rm -rf" notes.txt` or a commit message, is no longer blocked.

**`.claude/hooks/verify_finish.py`** — Stop hook.
Checks that `deliverable.txt` exists AND that its content contains the
string `DONE:` — not just that a file with the right name is present.
Also checks the `stop_hook_active` field Claude Code sends on the Stop
event, and does nothing further if it's already true, so the hook can't
force Claude into a stop → block → stop → block infinite loop.

**`.claude/hooks/content_check.py`** — document content verification via
LibreOffice headless conversion (not registered as a hook), built around
the real fix for the Windows profile-lock hang (gap #1 from the
reference job posting):
- Every call gets its own fresh, throwaway `UserInstallation` profile
  directory, passed as a proper `file:///C:/...` URL (built with
  `pathlib`, spaces encoded as `%20`). A hand-built `file://C:\...` is
  not a valid URL, and LibreOffice can silently fall back to the shared
  profile — the very lock this avoids.
- The LibreOffice path may contain spaces
  (`C:\Program Files\LibreOffice\program\soffice.exe`); it is no longer
  split on whitespace.
- On timeout, the FULL process tree is killed, not just the PID we
  spawned. A naive `proc.kill()` only kills the launcher; soffice's
  actual work happens in a child process (soffice.bin) that survives a
  launcher-only kill and keeps holding the profile lock, poisoning every
  conversion after it. `tests/fixtures/demo_naive_timeout_fails.py`
  reproduces that orphaned-child bug on purpose.
- Verifies the *actual* PDF output (real header, non-trivial size), not
  just that a file with the expected name showed up.

**`.claude/hooks/verdict_parser.py`** — robust pass/fail parsing (a
helper module, not a hook), built around gap #4: brittle string-matching
that misreads passing output as failing (and vice versa). Provides three
fix methods, in order of preference: trust the tool's real exit code;
parse a machine-readable JSON summary; or, as a last resort for
prose-only tools, require an anchored `RESULT: PASS/FAIL` marker line.
Also keeps the naive `"fail" in text.lower()` version on hand, on
purpose, so the test suite can prove it wrong.

## How it was verified

Each check is exercised by feeding synthetic JSON on stdin — the same
shape Claude Code sends to a real hook — and the guard was also
confirmed live inside a Claude Code session on Windows/Git Bash.

| Suite | Cases | What it covers |
|---|---|---|
| `tests/test_guard_destructive.sh` | 109 (78 block, 31 allow) | original cases, PowerShell/NotebookEdit coverage, delete variations, recursive delete without force, no-false-positive cases, protected files, fail-closed input |
| `tests/test_verify_finish.sh` | 4 | missing file, wrong content, correct content, recursion guard |
| `tests/test_content_check.sh` | 8 | real LibreOffice conversion (skipped if not installed), missing file, hang times out, no orphan survives, launcher path with spaces, profile URL form, two helper checks |
| `tests/test_verdict_parser.py` | 16 | naive parser proven wrong, then all three fix methods right on every case |
| **Total** | **137** | 136 run without LibreOffice installed |

Before/after: the current 109 guard cases were also run against older
guards (via `GUARD_HOOK`). The previous guard (12863e6) fails 13 of the
109, all of them recursive deletes it let through because they weren't
forced (`rm -r`, `rm -R`, `rm --recursive`, `git clean -d`, …). The
original guard (8f84933) fails 69 of the 109. The new LibreOffice cases
fail against the original `content_check.py`.

## How to run the tests

```bash
bash tests/test_guard_destructive.sh
bash tests/test_verify_finish.sh
bash tests/test_content_check.sh
python tests/test_verdict_parser.py
python tests/fixtures/demo_naive_timeout_fails.py  # shows the bug the fix prevents

# the same guard cases against an older guard, for a before/after check:
git show 12863e6:.claude/hooks/guard_destructive.py > /tmp/guard_prev.py
GUARD_HOOK=/tmp/guard_prev.py bash tests/test_guard_destructive.sh
```

Use `python`, not `python3`: on Windows `python3` is often the Microsoft
Store placeholder rather than a real interpreter.
`test_content_check.sh` needs a real `soffice`/LibreOffice install on
PATH for its first case only; the other cases use fake stand-in scripts.

## How to wire this into a real Claude Code project

1. Copy `.claude/settings.json` and `.claude/hooks/` into your project root.
2. On Windows/Git Bash, confirm the `python` command in `settings.json`
   resolves to your actual interpreter (`python --version`) — swap to
   `python3` or a full path if it doesn't (e.g. on macOS/Linux).
3. Start Claude Code in that project and try triggering each guard for
   real — ask it to run `rm -rf` on a scratch folder, or edit a `.env`
   file, and confirm the block message appears.
4. Run `/hooks` inside Claude Code to confirm the hooks are registered
   and pointed at the right matchers.

Because the guard protects `.claude/settings.json` and `.claude/hooks/`,
Claude can no longer edit the hooks itself. To change them, edit the
files by hand (outside Claude Code), or temporarily disable the hook.

## Limits — what a pattern-based guard can't do

This guard is a seatbelt for common mistakes, not a security boundary.
It recognises known command shapes; it cannot catch every possible way
to delete or overwrite a file. Known gaps:

- Commands built at run time: `x=rm; $x -rf /`, or text decoded from
  base64 and piped somewhere (only `powershell -EncodedCommand` is
  blocked outright).
- Script files: `bash cleanup.sh` or `powershell -File x.ps1` run code
  the guard never sees.
- Programs that delete or write files themselves:
  `python -c "shutil.rmtree('x')"`, `node -e …`, `curl -o .env …`,
  `git checkout -- .claude/hooks/…`.
- Relative tricks around protected paths, e.g. `cd .claude && echo x > settings.json`.
- Other destructive commands that aren't on the list (`git push --force`,
  `git checkout -- .`, `dd` to a device, `mkfs`, …).
- When text is piped into an interpreter (`echo … | sh`, `bash <<EOF`),
  the guard can't follow it, so it falls back to a conservative scan of
  the whole command and may block harmless ones.
- Copying *from* a protected file (`cp .env backup`) is blocked along
  with copying *to* one, and `del /f` or `del /q` on a single file is
  blocked even though it isn't recursive.

For real protection, combine hooks with Claude Code's permission rules
and a sandbox. Other things I'd still want to harden:

- `content_check.py` has not yet been run against a real LibreOffice
  install on Windows; the URL and spaces fixes are verified with a fake
  `soffice` that rejects malformed profile URLs.
- Not yet covered: gap #6 from the reference posting (catching
  Cowork-vs-Claude-Code tool-surface mismatches). That one isn't really
  practice-able with test scripts — it requires hands-on time in both
  products, not a script to run.
