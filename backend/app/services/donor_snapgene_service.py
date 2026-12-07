"""Builds a GenBank (.gb) file for a Step 9 homology-arm donor construct —
sequence + named-segment features (arms/insert/backbone, with pUC19
landmarks auto-detected) + every Outer/Junction primer actually designed
for it, as primer_bind features.

Previously this wrote a from-scratch SnapGene binary .dna file (hand-rolled
blocks: cookie/sequence/AdditionalSequenceProperties/features/primers).
That worked for sequence, features and primers, but restriction-enzyme cut
sites never showed up when opened in SnapGene — real SnapGene files carry
extra binary blocks (types 2/3/13) holding a precomputed enzyme-site cache,
and a from-scratch file has no way to populate those correctly (block 13
in particular turns out to just store the name of the last-selected enzyme
filter, e.g. "All Commercial" — not actual computed sites — so even a
byte-identical copy of it doesn't help). GenBank has no such cache: SnapGene
(and every other viewer) always computes restriction sites live from the
sequence itself, so switching output formats sidesteps the problem
entirely instead of trying to reverse-engineer an undocumented binary
cache format.
"""
import io
import re

from Bio.Seq import Seq
from Bio.SeqFeature import CompoundLocation, FeatureLocation, SeqFeature
from Bio.SeqRecord import SeqRecord
from Bio import SeqIO

from . import tm_service

# Well-known, public-domain pUC19 landmarks (AmpR, ori, lac promoter, M13
# sequencing sites, etc.) — extracted from the real "C11 ERV29 in pUC19
# Homology for rad52" reference file at its own annotated coordinates.
# These are standard, sequence-identifiable elements, not something we can
# derive generically for an arbitrary user-supplied vector — so rather than
# assuming every backbone IS pUC19, each one is only added if its exact
# sequence is actually found within the backbone the user pasted in.
_PUC19_FEATURES = [
    ("AmpR", "CDS", "#ccffcc",
     "CACCCAGAAACGCTGGTGAAAGTAAAAGATGCTGAAGATCAGTTGGGTGCACGAGTGGGTTACATCGAACTGGATCTCAACAGCGGTAAGATCCTTGAGAGTTTTCGCCCCGAAGAACGTTTTCCAATGATGAGCACTTTTAAAGTTCTGCTATGTGGCGCGGTATTATCCCGTATTGACGCCGGGCAAGAGCAACTCGGTCGCCGCATACACTATTCTCAGAATGACTTGGTTGAGTACTCACCAGTCACAGAAAAGCATCTTACGGATGGCATGACAGTAAGAGAATTATGCAGTGCTGCCATAACCATGAGTGATAACACTGCGGCCAACTTACTTCTGACAACGATCGGAGGACCGAAGGAGCTAACCGCTTTTTTGCACAACATGGGGGATCATGTAACTCGCCTTGATCGTTGGGAACCGGAGCTGAATGAAGCCATACCAAACGACGAGCGTGACACCACGATGCCTGTAGCAATGGCAACAACGTTGCGCAAACTATTAACTGGCGAACTACTTACTCTAGCTTCCCGGCAACAATTAATAGACTGGATGGAGGCGGATAAAGTTGCAGGACCACTTCTGCGCTCGGCCCTTCCGGCTGGCTGGTTTATTGCTGATAAATCTGGAGCCGGTGAGCGTGGGTCTCGCGGTATCATTGCAGCACTGGGGCCAGATGGTAAGCCCTCCCGTATCGTAGTTATCTACACGACGGGGAGTCAGGCAACTATGGATGAACGAAATAGACAGATCGCTGAGATAGGTGCCTCACTGATTAAGCATTGGTAA"),
    ("AmpR signal sequence", "sig_peptide", "#ccffcc",
     "ATGAGTATTCAACATTTCCGTGTCGCCCTTATTCCCTTTTTTGCGGCATTTTGCCTTCCTGTTTTTGCT"),
    ("ori", "rep_origin", "#ffff00",
     "TTGAGATCCTTTTTTTCTGCGCGTAATCTGCTGCTTGCAAACAAAAAAACCACCGCTACCAGCGGTGGTTTGTTTGCCGGATCAAGAGCTACCAACTCTTTTTCCGAAGGTAACTGGCTTCAGCAGAGCGCAGATACCAAATACTGTTCTTCTAGTGTAGCCGTAGTTAGGCCACCACTTCAAGAACTCTGTAGCACCGCCTACATACCTCGCTCTGCTAATCCTGTTACCAGTGGCTGCTGCCAGTGGCGATAAGTCGTGTCTTACCGGGTTGGACTCAAGACGATAGTTACCGGATAAGGCGCAGCGGTCGGGCTGAACGGGGGGTTCGTGCACACAGCCCAGCTTGGAGCGAACGACCTACACCGAACTGAGATACCTACAGCGTGAGCTATGAGAAAGCGCCACGCTTCCCGAAGGGAGAAAGGCGGACAGGTATCCGGTAAGCGGCAGGGTCGGAACAGGAGAGCGCACGAGGGAGCTTCCAGGGGGAAACGCCTGGTATCTTTATAGTCCTGTCGGGTTTCGCCACCTCTGACTTGAGCGTCGATTTTTGTGATGCTCGTCAGGGGGGCGGAGCCTATGGAAA"),
    ("AmpR promoter", "promoter", "#ffffff",
     "CGCGGAACCCCTATTTGTTTATTTTTCTAAATACATTCAAATATGTATCCGCTCATGAGACAATAACCCTGATAAATGCTTCAATAATATTGAAAAAGGAAGAGT"),
    ("lac promoter", "promoter", "#ffffff", "TTTACACTTTATGCTTCCGGCTCGTATGTTG"),
    ("CAP binding site", "protein_bind", "#31849b", "TAATGTGAGTTAGCTCACTCAT"),
    ("M13 fwd", "primer_bind", "#a020f0", "ACTGGCCGTCGTTTTAC"),
    ("lac operator", "protein_bind", "#31849b", "TTGTGAGCGGATAACAA"),
    ("M13 rev", "primer_bind", "#a020f0", "CAGGAAACAGCTATGAC"),
]


def _detect_backbone_features(full_seq_upper: str) -> list:
    """Auto-detects standard pUC19 elements (AmpR, ori, lac promoter, M13
    sites, etc.) if the pasted vector backbone happens to be (or contain)
    pUC19 — these are well-known, sequence-identifiable landmarks, not
    something derivable generically for an arbitrary vector, so each one is
    only added if its exact real sequence is actually found (forward or
    reverse-complement) in the assembled construct."""
    found = []
    for name, ftype, color, marker in _PUC19_FEATURES:
        marker_u = marker.upper()
        idx = full_seq_upper.find(marker_u)
        strand_len = len(marker_u)
        if idx == -1:
            rc = str(Seq(marker_u).reverse_complement())
            idx = full_seq_upper.find(rc)
        if idx != -1:
            found.append((name, idx + 1, idx + strand_len, color, ftype))
    return found


def _locate_primer(full_seq_upper: str, primer_seq: str):
    """Finds a primer's binding location in the (possibly circular) full
    sequence — tries a direct match, then reverse-complement, including
    across the circular wrap point (every Outer/Junction primer here was
    built from two ADJACENT slices of this exact assembled sequence, so a
    clean contiguous match is expected). Returns (start_1based, end_1based,
    bound_strand) — 0 = forward/direct match, 1 = reverse/RC match — or
    None if it genuinely can't be found."""
    n = len(full_seq_upper)
    wrapped = full_seq_upper + full_seq_upper[: max(0, len(primer_seq) - 1)]
    for strand, seq in ((0, primer_seq.upper()), (1, str(Seq(primer_seq).reverse_complement()).upper())):
        idx = wrapped.find(seq)
        if idx == -1:
            continue
        start0, end0 = idx, idx + len(seq) - 1
        return start0 + 1, (end0 % n) + 1, strand
    return None


def _make_location(start_1based: int, end_1based: int, strand, seq_len: int):
    """1-based inclusive start/end (SnapGene/our own convention) -> a
    Biopython location. `strand` is None (undirected — matches how the
    prior .dna generator wrote arm/insert/backbone features, with no
    direction info) or 0/1 (forward/reverse, from _locate_primer's
    boundStrand convention). Wraps as a two-part join() across the origin
    when end < start, for a primer that spans a circular construct's
    origin — same case the old code's "6899-20"-style locations covered."""
    bio_strand = None if strand is None else (1 if strand == 0 else -1)
    if start_1based <= end_1based:
        return FeatureLocation(start_1based - 1, end_1based, strand=bio_strand)
    return CompoundLocation([
        FeatureLocation(start_1based - 1, seq_len, strand=bio_strand),
        FeatureLocation(0, end_1based, strand=bio_strand),
    ])


def _feature(name: str, start: int, end: int, ftype: str, seq_len: int, color: str = None,
             strand=None, note: str = None) -> SeqFeature:
    qualifiers = {"label": [name]}
    if note:
        qualifiers["note"] = [note]
    if color:
        # SnapGene/ApE/Benchling convention for reading feature color back
        # out of a plain GenBank file — not part of the INSDC spec, but
        # widely supported, so it's the only way to keep the same
        # per-feature colors the old .dna generator's Segment color= gave.
        qualifiers["ApEinfo_fwdcolor"] = [color]
        qualifiers["ApEinfo_revcolor"] = [color]
    return SeqFeature(_make_location(start, end, strand, seq_len), type=ftype, qualifiers=qualifiers)


def _sanitize_locus_name(name: str) -> str:
    """GenBank's LOCUS line caps the name at 16 characters and disallows
    whitespace/most punctuation."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "Donor"
    return name[:16]


def _primer_display_name(primer_set, role: str, default: str) -> str:
    """Looks up a designed primer's current (possibly user-renamed) name by
    its stable role tag, falling back to the default label when the run has
    no matching entry (e.g. an older run from before roles existed)."""
    match = next((p for p in (primer_set or []) if p.get("role") == role), None)
    return match["name"] if match else default


def build_donor_genbank_file(arms: dict, primer_set: list = None) -> bytes:
    """Builds a GenBank file for a Step 9 homology-arm donor construct —
    sequence + named-segment features + every Outer/Junction primer
    actually designed for it, under whatever name the user renamed it to in
    the shared Primer Set (see _primer_display_name). The gRNA cassette's
    own primers are excluded (they belong to its own separate SnapGene file,
    Step 5). Confirmation primers ARE included, but only when there's no
    vector backbone: they bind native genomic sequence just outside each
    arm, not this construct's own arm/insert/backbone sequence — real for a
    plain linear knock-out donor (see confirmation_upstream_margin/
    confirmation_downstream_margin, added by build_confirmation_primers),
    but that genomic flanking sequence has no place inside an otherwise-
    circular vector-backbone construct, so it's left out there instead of
    stitching in something that was never part of that plasmid."""
    upstream_arm = arms["upstream_arm"]
    downstream_arm = arms["downstream_arm"]
    backbone = arms.get("vector_backbone_sequence")
    upstream_arm_name = arms.get("upstream_arm_name") or "Upstream homology arm"
    downstream_arm_name = arms.get("downstream_arm_name") or "Downstream homology arm"
    upstream_margin = "" if backbone else (arms.get("confirmation_upstream_margin") or "")
    downstream_margin = "" if backbone else (arms.get("confirmation_downstream_margin") or "")

    if arms.get("insert_parts"):
        insert_segments = [(p["name"], p["sequence"]) for p in arms["insert_parts"]]
    elif arms.get("insert_sequence"):
        insert_segments = [("Insert", arms["insert_sequence"])]
    else:
        insert_segments = []

    segments = []
    backbone_span = None
    if backbone:
        backbone_span = (1, len(backbone))
        segments.append(("Vector backbone", backbone))
    if upstream_margin:
        segments.append(("Upstream offset (confirmation primer region)", upstream_margin))
    segments.append((upstream_arm_name, upstream_arm))
    segments.extend(insert_segments)
    segments.append((downstream_arm_name, downstream_arm))
    if downstream_margin:
        segments.append(("Downstream offset (confirmation primer region)", downstream_margin))

    full_seq = "".join(seq for _, seq in segments)
    full_seq_upper = full_seq.upper()
    seq_len = len(full_seq)

    features, pos = [], 0
    for name, seq in segments:
        if name != "Vector backbone":
            features.append((name, pos + 1, pos + len(seq), "#a6acb3", "misc_feature"))
        pos += len(seq)

    if backbone:
        detected = _detect_backbone_features(full_seq_upper[: backbone_span[1]])
        if detected:
            features.extend((name, start, end, color, ftype) for name, start, end, color, ftype in detected)
        else:
            # Unrecognized vector — still mark the region so it isn't blank.
            features.append(("Vector backbone", backbone_span[0], backbone_span[1], "#a6acb3", "misc_feature"))

    primers_to_place = []
    op = arms.get("outer_primers")
    if op:
        primers_to_place.append((_primer_display_name(primer_set, "outer_fwd", "Upstream Forward Primer"), op["forward_primer"]))
        primers_to_place.append((_primer_display_name(primer_set, "outer_rev", "Downstream Reverse Primer"), op["reverse_primer"]))
    jp = arms.get("junction_primers")
    if jp:
        for i, pair in enumerate(jp["pairs"]):
            label = pair["seam_name"]
            primers_to_place.append((
                _primer_display_name(primer_set, f"junction_fwd_{i}", f"Downstream Forward ({label})"), pair["forward_primer"],
            ))
            primers_to_place.append((
                _primer_display_name(primer_set, f"junction_rev_{i}", f"Upstream Reverse ({label})"), pair["reverse_primer"],
            ))
    cp = arms.get("confirmation_primers")
    if cp and (upstream_margin or downstream_margin):
        primers_to_place.append((_primer_display_name(primer_set, "confirmation_fwd", "Locus Specific Forward Primer"), cp["forward_primer"]))
        primers_to_place.append((_primer_display_name(primer_set, "confirmation_rev", "Locus Specific Reverse Primer"), cp["reverse_primer"]))

    record_features = [
        _feature(name, start, end, ftype, seq_len, color=color)
        for name, start, end, color, ftype in features
    ]
    for name, sequence in primers_to_place:
        location = _locate_primer(full_seq_upper, sequence)
        if location is None:
            continue
        start, end, strand = location
        tm = tm_service._tm_at_conc(sequence, "q5", tm_service.POLYMERASES["q5"]["conc"])
        # The sequence itself is intentionally NOT baked into the note as
        # text — GenBank wraps a long qualifier value at a fixed column
        # width with no regard for word boundaries, which silently corrupts
        # an embedded base-call string with a stray space if the wrap lands
        # inside it (same bug found and fixed for the Cas9 template's own
        # primer_bind features). The primer's location on this record's own
        # sequence is always the exact, never-wrapped source of truth.
        record_features.append(_feature(
            name, start, end, "primer_bind", seq_len, strand=strand,
            note=f"Tm: {tm}C",
        ))

    locus_name = _sanitize_locus_name("Donor_Construct")
    record = SeqRecord(
        Seq(full_seq.upper()),
        id=locus_name,
        name=locus_name,
        description="CRISPR Flow-designed donor construct",
        features=record_features,
    )
    record.annotations["molecule_type"] = "DNA"
    record.annotations["topology"] = "circular" if backbone else "linear"
    record.annotations["organism"] = "synthetic construct"

    buf = io.StringIO()
    SeqIO.write(record, buf, "genbank")
    return buf.getvalue().encode("utf-8")
