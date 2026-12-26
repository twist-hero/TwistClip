"""Check every program in TwistClip.app: which macOS it needs, and that it brings its own libraries.

Usage: check_parts.py <TwistClip.app> <oldest macOS>
"""

import re
import subprocess
import sys
from pathlib import Path

app, oldest = Path(sys.argv[1]), tuple(int(n) for n in sys.argv[2].split("."))
MAGIC = {b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"}
wrong, seen = [], 0
for path in sorted(app.rglob("*")):
    if path.is_symlink() or not path.is_file():
        continue
    with path.open("rb") as handle:
        if handle.read(4) not in MAGIC:
            continue
    seen += 1
    commands = subprocess.run(["otool", "-l", str(path)], capture_output=True, text=True, check=True).stdout
    needs = re.findall(r"(?:minos|LC_VERSION_MIN_MACOSX\n\s+cmdsize \d+\n\s+version) (\d+)\.(\d+)", commands)
    newest = max((tuple(map(int, n)) for n in needs), default=(0, 0))
    if newest > oldest:
        wrong.append(f"{path.relative_to(app)} needs macOS {newest[0]}.{newest[1]}")
    linked = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True, check=True).stdout.splitlines()[1:]
    for line in linked:
        name = line.strip().split(" (")[0]
        if name.startswith("/") and not name.startswith(("/usr/lib/", "/System/")) and Path(name).name != path.name:
            wrong.append(f"{path.relative_to(app)} looks for {name}")
print(f"{seen} programs and libraries checked")
if wrong:
    print("\n".join(wrong))
    raise SystemExit(1)
