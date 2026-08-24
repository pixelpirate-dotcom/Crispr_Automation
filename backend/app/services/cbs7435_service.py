"""Local search against CBS 7435's own genome.

NCBI's public BLAST "nt" database does NOT include CBS 7435's chromosome
assemblies — verified live: a real CBS 7435 gene fragment (DIC1-1, from
chromosome 4) returns zero BLAST hits even when the search is restricted to
its own source accession. Individually-submitted CBS 7435 gene records (like
the old GAS1 submission, DQ444263.1) do show up in "nt", but the bulk
chromosome assemblies most genes actually live in don't. So instead of
relying on NCBI's BLAST for this, the 4 chromosomes + mitochondrion are
fetched once and cached locally, and a pasted sequence is searched against
them directly here: a handful of short "anchor" k-mers from the query are
located via plain substring search (fast, exact, no index needed for a
~9.4Mb genome), which pins down a candidate region; a real local alignment
against just that small window then gives precise boundaries and %identity.
"""
import os
from typing import Optional

from Bio.Align import PairwiseAligner
from Bio.Seq import Seq

from .. import config
from . import ncbi_service

# The 4 nuclear chromosomes + mitochondrion making up the CBS 7435 genome —
# verified live via NCBI esearch/esummary (db=nuccore, "CBS 7435" AND
# chromosome[Title], plus the mitochondrion record referenced from a BLAST
# hit description).
CBS7435_RECORDS = [
    ("FR839628.1", "1"),
    ("FR839629.1", "2"),
    ("FR839630.1", "3"),
    ("FR839631.1", "4"),
    ("FR839632.1", "mitochondrion"),
]
_CHROMOSOME_BY_ACCESSION = dict(CBS7435_RECORDS)

_genome_cache: Optional[dict] = None  # {accession: sequence}, lazy-loaded once per process

_ANCHOR_LEN = 24
_ANCHOR_STRIDE = 40
_WINDOW_MARGIN = 200


def _cache_path(accession: str) -> str:
    return os.path.join(config.CBS7435_DIR, f"{accession}.fasta")


def _ensure_cached() -> None:
    os.makedirs(config.CBS7435_DIR, exist_ok=True)
    for accession, _ in CBS7435_RECORDS:
        path = _cache_path(accession)
        if os.path.exists(path):
            continue
        result = ncbi_service.fetch_by_accession(accession)
        with open(path, "w") as f:
            f.write(result["sequence"])


def _load_genome() -> dict:
    global _genome_cache
    if _genome_cache is not None:
        return _genome_cache
    _ensure_cached()
    genome = {}
    for accession, _ in CBS7435_RECORDS:
        with open(_cache_path(accession)) as f:
            genome[accession] = f.read().strip().upper()
    _genome_cache = genome
    return genome


def _anchor_kmers(seq: str):
    if len(seq) < _ANCHOR_LEN:
        return [(0, seq)]
    anchors = []
    pos = 0
    while pos + _ANCHOR_LEN <= len(seq):
        anchors.append((pos, seq[pos:pos + _ANCHOR_LEN]))
        pos += _ANCHOR_STRIDE
    return anchors


def _find_candidate_window(query: str, genome: dict):
    """Seed step: try each anchor k-mer against every chromosome with a
    plain substring search until one hits, giving a candidate window to
    actually align against — much cheaper than aligning the whole genome."""
    for query_offset, anchor in _anchor_kmers(query):
        for accession, chrom_seq in genome.items():
            hit_pos = chrom_seq.find(anchor)
            if hit_pos == -1:
                continue
            genome_start_estimate = hit_pos - query_offset
            window_start = max(0, genome_start_estimate - _WINDOW_MARGIN)
            window_end = min(len(chrom_seq), genome_start_estimate + len(query) + _WINDOW_MARGIN)
            return accession, window_start, window_end
    return None


def _local_align(query: str, window: str) -> dict:
    aligner = PairwiseAligner()
    aligner.mode = "local"
    aligner.match_score = 2
    aligner.mismatch_score = -1
    aligner.open_gap_score = -3
    aligner.extend_gap_score = -0.5
    alignment = aligner.align(query, window)[0]
    q_blocks, t_blocks = alignment.aligned
    if len(t_blocks) == 0:
        return {"target_start": None, "target_end": None, "identity_pct": 0.0, "coverage_pct": 0.0}

    aligned_len = 0
    identical = 0
    for (q0, q1), (t0, t1) in zip(q_blocks, t_blocks):
        aligned_len += q1 - q0
        identical += sum(1 for a, b in zip(query[q0:q1], window[t0:t1]) if a == b)

    return {
        "target_start": t_blocks[0][0],
        "target_end": t_blocks[-1][1],
        "identity_pct": round(100 * identical / aligned_len, 1) if aligned_len else 0.0,
        "coverage_pct": round(100 * aligned_len / len(query), 1) if query else 0.0,
    }


def find_in_cbs7435(sequence: str, min_identity_pct: float = 80.0) -> Optional[dict]:
    """Searches a pasted sequence (tried both as given and reverse
    complemented) against CBS 7435's own cached genome. Returns the best
    match's accession/chromosome/coordinates/identity, or None if nothing
    reaches min_identity_pct."""
    genome = _load_genome()
    query = sequence.strip().upper()
    query_rc = str(Seq(query).reverse_complement())

    best = None
    for q, strand in ((query, "plus"), (query_rc, "minus")):
        found = _find_candidate_window(q, genome)
        if not found:
            continue
        accession, window_start, window_end = found
        window_seq = genome[accession][window_start:window_end]
        aln = _local_align(q, window_seq)
        if aln["target_start"] is None:
            continue
        result = {
            "accession": accession,
            "chromosome": _CHROMOSOME_BY_ACCESSION[accession],
            "strand": strand,
            # int()/float() here: Bio.Align's aligned coordinates come back
            # as numpy scalar types, which Pydantic response validation
            # doesn't reliably accept as plain int/float.
            "start": int(window_start + aln["target_start"] + 1),  # 1-based genomic coordinate
            "end": int(window_start + aln["target_end"]),
            "identity_pct": float(aln["identity_pct"]),
            "coverage_pct": float(aln["coverage_pct"]),
        }
        if best is None or result["identity_pct"] > best["identity_pct"]:
            best = result

    if best is None or best["identity_pct"] < min_identity_pct:
        return None
    return best
