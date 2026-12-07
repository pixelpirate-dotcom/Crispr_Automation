"""Builds a SnapGene .dna file for a built Cas9 or Cpf1 gRNA construct, from
a real plasmid template bundled in assets/ — same trick for both nucleases:
verified by diffing each template against a second real SnapGene file built
from it with a different guide, the two are identical byte-for-byte
everywhere except one fixed-length window — the protospacer itself —
flanked by the same sequence on both sides. So swapping in a new protospacer
at that same flanked position (same length in and out) keeps every other
feature's coordinates valid; nothing downstream needs to shift. The
SnapGene format itself is a simple sequence of blocks, each
`<1-byte type><4-byte big-endian length><content>` — block 0 is the raw
sequence (1 flag byte + ASCII bases), block 10 is the feature list as XML.
"""
import io
import os
import re
import struct
from xml.sax.saxutils import quoteattr

from Bio import SeqIO
from Bio.Seq import Seq
from Bio.SeqFeature import FeatureLocation, SeqFeature

from . import cassette_service

_ASSETS_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "assets"))

CPF1_TEMPLATE_PATH = os.path.join(_ASSETS_DIR, "int1_grna_cpf1_template.dna")
CPF1_LEFT_FLANK = "AATTTCTACTGTTGTAGAT"
CPF1_RIGHT_FLANK = "GGCCGGCA"
CPF1_OLD_FEATURE_ATTR = 'name="Int1 gRNA"'

# Plain-GenBank Cpf1 template (a real, separately-provided SnapGene export,
# not a twin of the .dna above like the Cas9 pair below — but verified same
# underlying plasmid: CPF1_LEFT_FLANK/CPF1_RIGHT_FLANK land at the exact same
# span as this file's own "Int1 gRNA" feature) — used only to feed the in-app
# Vector Viewer, same reasoning as the Cas9 GenBank twin.
CPF1_GENBANK_TEMPLATE_PATH = os.path.join(_ASSETS_DIR, "cpf1_grna_template_v2.gbk")
CPF1_GENBANK_OLD_GUIDE_NOTE = "Int1 gRNA"

# Cas9 template's fixed flanks — last 20bp of the HH ribozyme, and first
# 20bp of the tracrRNA scaffold — verified against a real "Template Cas9
# gRNA.dna" (7946bp, guide feature named "gRNA ironman").
CAS9_TEMPLATE_PATH = os.path.join(_ASSETS_DIR, "cas9_grna_template.dna")
CAS9_LEFT_FLANK = "ACGAAACGAGTAAGCTCGTC"
CAS9_RIGHT_FLANK = "GTTTTAGAGCTAGAAATAGC"
CAS9_OLD_FEATURE_ATTR = 'name="gRNA ironman"'

# Plain-GenBank twin of the same Cas9 template, byte-identical in sequence
# (verified) — used only to feed the in-app Vector Viewer (seqviz can't read
# this app's generated .dna files, but reads GenBank text fine), never for
# the actual .dna download.
CAS9_GENBANK_TEMPLATE_PATH = os.path.join(_ASSETS_DIR, "cas9_grna_template.gbk")
CAS9_GENBANK_OLD_GUIDE_NOTE = "gRNA ironman"

# CAS9_LEFT_FLANK is only the LAST 20bp of the 37bp HH ribozyme body
# (cassette_service.HH_FIXED) — the guide-dependent RC linker sits before
# the ribozyme's own start, not before this flank, so the gap between the
# two (computed from the same real constants build_grna_cassette uses, not
# a separate hardcoded number) is needed to locate it correctly.
_CAS9_RC6_GAP_BEFORE_LEFT_FLANK = len(cassette_service.HH_FIXED) - len(CAS9_LEFT_FLANK)

# Alternative resistance markers, swapped in for the template's own KanR CDS
# (found by feature name, not a hardcoded position — the same logic works
# for both templates even though KanR sits at a different absolute position
# in each). None of these are the same length as KanR (816bp), so unlike the
# guide swap above, this one has to shift every feature/primer coordinate
# that falls after the marker. "kanamycin" (the default) needs no swap at
# all — it's already the template's own marker.
_ZEOR_GENE = "ATGGCCAAGTTGACCAGTGCCGTTCCGGTGCTCACCGCGCGCGACGTCGCCGGAGCGGTCGAGTTCTGGACCGACCGGCTCGGGTTCTCCCGGGACTTCGTGGAGGACGACTTCGCCGGTGTGGTCCGGGACGACGTGACCCTGTTCATCAGCGCGGTCCAGGACCAGGTGGTGCCGGACAACACCCTGGCCTGGGTGTGGGTGCGCGGCCTGGACGAGCTGTACGCCGAGTGGTCGGAGGTCGTGTCCACGAACTTCCGGGACGCCTCCGGGCCGGCCATGACCGAGATCGGCGAGCAGCCGTGGGGGCGGGAGTTCGCCCTGCGCGACCCGGCCGGCAACTGCGTGCACTTCGTGGCCGAGGAGCAGGACTGA"

# hph (hygromycin B phosphotransferase), 1029bp — a deliberate variant of
# the standard hph gene with one extra codon (GGT, Gly) inserted right after
# the start Met (ATG-GGT-AAAAAG... instead of ATG-AAAAAG...), per an
# intentional user modification — not the plain wild-type gene.
_HYGR_GENE = "ATGGGTAAAAAGCCTGAACTCACCGCGACGTCTGTCGAGAAGTTTCTGATCGAAAAGTTCGACAGCGTCTCCGACCTGATGCAGCTCTCGGAGGGCGAAGAATCTCGTGCTTTCAGCTTCGATGTAGGAGGGCGTGGATATGTCCTGCGGGTAAATAGCTGCGCCGATGGTTTCTACAAAGATCGTTATGTTTATCGGCACTTTGCATCGGCCGCGCTCCCGATTCCGGAAGTGCTTGACATTGGGGAATTCAGCGAGAGCCTGACCTATTGCATCTCCCGCCGTGCACAGGGTGTCACGTTGCAAGACCTGCCTGAAACCGAACTGCCCGCTGTTCTGCAGCCGGTCGCGGAGGCCATGGATGCGATCGCTGCGGCCGATCTTAGCCAGACGAGCGGGTTCGGCCCATTCGGACCGCAAGGAATCGGTCAATACACTACATGGCGTGATTTCATATGCGCGATTGCTGATCCCCATGTGTATCACTGGCAAACTGTGATGGACGACACCGTCAGTGCGTCCGTCGCGCAGGCTCTCGATGAGCTGATGCTTTGGGCCGAGGACTGCCCCGAAGTCCGGCACCTCGTGCACGCGGATTTCGGCTCCAACAATGTCCTGACGGACAATGGCCGCATAACAGCGGTCATTGACTGGAGCGAGGCGATGTTCGGGGATTCCCAATACGAGGTCGCCAACATCTTCTTCTGGAGGCCGTGGTTGGCTTGTATGGAGCAGCAGACGCGCTACTTCGAGCGGAGGCATCCGGAGCTTGCAGGATCGCCGCGGCTCCGGGCGTATATGCTCCGCATTGGTCTTGACCAACTCTATCAGAGCTTGGTTGACGGCAATTTCGATGATGCAGCTTGGGCGCAGGGTCGATGCGACGCAATCGTCCGATCCGGAGCCGGGACTGTCGGGCGTACACAAATCGCCCGCAGAAGCGCGGCCGTCTGGACCGATGGCTGTGTAGAAGTACTCGCCGATAGTGGAAACCGACGCCCCAGCACTCGTCCGAGGGCAAAGGAATAA"

ANTIBIOTIC_MARKERS = {
    "kanamycin": None,
    "zeocin": ("ZeoR", _ZEOR_GENE),
    "hygromycin": ("HygR", _HYGR_GENE),
}


def _swap_resistance_marker(data: bytes, new_name: str, new_gene: str) -> bytes:
    """Replaces the plasmid's own KanR CDS with a different resistance gene
    of a possibly different length. Verified against both real templates:
    nothing else overlaps KanR's own span in either one, so no primer ever
    needs dropping — only shifting. Feature/primer coordinates are matched
    and shifted via plain regex substitution (same style as the rest of
    this file), not a full XML parse."""
    blocks = _parse_blocks(data)
    features_xml = dict(blocks)[10].decode("utf-8")

    m = re.search(r'name="KanR"[^>]*>\s*<Segment range="(\d+)-(\d+)"', features_xml)
    if not m:
        raise RuntimeError("Could not find the template's KanR feature")
    old_start, old_end = int(m.group(1)), int(m.group(2))
    delta = len(new_gene) - (old_end - old_start + 1)

    def _shift_range(match):
        start, end = int(match.group(1)), int(match.group(2))
        if start > old_end:
            start, end = start + delta, end + delta
        return f'range="{start}-{end}"'

    def _shift_loc(attr):
        def _sub(match):
            start, end = int(match.group(1)), int(match.group(2))
            if start > old_end:
                start, end = start + delta, end + delta
            return f'{attr}="{start}-{end}"'
        return _sub

    new_blocks = []
    for btype, content in blocks:
        if btype == 0:
            flag = content[:1]
            seq = content[1:].decode("ascii")
            seq = seq[:old_start - 1] + new_gene + seq[old_end:]
            content = flag + seq.encode("ascii")
        elif btype == 10:
            xml = features_xml.replace('name="KanR"', f'name="{new_name}"', 1)
            # Resize the marker's own range to the new gene's length first
            # (its start doesn't move) — then shift every OTHER range that
            # falls after the old KanR's own end.
            xml = xml.replace(
                f'range="{old_start}-{old_end}"',
                f'range="{old_start}-{old_start + len(new_gene) - 1}"', 1,
            )
            xml = re.sub(r'range="(\d+)-(\d+)"', _shift_range, xml)
            content = xml.encode("utf-8")
        elif btype == 5:
            xml = content.decode("utf-8")
            xml = re.sub(r'location="(\d+)-(\d+)"', _shift_loc("location"), xml)
            xml = re.sub(r'hybridizedRange="(\d+)-(\d+)"', _shift_loc("hybridizedRange"), xml)
            content = xml.encode("utf-8")
        new_blocks.append((btype, content))

    return _rebuild_blocks(new_blocks)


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


def _validate_protospacer(protospacer: str, expected_len: int) -> str:
    protospacer = protospacer.strip().upper()
    if len(protospacer) != expected_len:
        raise ValueError(f"Protospacer must be exactly {expected_len}bp, got {len(protospacer)}")
    if not re.fullmatch(r"[ACGT]{%d}" % expected_len, protospacer):
        raise ValueError("Protospacer must contain only A/C/G/T")
    return protospacer


def _build_from_template(
    template_path: str, left_flank: str, right_flank: str, old_feature_attr: str,
    protospacer: str, expected_len: int, guide_name: str, rc6_len: int = 0, rc6_gap: int = 0,
) -> bytes:
    """rc6_len > 0 (Cas9 only): the template also has a guide-dependent RC
    linker — the reverse complement of the guide's own first rc6_len bases,
    letting the HH ribozyme fold and self-cleave precisely at the new
    protospacer's start — sitting `rc6_gap` bases before left_flank's own
    start (left_flank itself starts partway INTO the ribozyme body, not at
    this linker, so the protospacer-slot search below never touches it on
    its own); patched here as a second, independent same-length
    substitution earlier in the sequence."""
    protospacer = _validate_protospacer(protospacer, expected_len)

    with open(template_path, "rb") as f:
        blocks = _parse_blocks(f.read())

    # Both set while patching block 0 below, then used to patch block 5 —
    # the template's own saved Primers list has the ORIGINAL guide's
    # sequence baked into it verbatim (as-is, reverse-complemented, and/or
    # just its first rc6_len bases, wherever a primer actually binds across
    # that region), and swapping the sequence in block 0 doesn't touch that
    # separate list at all. Without this, those primers keep showing
    # whatever guide the template was last built with instead of the new one.
    old_protospacer = None
    old_rc6 = None

    new_blocks = []
    for btype, content in blocks:
        if btype == 0:
            flag = content[:1]
            seq = content[1:].decode("ascii")
            seq_upper = seq.upper()
            left_flank_start = seq_upper.find(left_flank)
            if left_flank_start == -1:
                raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
            left_end = left_flank_start + len(left_flank)
            right_start = seq_upper.find(right_flank, left_end)
            if right_start == -1:
                raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
            if right_start - left_end != expected_len:
                raise RuntimeError(f"Template's protospacer slot is {right_start - left_end}bp, expected {expected_len}bp")
            old_protospacer = seq[left_end:right_start]

            if rc6_len:
                rc6_end = left_flank_start - rc6_gap
                rc6_start = rc6_end - rc6_len
                if rc6_start < 0:
                    raise RuntimeError("Could not locate the template's ribozyme RC-linker region")
                old_rc6 = seq[rc6_start:rc6_end]
                new_rc6 = str(Seq(protospacer[:rc6_len]).reverse_complement())
                seq = (seq[:rc6_start] + new_rc6 + seq[rc6_end:left_end]
                       + protospacer + seq[right_start:])
            else:
                seq = seq[:left_end] + protospacer + seq[right_start:]
            content = flag + seq.encode("ascii")
        elif btype == 10:
            xml = content.decode("utf-8")
            xml = xml.replace(old_feature_attr, f"name={quoteattr(guide_name)}")
            content = xml.encode("utf-8")
        elif btype == 5 and old_protospacer is not None:
            # Same length in/out throughout, so only sequence text changes —
            # every BindingSite's location/hybridizedRange numbers are still
            # correct as-is. All replacements run in a single pass (rather
            # than chained .replace() calls) so none can accidentally match
            # something an earlier one just inserted, and longest-candidate-
            # first so a full protospacer match always wins over the shorter
            # standalone rc6 one at the same starting position.
            old_protospacer_rc = str(Seq(old_protospacer).reverse_complement())
            new_protospacer_rc = str(Seq(protospacer).reverse_complement())
            replacements = {old_protospacer: protospacer, old_protospacer_rc: new_protospacer_rc}
            if old_rc6 is not None:
                replacements[old_protospacer[:len(old_rc6)]] = protospacer[:len(old_rc6)]
            pattern = re.compile("|".join(re.escape(k) for k in sorted(replacements, key=len, reverse=True)))
            xml = content.decode("utf-8")
            xml = pattern.sub(lambda m: replacements[m.group(0)], xml)
            content = xml.encode("utf-8")
        new_blocks.append((btype, content))

    return _rebuild_blocks(new_blocks)


def _resolve_antibiotic(antibiotic: str):
    try:
        return ANTIBIOTIC_MARKERS[antibiotic]
    except KeyError:
        raise ValueError(
            f"Unknown antibiotic '{antibiotic}' — choose one of {', '.join(ANTIBIOTIC_MARKERS)}"
        )


def build_dna_file(protospacer_23: str, guide_name: str, antibiotic: str = "kanamycin") -> bytes:
    """Cpf1/PRISM-2 — 23bp protospacer, "Int1 gRNA cpf1 final" template."""
    data = _build_from_template(
        CPF1_TEMPLATE_PATH, CPF1_LEFT_FLANK, CPF1_RIGHT_FLANK, CPF1_OLD_FEATURE_ATTR,
        protospacer_23, 23, guide_name,
    )
    marker = _resolve_antibiotic(antibiotic)
    return _swap_resistance_marker(data, *marker) if marker else data


def build_cas9_dna_file(protospacer_20: str, guide_name: str, antibiotic: str = "kanamycin") -> bytes:
    """Cas9/PRISM-1 — 20bp protospacer, "Template Cas9 gRNA" template."""
    data = _build_from_template(
        CAS9_TEMPLATE_PATH, CAS9_LEFT_FLANK, CAS9_RIGHT_FLANK, CAS9_OLD_FEATURE_ATTR,
        protospacer_20, 20, guide_name, rc6_len=6, rc6_gap=_CAS9_RC6_GAP_BEFORE_LEFT_FLANK,
    )
    marker = _resolve_antibiotic(antibiotic)
    return _swap_resistance_marker(data, *marker) if marker else data


def _parse_cas9_dna_primers() -> list:
    """The Cas9 template's own saved Primers list (945/1416/1417/1418 in the
    real file, visible in SnapGene's Primers panel) — SnapGene keeps these in
    a binary block (block 5) separate from the sequence's own Features
    table, the same block _build_from_template already patches for the .dna
    guide swap. A plain GenBank export of the template drops this list
    entirely (verified: zero primer_bind features in the .gbk SnapGene
    itself exported) even though the .dna file still shows them — parsed
    back out of the .dna here so the GenBank output can carry them too."""
    with open(CAS9_TEMPLATE_PATH, "rb") as f:
        blocks = _parse_blocks(f.read())
    xml = dict(blocks)[5].decode("utf-8")
    primers = []
    for m in re.finditer(
        r'<Primer[^>]*name="([^"]*)"[^>]*sequence="([^"]*)"[^>]*>.*?'
        r'<BindingSite location="(\d+)-(\d+)" boundStrand="(\d)"[^>]*meltingTemperature="(\d+)"',
        xml, re.DOTALL,
    ):
        name, sequence, start, end, bound_strand, tm = m.groups()
        primers.append({
            "name": name, "sequence": sequence,
            "start": int(start), "end": int(end),
            "strand": -1 if bound_strand == "1" else 1,
            "tm": tm,
        })
    return primers


def _primer_bind_feature(name: str, start: int, end: int, strand: int, tm=None) -> SeqFeature:
    """start/end are the standard Biopython convention (0-based, half-open —
    same as a plain Python slice), regardless of what convention the
    primer's original source data used — callers reading from a different
    convention (e.g. the .dna's own BindingSite locations, see
    _load_cas9_genbank_record) convert to this one before calling.

    The sequence itself is intentionally NOT baked into the note as text —
    GenBank format wraps a long qualifier value across multiple lines at a
    fixed column width with no regard for word boundaries, which silently
    corrupts an embedded base-call string with a stray space if the wrap
    happens to land inside it (verified for a 63-68bp primer). The primer's
    own location on record.seq is always the exact, never-wrapped source of
    truth for its sequence instead — and since that's the freshly guide-
    swapped sequence by the time these features are attached in
    build_cas9_genbank_file, it never goes stale the way a baked-in text
    copy would."""
    qualifiers = {"label": [name]}
    if tm is not None:
        qualifiers["note"] = [f"Tm: {tm}C"]
    return SeqFeature(FeatureLocation(start, end, strand=strand), type="primer_bind", qualifiers=qualifiers)


def _load_snapgene_exported_genbank(path: str, locus_name: str):
    """Bio.SeqIO's GenBank parser rejects the LOCUS line SnapGene itself
    writes on export (name has a space, molecule type is "ds-DNA") — that's
    the only part that doesn't fit the strict INSDC layout the parser
    expects, so only that one line is rewritten (length/topology/date
    preserved) before handing the rest of the file to Biopython untouched."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    m = re.search(r"(\d+) bp", lines[0])
    topology = "circular" if "circular" in lines[0] else "linear"
    lines[0] = f"LOCUS       {locus_name}      {m.group(1)} bp    DNA     {topology} SYN 01-JAN-2026"
    return SeqIO.read(io.StringIO("\n".join(lines)), "genbank")


def _load_cas9_genbank_record():
    record = _load_snapgene_exported_genbank(CAS9_GENBANK_TEMPLATE_PATH, "Cas9_gRNA_Template")
    for p in _parse_cas9_dna_primers():
        # Unlike block 10's own Segment ranges (1-based-inclusive on both
        # ends, matching GenBank's own convention directly), block 5's
        # BindingSite "location" attribute is 0-based on both ends —
        # verified against the real template: SnapGene's own Primers panel
        # displays each of these binding sites exactly one position higher,
        # on both ends, than what's actually stored in the XML. +1 on the
        # end converts it to _primer_bind_feature's own half-open convention.
        record.features.append(_primer_bind_feature(p["name"], p["start"], p["end"] + 1, p["strand"], p["tm"]))
    return record


def build_cas9_genbank_file(protospacer_20: str, guide_name: str, antibiotic: str = "kanamycin", primers: list = None) -> bytes:
    """Same guide/antibiotic substitution as build_cas9_dna_file, applied to
    the plain-GenBank twin of the same template instead — for feeding the
    in-app Vector Viewer (seqviz can't read this app's generated .dna files,
    but reads GenBank text fine); never used for the actual .dna download.

    `primers`, if given, is the run's own locked Primer Set (each a
    {"name", "sequence"} dict, already carrying whatever name the user
    renamed it to) — replaces the template's own stale saved primers
    (945/1416/1417/1418, which describe the TEMPLATE's original guide's
    binding sites, not necessarily this run's actual designed ones: a
    Confirmation Primer's anchor length varies with target-Tm mode, and the
    user can rename or add primers) entirely, rather than coexisting with
    them."""
    protospacer = _validate_protospacer(protospacer_20, 20)
    record = _load_cas9_genbank_record()
    seq = str(record.seq).upper()

    left_start = seq.find(CAS9_LEFT_FLANK)
    if left_start == -1:
        raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
    left_end = left_start + len(CAS9_LEFT_FLANK)
    right_start = seq.find(CAS9_RIGHT_FLANK, left_end)
    if right_start == -1:
        raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
    if right_start - left_end != 20:
        raise RuntimeError(f"Template's protospacer slot is {right_start - left_end}bp, expected 20bp")

    rc6_end = left_start - _CAS9_RC6_GAP_BEFORE_LEFT_FLANK
    rc6_start = rc6_end - 6
    if rc6_start < 0:
        raise RuntimeError("Could not locate the template's ribozyme RC-linker region")
    new_rc6 = str(Seq(protospacer[:6]).reverse_complement())
    seq = (seq[:rc6_start] + new_rc6 + seq[rc6_end:left_end]
           + protospacer + seq[right_start:])
    # The saved primers restored by _load_cas9_genbank_record (945/1416/
    # 1417/1418) derive their own sequence from this same location on
    # record.seq rather than a baked-in text copy, so they automatically
    # pick up the new guide above with nothing further to patch here.

    for feature in record.features:
        notes = feature.qualifiers.get("note")
        if notes and notes[0] == CAS9_GENBANK_OLD_GUIDE_NOTE:
            notes[0] = guide_name
            break

    marker = _resolve_antibiotic(antibiotic)
    if marker:
        new_name, new_gene = marker
        marker_feature = next(
            (f for f in record.features
             if f.type == "CDS" and f.qualifiers.get("note", [None])[0] == "KanR"),
            None,
        )
        if marker_feature is None:
            raise RuntimeError("Could not find the template's KanR feature")
        old_start, old_end = int(marker_feature.location.start), int(marker_feature.location.end)
        delta = len(new_gene) - (old_end - old_start)
        seq = seq[:old_start] + new_gene + seq[old_end:]

        marker_feature.location = FeatureLocation(old_start, old_start + len(new_gene), strand=marker_feature.location.strand)
        marker_feature.qualifiers["note"][0] = new_name
        if "translation" in marker_feature.qualifiers:
            marker_feature.qualifiers["translation"] = [str(Seq(new_gene).translate(to_stop=True))]

        for feature in record.features:
            if feature is marker_feature or int(feature.location.start) < old_end:
                continue
            feature.location = FeatureLocation(
                int(feature.location.start) + delta, int(feature.location.end) + delta,
                strand=feature.location.strand,
            )

    if primers is not None:
        record.features = [f for f in record.features if f.type != "primer_bind"]
        for p in primers:
            sequence = p["sequence"].strip().upper()
            if not sequence:
                continue
            idx = seq.find(sequence)
            strand = 1
            if idx == -1:
                idx = seq.find(str(Seq(sequence).reverse_complement()))
                strand = -1
            if idx == -1:
                continue  # doesn't bind this plasmid — skip rather than fail the whole build
            record.features.append(_primer_bind_feature(p["name"], idx, idx + len(sequence), strand))

    record.seq = Seq(seq)
    record.id = record.name = re.sub(r"[^A-Za-z0-9_.-]+", "_", guide_name).strip("_")[:16] or "gRNA"

    buf = io.StringIO()
    SeqIO.write(record, buf, "genbank")
    return buf.getvalue().encode("utf-8")


def build_cpf1_genbank_file(protospacer_23: str, guide_name: str, antibiotic: str = "kanamycin", primers: list = None) -> bytes:
    """Cpf1 twin of build_cas9_genbank_file (see there for the full
    reasoning) — same guide/antibiotic/primer substitution, applied to
    CPF1_GENBANK_TEMPLATE_PATH instead. No ribozyme RC-linker to patch here,
    unlike Cas9 (build_dna_file's Cpf1 path has none either) — plain
    flanked-slot swap only. This file's LOCUS line is already a valid,
    Biopython-parseable name (unlike the Cas9 GenBank twin's SnapGene-export
    LOCUS line), so it loads directly with no rewrite step first.
    """
    protospacer = _validate_protospacer(protospacer_23, 23)
    record = SeqIO.read(CPF1_GENBANK_TEMPLATE_PATH, "genbank")
    seq = str(record.seq).upper()

    left_start = seq.find(CPF1_LEFT_FLANK)
    if left_start == -1:
        raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
    left_end = left_start + len(CPF1_LEFT_FLANK)
    right_start = seq.find(CPF1_RIGHT_FLANK, left_end)
    if right_start == -1:
        raise RuntimeError("Could not locate the template's guide RNA anchor sequence")
    if right_start - left_end != 23:
        raise RuntimeError(f"Template's protospacer slot is {right_start - left_end}bp, expected 23bp")

    seq = seq[:left_end] + protospacer + seq[right_start:]

    for feature in record.features:
        notes = feature.qualifiers.get("note")
        if notes and notes[0] == CPF1_GENBANK_OLD_GUIDE_NOTE:
            notes[0] = guide_name
            break

    marker = _resolve_antibiotic(antibiotic)
    if marker:
        new_name, new_gene = marker
        marker_feature = next(
            (f for f in record.features
             if f.type == "CDS" and f.qualifiers.get("note", [None])[0] == "KanR"),
            None,
        )
        if marker_feature is None:
            raise RuntimeError("Could not find the template's KanR feature")
        old_start, old_end = int(marker_feature.location.start), int(marker_feature.location.end)
        delta = len(new_gene) - (old_end - old_start)
        seq = seq[:old_start] + new_gene + seq[old_end:]

        marker_feature.location = FeatureLocation(old_start, old_start + len(new_gene), strand=marker_feature.location.strand)
        marker_feature.qualifiers["note"][0] = new_name
        if "translation" in marker_feature.qualifiers:
            marker_feature.qualifiers["translation"] = [str(Seq(new_gene).translate(to_stop=True))]

        for feature in record.features:
            if feature is marker_feature or int(feature.location.start) < old_end:
                continue
            feature.location = FeatureLocation(
                int(feature.location.start) + delta, int(feature.location.end) + delta,
                strand=feature.location.strand,
            )

    if primers is not None:
        record.features = [f for f in record.features if f.type != "primer_bind"]
        for p in primers:
            sequence = p["sequence"].strip().upper()
            if not sequence:
                continue
            idx = seq.find(sequence)
            strand = 1
            if idx == -1:
                idx = seq.find(str(Seq(sequence).reverse_complement()))
                strand = -1
            if idx == -1:
                continue  # doesn't bind this plasmid — skip rather than fail the whole build
            record.features.append(_primer_bind_feature(p["name"], idx, idx + len(sequence), strand))

    record.seq = Seq(seq)
    record.id = record.name = re.sub(r"[^A-Za-z0-9_.-]+", "_", guide_name).strip("_")[:16] or "gRNA"

    buf = io.StringIO()
    SeqIO.write(record, buf, "genbank")
    return buf.getvalue().encode("utf-8")


def _load_raw_genbank_text(path: str) -> str:
    """The 4 chromosome files are already valid, unmodified NCBI GenBank
    (unlike the SnapGene-exported templates above), so they're served as-is
    rather than round-tripped through Biopython."""
    with open(path, encoding="utf-8") as f:
        return f.read()


def _record_to_genbank_text(record) -> str:
    buf = io.StringIO()
    SeqIO.write(record, buf, "genbank")
    return buf.getvalue()


# Raw (unmodified) templates the Vector Viewer's own "Template" picker can
# load directly, keyed by the slug used in the API path. Only cas9-delta
# supports the Plug guide/antibiotic build (build_cas9_genbank_file) — the
# others are viewing-only, for files too large to comfortably hand-carry
# through the app any other way.
VIEWER_TEMPLATES = {
    "cas9-delta": ("Cas9-gRNA-Template-Delta", lambda: _record_to_genbank_text(_load_cas9_genbank_record())),
    "cpf1-v2": ("Cpf1-gRNA-Template-v2", lambda: _load_raw_genbank_text(os.path.join(_ASSETS_DIR, "cpf1_grna_template_v2.gbk"))),
    "chromosome-1": ("Chromosome-1", lambda: _load_raw_genbank_text(os.path.join(_ASSETS_DIR, "chromosome1.gb"))),
    "chromosome-2": ("Chromosome-2", lambda: _load_raw_genbank_text(os.path.join(_ASSETS_DIR, "chromosome2.gb"))),
    "chromosome-3": ("Chromosome-3", lambda: _load_raw_genbank_text(os.path.join(_ASSETS_DIR, "chromosome3.gb"))),
    "chromosome-4": ("Chromosome-4", lambda: _load_raw_genbank_text(os.path.join(_ASSETS_DIR, "chromosome4.gb"))),
}


def list_viewer_templates() -> list:
    return [{"key": key, "label": label} for key, (label, _loader) in VIEWER_TEMPLATES.items()]


def load_viewer_template_genbank_text(key: str) -> str:
    try:
        _label, loader = VIEWER_TEMPLATES[key]
    except KeyError:
        raise ValueError(f"Unknown template '{key}' — choose one of {', '.join(VIEWER_TEMPLATES)}")
    return loader()
