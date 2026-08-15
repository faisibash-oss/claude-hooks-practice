# Claude Code Hooks — Practice Project

A small, working hooks setup built to practice the exact mechanics behind
real Claude Code hook-migration work: blocking guards, content-level
"finish" checks, and Stop-hook recursion safety.

## What's built

**`.claude/hooks/guard_destructive.py`** — PreToolUse hook.
Registered against both the `Bash` matcher and the `Write|Edit` matcher
(same script, two matcher groups). Blocks:
- Destructive Bash commands (`rm -rf`, Windows `del /f /s /q`,
  PowerShell `Remove-Item -Recurse`), including when hidden inside `$()`
- Write/Edit calls targeting protected files (`.env`, `credentials.json`,
  `secrets.json`)

Covering both matchers with the same guard is the fix for the
"shell commands bypass tool-level guards" problem: a guard scoped only to
Write/Edit never sees a raw Bash call, because Bash is a structurally
different tool with its own matcher.

**`.claude/hooks/verify_finish.py`** — Stop hook.
Checks that `deliverable.txt` exists AND that its content contains the
string `DONE:` — not just that a file with the right name is present.
Also checks the `stop_hook_active` field Claude Code sends on the Stop
event, and does nothing further if it's already true, so the hook can't
force Claude into a stop → block → stop → block infinite loop.

**`.claude/hooks/content_check.py`** — document content verification via
LibreOffice headless conversion, built around the real fix for the
Windows profile-lock hang (gap #1 from the reference job posting):
- Every call gets its own fresh, throwaway `UserInstallation` profile
  directory — never shared, never reused — so no invocation can ever
  contend with a lock left behind by a previous one.
- On timeout, the FULL process tree is killed, not just the PID we
  spawned. A naive `proc.kill()` only kills the launcher; soffice's
  actual work happens in a child process (soffice.bin) that survives a
  launcher-only kill and keeps holding the profile lock, poisoning every
  conversion after it. `tests/fixtures/demo_naive_timeout_fails.py`
  proves this concretely: it reproduces the orphaned-child bug on
  purpose using the naive approach, so you can see the failure directly
  rather than take it on faith.
- Verifies the *actual* PDF output (real header, non-trivial size), not
  just that a file with the expected name showed up.

**`.claude/hooks/verdict_parser.py`** — robust pass/fail parsing, built
around gap #4: brittle string-matching that misreads passing output as
failing (and vice versa) depending on incidental wording. Provides three
fix methods, in order of preference: trust the tool's real exit code;
parse a machine-readable JSON summary if the tool has one; or, as a last
resort for prose-only tools, require an anchored `RESULT: PASS/FAIL`
marker line rather than a loose substring search. Also keeps the naive
`"fail" in text.lower()` version on hand, on purpose, so the test suite
can prove it wrong.

## How it was verified

Each check was deliberately broken and confirmed to actually fire, by
feeding synthetic JSON on stdin — the same shape Claude Code sends to a
real hook — rather than relying on a live session:

- `tests/test_guard_destructive.sh` — 6 cases (3 block, 3 allow)
- `tests/test_verify_finish.sh` — 4 cases, including the recursion-guard
  case specifically
- `tests/test_content_check.sh` — 4 cases: a real LibreOffice conversion,
  a missing-file case, a simulated hang that must time out promptly, and
  a check that NO orphaned process survives the timeout (the actual proof
  the process tree was killed, not just the PID)
- `tests/test_verdict_parser.py` — proves the naive parser genuinely
  misreads real cases in both directions, then proves all three fix
  methods (exit code, JSON, anchored marker) get every case right

All 20 cases pass.

## How to run the tests

```bash
bash tests/test_guard_destructive.sh
bash tests/test_verify_finish.sh
bash tests/test_content_check.sh
python3 tests/test_verdict_parser.py
python tests/fixtures/demo_naive_timeout_fails.py  # shows the bug the fix prevents
```

Note: `test_content_check.sh` needs a real `soffice`/LibreOffice install
on PATH for its first case (the real conversion). The hang and
missing-file cases don't need it — they use a fake stand-in script.

## How to wire this into a real Claude Code project

1. Copy `.claude/settings.json` and `.claude/hooks/` into your project root.
2. On Windows/Git Bash, confirm the `python` command on `settings.json`
   resolves to your actual interpreter (`python --version`) — swap to
   `python3` or a full path if it doesn't.
3. Start Claude Code in that project and try triggering each guard for
   real — ask it to run `rm -rf` on a scratch folder, or edit a `.env`
   file, and confirm the block message appears.
4. Run `/hooks` inside Claude Code to confirm both hooks are registered
   and pointed at the right matchers.

## What I'd still want to harden before this went anywhere near production

- The Bash pattern list is a simple regex scan — the real permission
  system's Bash-parsing rules (leading `VAR=value` stripping, checking
  each subcommand in a chain, `$()`/backtick expansion) are more robust
  than what's implemented here.
- `content_check.py`'s Windows kill path (`taskkill /F /T`) is written
  but only tested on Linux here — worth confirming on an actual Windows
  machine before relying on it.
- No test yet for a hook that produces malformed JSON.
- Not yet covered: gap #6 from the reference posting (catching
  Cowork-vs-Claude-Code tool-surface mismatches). That one isn't really
  practice-able with test scripts — it requires hands-on time in both
  products, not a script to run.
