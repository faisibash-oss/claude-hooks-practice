#!/usr/bin/env python3
"""
PreToolUse guard hook.

Registered (see .claude/settings.json) against:
  - "Bash|PowerShell"                       -> shell commands
  - "Write|Edit|MultiEdit|NotebookEdit"     -> file-writing tools
all pointing at this SAME script. A guard attached to only one tool is
bypassed by any other tool that can do the same thing (a Write/Edit guard
never sees a Bash call; a Bash guard never sees a PowerShell call), so
every tool that can delete or write files goes through here.

How shell commands are checked
------------------------------
Instead of grepping the raw command text (which blocked harmless commands
like `grep "rm -rf" notes.txt` and missed `rm -r -f`), the command is
parsed the way a shell would split it:
  1. comments and heredoc bodies are removed (quote-aware),
  2. $(...), <(...) and `...` substitutions are pulled out and checked
     recursively, because they DO execute even inside double quotes,
  3. the rest is tokenised (shlex) and split into simple commands at
     ; & && | || ( ) and newlines,
  4. each simple command's real program is found (skipping VAR=x, sudo,
     env, xargs, nohup, timeout ...) and its arguments are checked
     against rules for rm, del/erase, rd/rmdir, Remove-Item (+aliases),
     find, git clean, git reset. A recursive delete is blocked whether or
     not it is forced (rm -r, rmdir /s, del /s, Remove-Item -Recurse),
  5. text handed to another interpreter (bash -c, sh -c, eval, cmd /c,
     powershell -Command, Invoke-Expression) is checked recursively with
     the same rules; text piped into an interpreter on stdin (e.g.
     `echo ... | sh`, `bash <<EOF`) can't be followed, so the old
     conservative raw-text scan is applied to the whole command instead.
Quoted text that is only an ARGUMENT (to echo, grep, git commit -m ...)
is therefore no longer mistaken for a command.

This is still a pattern-based guard, not a sandbox: a command built at
run time (`x=rm; $x -rf /`), a script file (`bash cleanup.sh`) or a
program that deletes files itself (`python -c "shutil.rmtree(...)"`)
cannot be seen. It is a seatbelt for common mistakes, not a security
boundary.

Fail closed
-----------
Broken input -- invalid JSON, missing tool_name/tool_input, a command
that isn't a string, a command the parser can't split (unbalanced
quotes), or any internal error -- produces a "deny", never a silent
allow.

Claude Code sends the event as JSON on stdin. To block, we print a JSON
permissionDecision of "deny" (with a human-readable reason Claude sees)
and exit 0.
"""
import json
import re
import shlex
import sys

SHELL_TOOLS = {"Bash": "bash", "PowerShell": "powershell"}
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
MAX_DEPTH = 8


class Blocked(Exception):
    """Raised anywhere in the analysis to deny the call with a reason."""


# --------------------------------------------------------------------------
# Protected paths
# --------------------------------------------------------------------------
ENV_TEMPLATE_SUFFIXES = (".example", ".sample", ".template")
SECRET_BASENAMES = {"credentials.json", "secrets.json"}
SETTINGS_RE = re.compile(r"(^|/)\.claude/settings(\.local)?\.json$")
HOOKS_RE = re.compile(r"(^|/)\.claude/hooks(/|$)")


def protected_kind(path):
    """Return a description if `path` is protected, else None.

    Case-insensitive, and Windows backslashes are treated like '/'.
    """
    if not isinstance(path, str):
        return None
    p = path.strip().strip("'\"").replace("\\", "/").lower()
    p = re.sub(r"/{2,}", "/", p).rstrip("/")
    if not p:
        return None
    base = p.rsplit("/", 1)[-1]
    if base == ".env" or (base.startswith(".env.") and not base.endswith(ENV_TEMPLATE_SUFFIXES)):
        return "secrets file"
    if base in SECRET_BASENAMES:
        return "secrets file"
    if SETTINGS_RE.search(p):
        return "Claude Code settings file (hook config)"
    if HOOKS_RE.search(p):
        return "hook script"
    return None


# --------------------------------------------------------------------------
# Quote-aware pre-processing
# --------------------------------------------------------------------------
def _walk(text, shell):
    """Yield (index, char, in_single, in_double) skipping escaped chars."""
    esc = "\\" if shell == "bash" else ("`" if shell == "powershell" else None)
    in_s = in_d = False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if esc and c == esc and not in_s:
            yield i, c, in_s, in_d, True
            i += 2
            continue
        if c == "'" and not in_d and shell != "cmd":
            in_s = not in_s
        elif c == '"' and not in_s:
            in_d = not in_d
        yield i, c, in_s, in_d, False
        i += 1


def strip_comments(text, shell):
    """Remove unquoted `# ...` comments (a # that starts a word)."""
    if shell == "cmd":
        return text
    out = []
    skip_to_newline = False
    prev = " "
    for i, c, in_s, in_d, escaped in _walk(text, shell):
        if skip_to_newline:
            if c == "\n":
                skip_to_newline = False
                out.append(c)
            continue
        if escaped:
            out.append(text[i:i + 2])
            prev = "x"
            continue
        if c == "#" and not in_s and not in_d and (prev.isspace() or prev in ";&|("):
            skip_to_newline = True
            continue
        out.append(c)
        prev = c
    return "".join(out)


def find_substitutions(text, shell):
    """Return the bodies of $(...), <(...), >(...) and `...` that will run."""
    subs = []
    i, n = 0, len(text)
    walker = _walk(text, shell)
    for i, c, in_s, in_d, escaped in walker:
        if escaped or in_s:
            continue
        if c in "$<>" and i + 1 < n and text[i + 1] == "(":
            depth, j = 1, i + 2
            while j < n and depth:
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                j += 1
            subs.append(text[i + 2:j - 1] if depth == 0 else text[i + 2:])
        elif c == "`" and shell == "bash":
            j = text.find("`", i + 1)
            subs.append(text[i + 1:j] if j != -1 else text[i + 1:])
    return subs


HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")


def strip_heredocs(text):
    """Remove heredoc bodies. Returns (text_without_bodies, [(body, expands)])."""
    out, bodies, pending = [], [], []
    for line in text.split("\n"):
        if pending:
            delim, dash, expands, buf = pending[0]
            if (line.lstrip("\t") if dash else line) == delim:
                bodies.append(("\n".join(buf), expands))
                pending.pop(0)
            else:
                buf.append(line)
            continue
        out.append(line)
        for m in HEREDOC_RE.finditer(line):
            pending.append((m.group(3), m.group(1) == "-", m.group(2) == "", []))
    for _delim, _dash, expands, buf in pending:  # unterminated heredoc
        bodies.append(("\n".join(buf), expands))
    return "\n".join(out), bodies


# --------------------------------------------------------------------------
# Tokenising and splitting into simple commands
# --------------------------------------------------------------------------
PUNCT_RE = re.compile(r"[;&|()<>]+")


def tokenize(text, shell):
    lex = shlex.shlex(text, posix=(shell == "bash"), punctuation_chars=";&|()<>")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""  # comments were already stripped, quote-aware
    try:
        return list(lex)
    except ValueError as e:
        raise Blocked(f"Blocked: could not parse the command safely ({e}); refusing to guess")


def unquote(tok):
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "'\"":
        return tok[1:-1]
    return tok


def split_commands(tokens, shell):
    """Split tokens into simple commands; collect output-redirect targets."""
    cmds, cur, write_targets = [], [], []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if PUNCT_RE.fullmatch(t) and "(" not in t and ")" not in t and ("<" in t or ">" in t):
            if i + 1 < len(tokens):
                if ">" in t:
                    write_targets.append(tokens[i + 1])
                i += 2
            else:
                i += 1
            continue
        if PUNCT_RE.fullmatch(t):
            if cur:
                cmds.append(cur)
                cur = []
            i += 1
            continue
        cur.append(t if shell == "bash" else unquote(t))
        i += 1
    if cur:
        cmds.append(cur)
    if shell != "bash":
        write_targets = [unquote(t) for t in write_targets]
    return cmds, write_targets


# --------------------------------------------------------------------------
# Rules for individual programs
# --------------------------------------------------------------------------
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
WRAPPERS = {"sudo", "doas", "env", "command", "builtin", "exec", "nohup", "time",
            "nice", "ionice", "stdbuf", "timeout", "xargs", "watch"}
WRAPPER_OPTS_WITH_ARG = {
    "sudo": {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U"},
    "xargs": {"-I", "-L", "-n", "-P", "-s", "-d", "-E", "-a"},
    "env": {"-u", "-C"},
    "nice": {"-n"},
    "ionice": {"-c", "-n", "-p"},
    "timeout": {"-s", "-k"},
    "watch": {"-n", "-d"},
}
PS_RECURSE_RE = re.compile(r"-r(e(c(u(r(s(e)?)?)?)?)?)?(:.*)?")
PS_REMOVE_NAMES = {"remove-item", "ri"}
PS_REMOVE_ALIASES = {"rm", "del", "erase", "rd", "rmdir"}  # Remove-Item aliases in PowerShell
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
WRITE_CMDS = {
    "cp", "mv", "install", "tee", "touch", "truncate", "ln", "rm", "unlink", "shred",
    "del", "erase", "copy", "move", "ren", "rename", "xcopy", "robocopy",
    "set-content", "add-content", "out-file", "new-item", "copy-item", "move-item",
    "rename-item", "remove-item", "clear-content", "tee-object",
    "sc", "ac", "ni", "cpi", "mi", "rni", "ri", "clc",
}

RAW_PATTERNS = [
    (r"\brm\b[^;&|\n]*\s-{1,2}[a-z]*r", "rm with a recursive flag"),
    (r"\b(del|erase)\b[^;&|\n]*\s/[fsq]", "del /f /s /q"),
    (r"\b(rd|rmdir)\b[^;&|\n]*\s/s", "rmdir /s"),
    (r"\bremove-item\b", "Remove-Item"),
    (r"(^|[\s;&|(])ri\s", "ri (Remove-Item alias)"),
    (r"\s-delete\b", "find -delete"),
    (r"\bgit\b[^;&|\n]*\bclean\b", "git clean"),
    (r"\bgit\b[^;&|\n]*\breset\b[^;&|\n]*--hard", "git reset --hard"),
]


def cmd_name(tok):
    name = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def strip_wrappers(toks):
    toks = list(toks)
    while toks:
        if ASSIGN_RE.match(toks[0]):
            toks.pop(0)
            continue
        name = cmd_name(toks[0])
        if name not in WRAPPERS:
            break
        toks.pop(0)
        with_arg = WRAPPER_OPTS_WITH_ARG.get(name, set())
        while toks and (toks[0].startswith("-") or (name == "env" and ASSIGN_RE.match(toks[0]))):
            opt = toks.pop(0)
            if opt in with_arg and toks:
                toks.pop(0)
        if name == "timeout" and toks:
            toks.pop(0)  # the duration
    return toks


def raw_scan(raw, why):
    low = raw.lower()
    for pattern, label in RAW_PATTERNS:
        if re.search(pattern, low):
            raise Blocked(f"Blocked: {why}, so its text can't be inspected safely, and it contains a destructive pattern ({label})")
    for word in re.split(r"[\s'\"<>|;&()=]+", raw):
        kind = protected_kind(word)
        if kind:
            raise Blocked(f"Blocked: {why}, and it references a protected {kind}: {word}")


def _rm_rule(args, ps):
    if ps:
        if any(PS_RECURSE_RE.fullmatch(a.lower()) for a in args):
            return "recursive delete (Remove-Item -Recurse via its 'rm' alias)"
        return None
    recursive = False
    for a in args:
        if a == "--":
            break
        al = a.lower()
        if al.startswith("--"):
            if len(al) >= 3 and "--recursive".startswith(al):
                recursive = True
        elif al.startswith("-") and re.fullmatch(r"-[a-z]+", al):
            recursive |= "r" in al
    # Recursive is the dangerous part: `rm -r dir` deletes a whole tree with
    # no prompt whenever the files are writable, so -f is not required.
    if recursive:
        return "recursive delete (rm -r / -R / --recursive, with or without -f)"
    return None


def _cmd_switch_letters(args):
    letters = set()
    for a in args:
        al = a.lower()
        if al.startswith("//"):
            al = al[1:]
        if re.fullmatch(r"(/[a-z](:[^/]*)?)+", al):
            letters |= set(re.findall(r"/([a-z])", al))
    return letters


def check_simple(tokens, shell, depth, raw):
    toks = strip_wrappers(tokens)
    if not toks:
        return
    name = cmd_name(toks[0])
    args = toks[1:]
    ps = shell == "powershell"

    # ---- protected-file writes by ordinary commands ------------------
    if name in WRITE_CMDS or (name == "sed" and any(a.startswith("-i") or a == "--in-place" for a in args)) \
            or (name == "perl" and any(a.startswith("-i") or (a.startswith("-") and "i" in a[1:]) for a in args)) \
            or name == "dd":
        for a in args:
            target = a[3:] if name == "dd" and a.startswith("of=") else a
            kind = protected_kind(target)
            if kind:
                raise Blocked(f"Blocked shell write to protected {kind}: {target}")

    # ---- destructive deletes -----------------------------------------
    if name == "rm":
        why = _rm_rule(args, ps)
        if why:
            raise Blocked(f"Blocked destructive command: {why}")
    if name in PS_REMOVE_NAMES or (ps and name in PS_REMOVE_ALIASES):
        if any(PS_RECURSE_RE.fullmatch(a.lower()) for a in args):
            raise Blocked("Blocked destructive command: recursive delete (Remove-Item -Recurse)")
    if name in ("del", "erase") and _cmd_switch_letters(args) & {"f", "s", "q"}:
        raise Blocked("Blocked destructive command: del/erase with /f, /s or /q")
    if name in ("rd", "rmdir") and "s" in _cmd_switch_letters(args):
        raise Blocked("Blocked destructive command: rmdir /s (recursive directory delete)")
    if name == "find":
        lowered = [a.lower() for a in args]
        if "-delete" in lowered:
            raise Blocked("Blocked destructive command: find -delete")
        for flag in ("-exec", "-execdir", "-ok", "-okdir"):
            if flag in lowered:
                sub = args[lowered.index(flag) + 1:]
                check_simple(sub, shell, depth + 1, raw)
    if name == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
        if i < len(args):
            sub, rest = args[i].lower(), args[i + 1:]
            if sub == "reset" and "--hard" in (a.lower() for a in rest):
                raise Blocked("Blocked destructive command: git reset --hard (throws away uncommitted work)")
            if sub == "clean":
                # Not only with -f: with clean.requireForce=false (settable
                # per command via `git -c`), plain `git clean -d` deletes too.
                dry = False
                for a in rest:
                    if a == "--":
                        break
                    if a.startswith("--"):
                        dry |= a == "--dry-run"
                    elif a.startswith("-"):
                        dry |= "n" in a[1:]
                if not dry:
                    raise Blocked("Blocked destructive command: git clean (deletes untracked files; only -n / --dry-run is allowed)")

    # ---- text handed to another interpreter: follow it ---------------
    if name in SHELLS:
        skip_next = False
        for idx, a in enumerate(args):
            if skip_next:  # value of -o / -O / +o, e.g. "pipefail"
                skip_next = False
                continue
            if a in ("-o", "-O", "+o", "+O"):
                skip_next = True
                continue
            if a.startswith("-") and not a.startswith("--") and "c" in a[1:]:
                if idx + 1 < len(args):
                    analyze(args[idx + 1], "bash", depth + 1)
                return
            if not a.startswith("-") and not a.startswith("+"):
                return  # runs a script file: contents not visible here
        raw_scan(raw, f"'{name}' reads commands from stdin")
        return
    if name == "eval":
        analyze(" ".join(args), shell, depth + 1)
        return
    if name in ("iex", "invoke-expression"):
        analyze(" ".join(args), "powershell", depth + 1)
        return
    if name == "cmd":
        for idx, a in enumerate(args):
            if a.lower().replace("//", "/") in ("/c", "/k", "/r"):
                analyze(" ".join(args[idx + 1:]), "cmd", depth + 1)
                return
        raw_scan(raw, "'cmd' reads commands from stdin")
        return
    if name in ("powershell", "pwsh"):
        _check_powershell_launch(args, depth, raw)


PS_PARAMS_WITH_ARG = ("-executionpolicy", "-windowstyle", "-version", "-outputformat",
                      "-inputformat", "-configurationname", "-workingdirectory",
                      "-settingsfile", "-custompipename")


def _check_powershell_launch(args, depth, raw):
    i = 0
    while i < len(args):
        al = args[i].lower()
        if not al.startswith("-"):
            analyze(" ".join(args[i:]), "powershell", depth + 1)
            return
        if len(al) >= 3 and "-executionpolicy".startswith(al):
            i += 2
            continue
        if al in ("-e", "-ec") or (len(al) >= 3 and "-encodedcommand".startswith(al)):
            raise Blocked("Blocked: powershell -EncodedCommand hides the command text, so it can't be checked")
        if al in ("-c", "-co") or (len(al) >= 4 and "-command".startswith(al)):
            rest = args[i + 1:]
            if not rest or rest == ["-"]:
                raw_scan(raw, "powershell reads commands from stdin")
            else:
                analyze(" ".join(rest), "powershell", depth + 1)
            return
        if al == "-f" or (len(al) >= 3 and "-file".startswith(al)):
            return  # runs a script file: contents not visible here
        if len(al) >= 3 and any(p.startswith(al) for p in PS_PARAMS_WITH_ARG):
            i += 2
            continue
        i += 1
    raw_scan(raw, "powershell reads commands from stdin")


# --------------------------------------------------------------------------
# Top-level analysis
# --------------------------------------------------------------------------
def analyze(text, shell, depth=0):
    if depth > MAX_DEPTH:
        raise Blocked("Blocked: command is nested too deeply to inspect safely")
    raw = text
    text = text.replace("\r\n", "\n")
    if shell == "bash":
        text = text.replace("\\\n", " ")
        text, bodies = strip_heredocs(text)
        for body, expands in bodies:
            if expands:
                for sub in find_substitutions(body, shell):
                    analyze(sub, shell, depth + 1)
    elif shell == "powershell":
        text = text.replace("`\n", " ")
    text = strip_comments(text, shell)
    for sub in find_substitutions(text, shell):
        analyze(sub, shell, depth + 1)
    # newlines separate commands; inside quotes this only alters string content
    text = text.replace("\n", " ; ")
    cmds, write_targets = split_commands(tokenize(text, shell), shell)
    for target in write_targets:
        kind = protected_kind(target)
        if kind:
            raise Blocked(f"Blocked shell write (redirect) to protected {kind}: {target}")
    for cmd in cmds:
        check_simple(cmd, shell, depth, raw)


def evaluate(raw):
    """Return a deny reason, or None to allow."""
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return "Blocked: hook input was not valid JSON (guard fails closed)"
    if not isinstance(data, dict):
        return "Blocked: hook input was not a JSON object (guard fails closed)"
    tool_name = data.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name:
        return "Blocked: hook input has no tool_name (guard fails closed)"
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        return "Blocked: hook input has no usable tool_input (guard fails closed)"

    if tool_name in SHELL_TOOLS:
        command = tool_input.get("command")
        if not isinstance(command, str):
            return "Blocked: shell tool call has no command string (guard fails closed)"
        try:
            analyze(command, SHELL_TOOLS[tool_name])
        except Blocked as b:
            return str(b)
        return None

    if tool_name in FILE_TOOLS:
        path = tool_input.get("file_path", tool_input.get("notebook_path"))
        if not isinstance(path, str) or not path.strip():
            return "Blocked: file tool call has no file path (guard fails closed)"
        kind = protected_kind(path)
        if kind:
            return f"Blocked write/edit to protected {kind}: {path}"
        return None

    return None  # a tool this guard isn't registered for


def main():
    try:
        reason = evaluate(sys.stdin.read())
    except Exception as e:  # noqa: BLE001 -- any crash must still deny
        reason = f"Blocked: guard hit an internal error ({type(e).__name__}: {e}) and fails closed"
    if reason:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }))
    sys.exit(0)


if __name__ == "__main__":
    main()
