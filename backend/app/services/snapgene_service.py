"""Builds a SnapGene .dna file for a built Cpf1 gRNA construct, from the
real "Int1 gRNA cpf1 final" plasmid template bundled in assets/.

Verified by diffing this template against a second real SnapGene file built
from it with a different guide (PRISM 2 sgRNA.dna): the two files are
identical byte-for-byte everywhere except one 23bp window — the protospacer
itself — flanked by the same sequence on both sides. So swapping in a new
23bp protospacer at that same flanked position (same length in and out)
keeps every other feature's coordinates valid; nothing downstream needs to
shift. The SnapGene format itself is a simple sequence of blocks, each
`<1-byte type><4-byte big-endian length><content>` — block 0 is the raw
sequence (1 flag byte + ASCII bases), block 10 is the feature list as XML.
"""
import os
import re
import struct
from xml.sax.saxutils import quoteattr

TEMPLATE_PATH = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "assets", "int1_grna_cpf1_template.dna"))

_LEFT_FLANK = "AATTTCTACTGTTGTAGAT"
_RIGHT_FLANK = "GGCCGGCA"
_OLD_FEATURE_ATTR = 'name="Int1 gRNA"'


def _parse_blocks(data: bytes) -> list:
    blocks = []
    i = 0
    while i < len(data):
        btype = data[i]
        length = struct.unpack(">I", data[i + 1:i + 5])[0]
        content = data[i + 5:i + 5 + length]
        blocks.append((btype, content))
        i += 5 + length
    return blocks


def _rebuild_blocks(blocks: list) -> bytes:
    out = bytearray()
    for btype, content in blocks:
        out.append(btype)
        out += struct.pack(">I", len(content))
        out += content
    return bytes(out)


def build_dna_file(protospacer_23: str, guide_name: str) -> bytes:
    protospacer_23 = protospacer_23.strip().upper()
    if len(protospacer_23) != 23:
        raise ValueError(f"Protospacer must be exactly 23bp, got {len(protospacer_23)}")
    if not re.fullmatch(r"[ACGT]{23}", protospacer_23):
        raise ValueError("Protospacer must contain only A/C/G/T")

    with open(TEMPLATE_PATH, "rb") as f:
        blocks = _parse_blocks(f.read())

    new_blocks = []
    for btype, content in blocks:
        if btype == 0:
            flag = content[:1]
            seq = content[1:].decode("ascii")
            seq_upper = seq.upper()
            left_end = seq_upper.find(_LEFT_FLANK)
            if left_end == -1:
                raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
            left_end += len(_LEFT_FLANK)
            right_start = seq_upper.find(_RIGHT_FLANK, left_end)
            if right_start == -1:
                raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
            if right_start - left_end != 23:
                raise RuntimeError(f"Template's protospacer slot is {right_start - left_end}bp, expected 23bp")
            seq = seq[:left_end] + protospacer_23 + seq[right_start:]
            content = flag + seq.encode("ascii")
        elif btype == 10:
            xml = content.decode("utf-8")
            xml = xml.replace(_OLD_FEATURE_ATTR, f"name={quoteattr(guide_name)}")
            content = xml.encode("utf-8")
        new_blocks.append((btype, content))

    return _rebuild_blocks(new_blocks)
