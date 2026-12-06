#!/usr/bin/env python3
"""
Real-content verification for Office documents via LibreOffice headless
conversion -- built to close gap #1 from the job posting: a Windows-only
LibreOffice headless-conversion hang caused by a UserInstallation profile
lock, which "just add a timeout" doesn't actually fix.

Why a timeout alone isn't the fix:
soffice's headless launcher spawns a child process (soffice.bin on Linux/
Windows) that does the real work. If you kill only the PID you spawned
when a timeout fires, that child keeps running -- and it's still holding
the lock file inside the UserInstallation profile directory. The NEXT
conversion call then reuses that same locked profile and hangs too. One
timed-out call poisons every call after it.

The real fix has two parts:
  1. Give every invocation its own fresh, throwaway UserInstallation
     profile directory (never reused), so no call can ever contend with
     a lock left behind by a previous one.
  2. On timeout, kill the WHOLE process tree/group -- not just the PID
     we spawned -- so no orphaned soffice.bin is left holding anything.

This script also does an actual content check on the result (non-trivial
file size, real PDF header), not just "did a file with the right name
appear."
"""
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile


def _profile_url(profile_dir: str) -> str:
    """
    Turn a directory into the file URL LibreOffice expects for
    -env:UserInstallation.

    Building it by hand as "file://" + path is wrong on Windows: it gives
    "file://C:\\Users\\..." (the drive letter lands where a host name goes,
    with backslashes), which is not a valid file URL, so LibreOffice can
    silently ignore it and fall back to the SHARED default profile -- the
    exact lock contention this module exists to avoid. pathlib produces the
    proper form on every OS: "file:///C:/Users/..." on Windows,
    "file:///tmp/..." on POSIX, with spaces percent-encoded as %20.
    """
    return pathlib.Path(os.path.abspath(profile_dir)).as_uri()


def _launcher_argv(soffice_bin) -> list:
    """
    Turn the soffice_bin setting into an argv list, without breaking paths
    that contain spaces (e.g. C:\\Program Files\\LibreOffice\\program\\soffice.exe).

    - A list/tuple is used as-is.
    - A string that is itself an existing file or a command on PATH is ONE
      program, even if it contains spaces -- never split it.
    - Anything else is a small command line (e.g. 'python fake.py', or
      '"C:/Program Files/x/soffice.exe" --flag') and is split respecting
      quotes. On Windows, shlex runs in non-POSIX mode so backslashes in
      paths survive, and the surrounding quotes are then removed.
    """
    if isinstance(soffice_bin, (list, tuple)):
        return list(soffice_bin)
    if os.path.isfile(soffice_bin) or shutil.which(soffice_bin):
        return [soffice_bin]
    parts = shlex.split(soffice_bin, posix=(os.name != "nt"))
    if os.name == "nt":
        parts = [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    return parts


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """Kill the spawned process AND any children it forked."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def convert_to_pdf(input_path: str, timeout_seconds: int = 60, soffice_bin: str = "soffice"):
    """
    Convert `input_path` to PDF using an isolated LibreOffice profile.
    Returns (success: bool, pdf_path_or_None, message: str).
    """
    if not os.path.exists(input_path):
        return False, None, f"Input file not found: {input_path}"

    # Fresh, unique profile dir per call -- never shared, never reused.
    # This is what stops one invocation's lock from ever blocking another's.
    profile_dir = tempfile.mkdtemp(prefix="soffice_profile_")
    outdir = tempfile.mkdtemp(prefix="soffice_convert_")

    cmd = _launcher_argv(soffice_bin) + [
        f"-env:UserInstallation={_profile_url(profile_dir)}",
        "--headless",
        "--invisible",
        "--nologo",
        "--nodefault",
        "--norestore",
        "--nolockcheck",
        "--convert-to", "pdf",
        "--outdir", outdir,
        input_path,
    ]

    popen_kwargs = {}
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True  # own process group on POSIX

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **popen_kwargs,
    )

    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        shutil.rmtree(profile_dir, ignore_errors=True)
        shutil.rmtree(outdir, ignore_errors=True)
        return False, None, (
            f"Conversion timed out after {timeout_seconds}s -- the full "
            "process tree was force-killed, not just the launcher PID."
        )

    shutil.rmtree(profile_dir, ignore_errors=True)

    if proc.returncode != 0:
        return False, None, f"soffice exited {proc.returncode}: {stderr.decode(errors='ignore')[:500]}"

    base = os.path.splitext(os.path.basename(input_path))[0]
    pdf_path = os.path.join(outdir, base + ".pdf")

    if not os.path.exists(pdf_path):
        return False, None, "soffice exited 0 but no PDF was produced"

    # Real content check: non-trivial size and a genuine PDF header --
    # not just "a file with the expected name exists."
    size = os.path.getsize(pdf_path)
    with open(pdf_path, "rb") as f:
        header = f.read(5)
    if header != b"%PDF-" or size < 200:
        return False, pdf_path, f"Output doesn't look like a valid PDF (size={size}, header={header!r})"

    return True, pdf_path, "OK"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: content_check.py <path-to-document> [timeout_seconds] [soffice_bin]", file=sys.stderr)
        sys.exit(1)

    timeout = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    binname = sys.argv[3] if len(sys.argv) > 3 else "soffice"
    ok, pdf, msg = convert_to_pdf(sys.argv[1], timeout_seconds=timeout, soffice_bin=binname)
    print(msg)
    sys.exit(0 if ok else 2)
