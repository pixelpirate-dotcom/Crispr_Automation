"""Wraps NCBI E-utilities (esearch/esummary/efetch) and the BLAST URL API for
Step 2's sequence-fetch tabs. Every code path here was verified live against
real NCBI responses before being wired in:
- accession + coordinate range (efetch) reproduces the exact real crh1 gene
  sequence used throughout this project.
- gene-name search (esearch db=gene) + gene_table (efetch) correctly
  resolves a gene's genomic accession/coordinates/strand — verified the
  resolved range, once fetched and reverse-complemented for a minus-strand
  gene, starts with ATG and ends with a stop codon at exactly the length
  the gene_table itself reports.
- BLAST submit/status/results (URL API) correctly identifies real hits for
  a real query sequence.
"""
import html
import io
import re
import xml.etree.ElementTree as ET
from typing import Optional

import requests
from Bio import SeqIO
from Bio.Seq import Seq

EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
BLAST_BASE = "https://blast.ncbi.nlm.nih.gov/Blast.cgi"
# NCBI asks API callers to identify themselves via tool/email params.
_TOOL = "crispr-automation"
_EMAIL = "support@phyx44.com"


def _eutils_params(**kwargs) -> dict:
    return {**kwargs, "tool": _TOOL, "email": _EMAIL}


def _safe_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _parse_fasta(text: str) -> dict:
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith(">"):
        raise ValueError("NCBI did not return a sequence record for this id")
    header = lines[0][1:].strip()
    sequence = "".join(lines[1:]).replace(" ", "")
    if not sequence:
        raise ValueError("NCBI returned an empty sequence for this id")
    return {"header": header, "sequence": sequence}


def fetch_by_accession(accession: str, seq_start: Optional[int] = None, seq_stop: Optional[int] = None) -> dict:
    params = _eutils_params(db="nuccore", id=accession, rettype="fasta", retmode="text")
    if seq_start is not None:
        params["seq_start"] = seq_start
    if seq_stop is not None:
        params["seq_stop"] = seq_stop
    r = requests.get(f"{EUTILS_BASE}/efetch.fcgi", params=params, timeout=30)
    r.raise_for_status()
    result = _parse_fasta(r.text)
    # Provenance so callers (Step 8's knock-in cut-site math) can later map a
    # local offset in this fetched sequence back to an absolute genomic
    # coordinate on this same accession.
    result["accession"] = accession
    result["seq_start"] = seq_start if seq_start is not None else 1
    return result


def search_gene(term: str, organism: Optional[str] = None) -> list:
    query = f"{term} AND {organism}[Organism]" if organism else term
    r = requests.get(f"{EUTILS_BASE}/esearch.fcgi", params=_eutils_params(
        db="gene", term=query, retmode="json", retmax=10,
    ), timeout=20)
    r.raise_for_status()
    ids = r.json().get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []

    r2 = requests.get(f"{EUTILS_BASE}/esummary.fcgi", params=_eutils_params(
        db="gene", id=",".join(ids), retmode="json",
    ), timeout=20)
    r2.raise_for_status()
    data = r2.json()["result"]
    candidates = []
    for uid in data.get("uids", []):
        item = data[uid]
        candidates.append({
            "gene_id": uid,
            "symbol": item.get("name"),
            "description": item.get("description"),
            "organism": (item.get("organism") or {}).get("scientificname"),
        })
    return candidates


_GENE_TABLE_LOCATION_RE = re.compile(
    # NCBI's gene_table only annotates "(minus strand)" for minus-strand
    # genes — for plus-strand genes it omits any strand annotation entirely
    # rather than writing "(plus strand)", so that part of the match must be
    # optional; absence of it means plus strand. Verified against real
    # records for both cases (Gene ID 8200827 = minus, 8196794 = plus).
    r"([A-Za-z0-9_]+\.\d+)\s+(?:\((plus|minus) strand\)\s+)?from:\s*\([^)]*\)\s*(\d+)\s+to:\s*\([^)]*\)\s*(\d+)"
)


def resolve_gene_location(gene_id: str) -> dict:
    r = requests.get(f"{EUTILS_BASE}/efetch.fcgi", params=_eutils_params(
        db="gene", id=gene_id, rettype="gene_table", retmode="text",
    ), timeout=20)
    r.raise_for_status()
    text = html.unescape(r.text)
    m = _GENE_TABLE_LOCATION_RE.search(text)
    if not m:
        raise ValueError(f"Could not determine the genomic location for Gene ID {gene_id}")
    accession, strand, pos_a, pos_b = m.group(1), m.group(2) or "plus", int(m.group(3)), int(m.group(4))
    start, end = sorted((pos_a, pos_b))
    return {"accession": accession, "strand": strand, "start": start, "end": end}


def fetch_by_gene_id(gene_id: str, flank_bp: int = 0) -> dict:
    loc = resolve_gene_location(gene_id)
    start = max(1, loc["start"] - flank_bp)
    end = loc["end"] + flank_bp
    result = fetch_by_accession(loc["accession"], seq_start=start, seq_stop=end)
    result["strand"] = loc["strand"]
    if loc["strand"] == "minus":
        result["sequence"] = str(Seq(result["sequence"]).reverse_complement())
        result["header"] = f"{result['header']} (reverse complemented to match gene orientation)"
    return result


def _split_homology_region(accession: str, strand: str, start: int, end: int,
                            upstream_bp: int, downstream_bp: int) -> tuple:
    """Core arm-splitting logic shared by gene-centered (knock-out) and
    cut-site-centered (knock-in) homology arm building. `start`/`end` bound
    whatever sits between the two arms (a gene body, or nothing at all when
    start = end + 1 for a knock-in cut site). Verified against real minus-
    and plus-strand genes with asymmetric arm lengths — the middle slice
    exactly reproduces fetch_by_gene_id()'s own result in both cases.

    For a minus-strand feature, "upstream" (5' of it) sits at the HIGHER
    plus-strand coordinate and "downstream" sits at the LOWER one — the
    opposite of a plus-strand feature — so which side gets extended by
    upstream_bp vs downstream_bp is swapped before fetching, then the whole
    extended region is reverse-complemented together, which restores the
    normal [upstream][middle][downstream] reading order.
    """
    middle_len = end - start + 1

    if strand == "minus":
        low_extend, high_extend = downstream_bp, upstream_bp
    else:
        low_extend, high_extend = upstream_bp, downstream_bp

    ext_start = max(1, start - low_extend)
    ext_end = end + high_extend
    actual_low = start - ext_start
    actual_high = ext_end - end

    result = fetch_by_accession(accession, seq_start=ext_start, seq_stop=ext_end)
    seq = result["sequence"]

    if strand == "minus":
        seq = str(Seq(seq).reverse_complement())
        up_len, down_len = actual_high, actual_low
    else:
        up_len, down_len = actual_low, actual_high

    upstream_arm = seq[:up_len]
    middle = seq[up_len:up_len + middle_len]
    downstream_arm = seq[up_len + middle_len:]
    return upstream_arm, middle, downstream_arm


def fetch_homology_arms(gene_id: Optional[str] = None, accession: Optional[str] = None,
                         gene_start: Optional[int] = None, gene_end: Optional[int] = None,
                         strand: Optional[str] = None, upstream_bp: int = 1000,
                         downstream_bp: int = 1000) -> dict:
    """Knock-out style: arms flank a gene body's own start/end coordinates,
    nothing in between. Either resolve the gene body via its Gene ID
    (gene_table lookup), or supply an accession + explicit start/end
    coordinates directly (e.g. from a gene's own RefSeq accession, or
    coordinates already known from another source)."""
    if gene_id:
        loc = resolve_gene_location(gene_id)
    elif accession and gene_start and gene_end:
        loc = {"accession": accession, "strand": strand or "plus",
               "start": min(gene_start, gene_end), "end": max(gene_start, gene_end)}
    else:
        raise ValueError("Provide either a Gene ID, or an Accession with start/end coordinates")

    upstream_arm, gene_sequence, downstream_arm = _split_homology_region(
        loc["accession"], loc["strand"], loc["start"], loc["end"], upstream_bp, downstream_bp,
    )
    # Gene symbol + locus tag for the Homology Arm SOP's own "Gene targeted"/
    # "Locus chosen" rows — a second, small feature-table fetch (same one
    # resolve_gene_at_location already does for the CBS 7435 flow) rather
    # than something resolve_gene_location's own gene_table lookup returns.
    # Best-effort: a knock-out built from a bare accession+coordinates pair
    # (no Gene ID) can still succeed even if this extra lookup fails.
    gene_symbol = locus_tag = None
    try:
        extra = resolve_gene_at_location(loc["accession"], loc["start"], loc["end"])
        gene_symbol = extra.get("gene_symbol")
        locus_tag = extra.get("locus_tag")
    except (requests.RequestException, ValueError):
        pass
    return {
        "accession": loc["accession"],
        "strand": loc["strand"],
        "gene_start": loc["start"],
        "gene_end": loc["end"],
        "gene_symbol": gene_symbol,
        "locus_tag": locus_tag,
        "upstream_arm": upstream_arm,
        "gene_sequence": gene_sequence,
        "downstream_arm": downstream_arm,
        "upstream_len": len(upstream_arm),
        "gene_len": len(gene_sequence),
        "downstream_len": len(downstream_arm),
    }


def fetch_homology_arms_at_cut_site(accession: str, cut_after: int, strand: str = "plus",
                                     upstream_bp: int = 1000, downstream_bp: int = 1000) -> dict:
    """Knock-in style: arms flank a Cas9/Cas12 cut site instead of a gene
    body — nothing sits between them (an insert goes there instead). `cut_after`
    is the last plus-strand genomic base before the cut (1-based); passing
    start = cut_after + 1, end = cut_after into the shared splitter gives a
    zero-length "middle" region, i.e. the arms sit immediately flush against
    the cut point."""
    upstream_arm, _, downstream_arm = _split_homology_region(
        accession, strand, cut_after + 1, cut_after, upstream_bp, downstream_bp,
    )
    return {
        "accession": accession,
        "strand": strand,
        "cut_site": cut_after,
        "upstream_arm": upstream_arm,
        "downstream_arm": downstream_arm,
        "upstream_len": len(upstream_arm),
        "downstream_len": len(downstream_arm),
    }


def link_accession_to_gene_id(accession: str) -> Optional[str]:
    """Looks up the NCBI Gene ID cross-referenced from a GenBank accession
    (via elink, db=nuccore -> db=gene). Returns None when the record simply
    has no such link — common for older, minimal single-gene submissions
    that never carried a /db_xref="GeneID:..." (verified live: real RefSeq
    mRNA records like NM_007294.4 correctly link to their Gene ID, while an
    old direct submission like DQ444263.1 correctly returns no link)."""
    r = requests.get(f"{EUTILS_BASE}/elink.fcgi", params=_eutils_params(
        dbfrom="nuccore", db="gene", id=accession, retmode="json",
    ), timeout=20)
    r.raise_for_status()
    linksets = r.json().get("linksets", [])
    if not linksets:
        return None
    for linksetdb in linksets[0].get("linksetdbs", []):
        links = linksetdb.get("links") or []
        if links:
            return links[0]
    return None


def fetch_protein_for_gene_id(gene_id: str) -> Optional[dict]:
    """Auto-fills Step 2.5's protein sequence when a gene is selected —
    elink (db=gene -> db=protein) finds whichever protein record(s) NCBI
    has cross-referenced from this Gene ID, then efetch pulls the first
    one's real FASTA (header used as the protein description, same as a
    user pasting it in by hand). Returns None when the gene has no linked
    protein record at all (e.g. a pseudogene/ncRNA), same "no link" case
    link_accession_to_gene_id already handles for accessions.
    """
    r = requests.get(f"{EUTILS_BASE}/elink.fcgi", params=_eutils_params(
        dbfrom="gene", db="protein", id=gene_id, retmode="json",
    ), timeout=20)
    r.raise_for_status()
    linksets = r.json().get("linksets", [])
    protein_id = None
    if linksets:
        for linksetdb in linksets[0].get("linksetdbs", []):
            links = linksetdb.get("links") or []
            if links:
                protein_id = links[0]
                break
    if not protein_id:
        return None

    r2 = requests.get(f"{EUTILS_BASE}/efetch.fcgi", params=_eutils_params(
        db="protein", id=protein_id, rettype="fasta", retmode="text",
    ), timeout=30)
    r2.raise_for_status()
    result = _parse_fasta(r2.text)
    result["protein_id"] = protein_id
    return result


def fetch_cds_translation_at_location(accession: str, start: int, end: int) -> Optional[dict]:
    """Fallback protein source for when a gene has no NCBI Gene-database
    cross-reference at all (common for CBS 7435 strain loci — see
    fetch_protein_for_gene_id's own docstring/the elink-based path this
    complements): fetches the GenBank-FORMAT record (not plain FASTA) for
    this accession/coordinate range and reads a CDS feature's own
    /translation qualifier directly. That annotation is independent of the
    separate Gene database link — CBS 7435's genome submission is fully
    CDS-annotated even where no Gene ID exists. A small padding window is
    fetched around [start, end] so the CDS feature (which may not align
    exactly to the gene boundary reported by the CBS 7435 search) is fully
    captured, then whichever CDS overlaps the actual requested region the
    most is used — not just the first CDS in the window, which could belong
    to a neighboring gene caught by the padding.
    """
    pad = 200
    seq_start = max(1, start - pad)
    seq_stop = end + pad
    r = requests.get(f"{EUTILS_BASE}/efetch.fcgi", params=_eutils_params(
        db="nuccore", id=accession, rettype="gb", retmode="text",
        seq_start=seq_start, seq_stop=seq_stop,
    ), timeout=30)
    r.raise_for_status()
    record = SeqIO.read(io.StringIO(r.text), "genbank")

    # The fetched record's own coordinates are local to [seq_start, seq_stop]
    # — reproject the actual requested [start, end] into that same local,
    # 0-based frame to measure overlap against each CDS feature.
    target_lo, target_hi = start - seq_start, end - seq_start
    best_feature, best_overlap = None, 0
    for feature in record.features:
        if feature.type != "CDS" or "translation" not in feature.qualifiers:
            continue
        f_lo, f_hi = int(feature.location.start), int(feature.location.end)
        overlap = min(f_hi, target_hi) - max(f_lo, target_lo)
        if overlap > best_overlap:
            best_overlap, best_feature = overlap, feature

    if not best_feature:
        return None
    translation = best_feature.qualifiers["translation"][0]
    product = (best_feature.qualifiers.get("product") or [None])[0]
    protein_id = (best_feature.qualifiers.get("protein_id") or [None])[0]
    header = " ".join(p for p in (protein_id, product) if p) or "CDS translation"
    return {"header": header, "sequence": translation, "protein_id": protein_id}


_FEATURE_LINE_RE = re.compile(r"^[<>]?\d+\t[<>]?\d+\t(\S+)$")
_QUALIFIER_LINE_RE = re.compile(r"^\t\t\t(\S+)\t(.*)$")
_CHROMOSOME_RE = re.compile(r"chromosome\s+(\w+)", re.IGNORECASE)

# CBS 7435's own NCBI taxonomy ID — verified live (esearch db=taxonomy,
# "Komagataella phaffii CBS 7435") — used to restrict a BLAST search to just
# this strain's own records.
CBS7435_TAXID = "981350"


def resolve_gene_at_location(accession: str, start: int, stop: int) -> dict:
    """Given a genomic accession + coordinate range (e.g. a BLAST hit's own
    aligned region), reads NCBI's feature table for a window around it and
    reports the chromosome, gene symbol/locus tag, and NCBI Gene ID for
    whichever gene sits there. Verified live against both a GS115 record
    that does carry a GeneID cross-reference (NC_012963.1, gene 8196794)
    and a real CBS 7435 chromosome record that doesn't (FR839631.1, DIC1-1)
    — gene_id comes back None in the latter case, which is a real gap in
    NCBI's own CBS 7435 annotation (EMBL/Ensembl-derived, no GeneID xrefs),
    not a parsing failure.
    """
    header = fetch_by_accession(accession, seq_start=1, seq_stop=1)["header"]
    chrom_match = _CHROMOSOME_RE.search(header)
    chromosome = chrom_match.group(1) if chrom_match else None

    pad = 500
    lo, hi = sorted((start, stop))
    ft_start, ft_stop = max(1, lo - pad), hi + pad
    r = requests.get(f"{EUTILS_BASE}/efetch.fcgi", params=_eutils_params(
        db="nuccore", id=accession, rettype="ft", retmode="text",
        seq_start=ft_start, seq_stop=ft_stop,
    ), timeout=20)
    r.raise_for_status()

    # The padded window can contain more than one gene — collect each "gene"
    # feature block found (coordinates + whatever its own gene/mRNA/CDS
    # sub-features carry), then pick whichever one actually overlaps the
    # original (unpadded) query region the most.
    genes = []
    current = None
    for line in r.text.splitlines():
        feat_m = _FEATURE_LINE_RE.match(line)
        if feat_m:
            if feat_m.group(1) == "gene":
                # Feature-table coordinates are relative to the fetched
                # sub-window (1-based from ft_start), not the record's own
                # absolute coordinates — offset them back before comparing
                # against the caller's absolute start/stop.
                coord_m = re.match(r"^[<>]?(\d+)\t[<>]?(\d+)\tgene$", line)
                g_a = int(coord_m.group(1)) + ft_start - 1
                g_b = int(coord_m.group(2)) + ft_start - 1
                current = {"start": min(g_a, g_b), "stop": max(g_a, g_b),
                           "gene_symbol": None, "locus_tag": None, "gene_id": None}
                genes.append(current)
            # non-gene feature lines (mRNA, CDS, ...) still belong to the
            # last-seen gene block, so `current` is deliberately left as-is.
            continue
        if current is None:
            continue
        qual_m = _QUALIFIER_LINE_RE.match(line)
        if not qual_m:
            continue
        name, value = qual_m.group(1), qual_m.group(2)
        if name == "gene":
            current["gene_symbol"] = value
        elif name == "locus_tag":
            current["locus_tag"] = value
        elif name == "db_xref" and value.startswith("GeneID:") and not current["gene_id"]:
            current["gene_id"] = value.split(":", 1)[1]

    if not genes:
        return {"accession": accession, "chromosome": chromosome,
                "gene_symbol": None, "locus_tag": None, "gene_id": None}

    best = max(genes, key=lambda g: max(0, min(g["stop"], hi) - max(g["start"], lo) + 1))
    return {
        "accession": accession,
        "chromosome": chromosome,
        "gene_symbol": best["gene_symbol"],
        "locus_tag": best["locus_tag"],
        "gene_id": best["gene_id"],
    }


def blast_submit(sequence: str, program: str = "blastn", database: str = "nt",
                  entrez_query: Optional[str] = None) -> dict:
    data = {"CMD": "Put", "PROGRAM": program, "DATABASE": database, "QUERY": sequence}
    if entrez_query:
        data["ENTREZ_QUERY"] = entrez_query
    r = requests.post(BLAST_BASE, data=data, timeout=30)
    r.raise_for_status()
    rid_match = re.search(r"RID = (\S+)", r.text)
    rtoe_match = re.search(r"RTOE = (\d+)", r.text)
    if not rid_match:
        raise ValueError("NCBI BLAST did not return a request ID for this submission")
    return {"rid": rid_match.group(1), "rtoe": int(rtoe_match.group(1)) if rtoe_match else None}


def blast_status(rid: str) -> str:
    r = requests.get(BLAST_BASE, params={"CMD": "Get", "FORMAT_OBJECT": "SearchInfo", "RID": rid}, timeout=20)
    r.raise_for_status()
    m = re.search(r"Status=(\w+)", r.text)
    return m.group(1) if m else "UNKNOWN"


def blast_results(rid: str, max_hits: int = 10) -> list:
    r = requests.get(BLAST_BASE, params={"CMD": "Get", "FORMAT_TYPE": "XML", "RID": rid}, timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.text)
    hits = []
    for hit in root.iter("Hit"):
        hsp = hit.find("Hit_hsps/Hsp")
        hits.append({
            "accession": hit.findtext("Hit_accession"),
            "description": hit.findtext("Hit_def"),
            "e_value": hsp.findtext("Hsp_evalue") if hsp is not None else None,
            "bit_score": hsp.findtext("Hsp_bit-score") if hsp is not None else None,
            "hit_from": _safe_int(hsp.findtext("Hsp_hit-from")) if hsp is not None else None,
            "hit_to": _safe_int(hsp.findtext("Hsp_hit-to")) if hsp is not None else None,
        })
        if len(hits) >= max_hits:
            break
    return hits
