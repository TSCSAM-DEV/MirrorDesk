"""Verify the glibc_compat shim in the LINKED binary (not the object file).

Usage: check_shim.py <final-executable> <glibc_compat object file>

Two failure modes exist, and neither can be seen in the object file:

1. SELF-BINDING. A wrapper `name` forwards to `name@OLDVER`. If the wrapper
   itself is exported from the dynamic symbol table, the loader resolves that
   versioned reference back to the wrapper -> infinite loop at the first call.
   Correct state: every shim symbol appears in the dynamic table only as an
   undefined versioned reference (UND name@GLIBC_x.y), never as a definition.

2. VERSION FLOOR. The binary must not require any glibc version newer than
   the baseline (GLIBC_2.17 on x86-64, i.e. the floor of the bundled adb and
   what Ubuntu 20.04 far exceeds).

Exits non-zero when either check fails.
"""
import re
import subprocess
import sys

FLOOR = (2, 17)

binary, obj = sys.argv[1], sys.argv[2]


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def ver_key(v):
    return tuple(int(x) for x in v.split("."))


exported = set()
for line in run("nm", obj).splitlines():
    parts = line.split()
    if len(parts) == 3 and parts[1] == "T":
        exported.add(parts[2].split("@")[0])

# --- 1. shim definitions must not leak into the dynamic table ----------------
leaked = []
versions = set()
for line in run("readelf", "--dyn-syms", "-W", binary).splitlines():
    parts = line.split()
    if len(parts) < 8 or parts[3] != "FUNC":
        continue
    name = parts[7].split("@")[0]
    is_undef = parts[6] == "UND"
    m = re.search(r"@(GLIBC_[\d.]+)", parts[7])
    if m:
        versions.add(m.group(1)[len("GLIBC_"):])
    if name in exported and not is_undef:
        leaked.append(parts[7])

print(f"shim symbols known: {len(exported)}")
print(f"shim definitions leaking into the dynamic table: {len(leaked)}")
for n in leaked:
    print(f"  LEAK (would loop at runtime): {n}")

# --- 2. glibc floor -----------------------------------------------------------
too_new = sorted(v for v in versions if ver_key(v) > FLOOR)
highest = max(versions, key=ver_key) if versions else "-"
print(f"highest glibc version referenced: GLIBC_{highest} (floor GLIBC_{'.'.join(map(str, FLOOR))})")
for v in too_new:
    print(f"  ABOVE FLOOR: GLIBC_{v}")

sys.exit(1 if (leaked or too_new) else 0)
