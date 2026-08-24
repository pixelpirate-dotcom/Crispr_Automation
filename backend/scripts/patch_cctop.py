"""Patches a CCTop standalone checkout to fix a Python 2->3 porting bug: the
official CCTop.py compares `coreRange > 0` before checking `coreRange != "NA"`,
which raises a TypeError under Python 3 (str vs int) whenever coreRange is the
literal "NA" (always the case for non-NGG/NRG PAMs, e.g. TTTN/Cpf1). Python 2
silently tolerated the cross-type comparison; Python 3 does not.

Usage: python3 patch_cctop.py <cctop_dir>
"""
import glob
import sys


def patch_file(filepath: str) -> int:
    with open(filepath, "r") as f:
        c = f.read()
    original = c

    c = c.replace(
        "if coreRange > 0 and coreRange != \"NA\":",
        "if coreRange != \"NA\" and coreRange > 0:",
    )

    changes = sum(1 for a, b in zip(original.splitlines(), c.splitlines()) if a != b)
    with open(filepath, "w") as f:
        f.write(c)
    return changes


def main(cctop_dir: str) -> None:
    matches = glob.glob(f"{cctop_dir}/**/CCTop.py", recursive=True) or [f"{cctop_dir}/CCTop.py"]
    cctop_path = matches[0]
    n = patch_file(cctop_path)
    print(f"  + {cctop_path}: {n} lines patched")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 patch_cctop.py <cctop_dir>")
        sys.exit(1)
    main(sys.argv[1])
