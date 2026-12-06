#!/usr/bin/env python3
"""
Fake, well-behaved 'soffice' for testing the two path fixes in
content_check.py without needing LibreOffice installed:

  1. The -env:UserInstallation value must be a real file:/// URL that
     points at an existing directory. Real LibreOffice silently ignores a
     malformed one (falling back to the shared default profile -- the lock
     problem); this fake fails loudly instead (exit 3) so a test can see it.
     The old hand-built "file://C:\\Users\\..." form on Windows parses with
     the drive in the host slot, so it fails here.
  2. It lives in a folder whose name contains a space, so if the caller
     split the launcher command on whitespace it would never start at all.

On success it writes a small but genuine-looking PDF to --outdir, like the
real converter, so content_check.py's PDF-header/size check passes.
"""
import os
import sys
import urllib.parse
import urllib.request

args = sys.argv[1:]
url = next((a.split("=", 1)[1] for a in args if a.startswith("-env:UserInstallation=")), None)


def url_to_dir(u):
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    return urllib.request.url2pathname(parsed.path)


profile_dir = url_to_dir(url) if url else None
if not profile_dir or not os.path.isdir(profile_dir):
    print(f"fake soffice: unusable UserInstallation URL {url!r} (resolved to {profile_dir!r})", file=sys.stderr)
    sys.exit(3)

outdir = args[args.index("--outdir") + 1]
input_path = args[-1]
base = os.path.splitext(os.path.basename(input_path))[0]
with open(os.path.join(outdir, base + ".pdf"), "wb") as f:
    f.write(b"%PDF-1.4\n%" + b"x" * 400 + b"\n%%EOF\n")
print(f"fake soffice: converted {input_path} using profile {profile_dir}", file=sys.stderr)
