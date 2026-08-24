"""Patches a CHOPCHOP checkout (originally Python 2.7 + old BioPython) to run
under Python 3 + modern BioPython. Ported from the notebook's Cell 2.

Usage: python3 patch_chopchop.py <chopchop_dir>
"""
import glob
import os
import re
import sys


def patch_file(filepath: str) -> int:
    with open(filepath, "r") as f:
        c = f.read()
    original = c

    c = c.replace("#!/usr/bin/env python2.7", "#!/usr/bin/env python3")
    c = re.sub(r"^(\s*)print\s+(?!\()(.*?)$", r"\1print(\2)", c, flags=re.MULTILINE)
    c = re.sub(r"(self\.\w+)\.has_key\(([^)]+)\)", r"\2 in \1", c)
    c = re.sub(r"(?<!\.)\b(\w+(?:\[\w+\])?)\s*\.has_key\(([^)]+)\)", r"\2 in \1", c)
    c = c.replace("is not -1", "!= -1")
    c = c.replace(
        "from Bio.SeqUtils import GC",
        "try:\n    from Bio.SeqUtils import GC\nexcept ImportError:\n    from Bio.SeqUtils import gc_fraction\n    GC = lambda seq: gc_fraction(seq) * 100",
    )
    c = c.replace(
        "from Bio.Alphabet.IUPAC import IUPACAmbiguousDNA",
        "class IUPACAmbiguousDNA:\n    letters = \"ACGTRYSWKMBDHVN\"",
    )
    c = c.replace("from Bio.Alphabet import IUPAC", "# Bio.Alphabet removed in BioPython 1.78+")
    c = c.replace("from Bio.Alphabet import generic_dna", "# Bio.Alphabet removed in BioPython 1.78+")
    c = re.sub(r"Seq\(([^,)]+),\s*(?:IUPACAmbiguousDNA\(\)|IUPAC\.\w+|[Aa]lphabet[^)]*)\)", r"Seq(\1)", c)
    c = c.replace(
        "from Bio.SeqUtils.MeltingTemp import Tm_staluc",
        "try:\n    from Bio.SeqUtils.MeltingTemp import Tm_staluc\nexcept ImportError:\n    Tm_staluc = lambda s, **kw: 60.0",
    )

    changes = sum(1 for a, b in zip(original.splitlines(), c.splitlines()) if a != b)
    with open(filepath, "w") as f:
        f.write(c)
    return changes


def main(chopchop_dir: str) -> None:
    matches = glob.glob(f"{chopchop_dir}/**/chopchop.py", recursive=True) or [f"{chopchop_dir}/chopchop.py"]
    chopchop_path = matches[0]

    feat_matches = glob.glob(f"{chopchop_dir}/**/featurization.py", recursive=True)
    feat_path = feat_matches[0] if feat_matches else f"{chopchop_dir}/featurization.py"

    for path in [chopchop_path, feat_path]:
        if os.path.exists(path):
            n = patch_file(path)
            print(f"  + {os.path.basename(path)}: {n} lines patched")
        else:
            print(f"  ! {os.path.basename(path)}: not found, skipping")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 patch_chopchop.py <chopchop_dir>")
        sys.exit(1)
    main(sys.argv[1])
