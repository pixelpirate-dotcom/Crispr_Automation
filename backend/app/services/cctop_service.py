import glob
import os
import re
import shutil
import subprocess

from .. import config

_genes_cache = None


def crisprater_score(spacer_20mer: str):
    try:
        import cctop.scoreCRISPRater as scoreCRISPRater
    except ImportError:
        return None
    s = spacer_20mer.upper()
    if len(s) != 20:
        return None
    return round(scoreCRISPRater.getScore(s), 2)


def crisprater_label(score):
    if score is None:
        return "N/A"
    if score > 0.74:
        return "HIGH"
    if score >= 0.56:
        return "MEDIUM"
    return "LOW"


OVERHANG_CONFIG = {
    "T7": {"fwd": "TAGG", "rev": "AAAC"},
    "U6": {"fwd": "ACCG", "rev": "AAAC"},
    "Custom": {"fwd": "----", "rev": "----"},
}


def load_genes():
    """Loads and caches the K. phaffii GFF gene annotations (Cell 8)."""
    global _genes_cache
    if _genes_cache is not None:
        return _genes_cache

    genes = []
    if os.path.exists(config.GENOME_GFF):
        with open(config.GENOME_GFF) as gf:
            for gline in gf:
                if gline.startswith("#"):
                    continue
                parts = gline.strip().split("\t")
                if len(parts) >= 9 and parts[2] in ("gene", "CDS", "exon"):
                    attrs = parts[8]
                    gene_name = ""
                    gene_id = ""
                    for attr in attrs.split(";"):
                        attr = attr.strip()
                        if attr.startswith("Name=") or attr.startswith("gene="):
                            gene_name = attr.split("=")[1]
                        elif attr.startswith("ID=gene-"):
                            gene_id = attr.split("=")[1]
                        elif attr.startswith("Parent=gene-"):
                            gene_id = attr.split("=")[1].replace("gene-", "")
                        elif attr.startswith("locus_tag=") and not gene_id:
                            gene_id = attr.split("=")[1]
                    genes.append({
                        "chrom": parts[0], "type": parts[2],
                        "start": int(parts[3]), "end": int(parts[4]),
                        "strand": parts[6],
                        "gene_name": gene_name, "gene_id": gene_id,
                    })
    _genes_cache = genes
    return genes


def annotate_position(chrom: str, start: int, end: int):
    gene_name, gene_id, distance = "-", "-", "-"
    for g in load_genes():
        if g["chrom"] == chrom and g["start"] <= end and g["end"] >= start:
            if g["type"] in ("exon", "CDS"):
                distance = "E"
                gene_name = g["gene_name"] or gene_name
                gene_id = g["gene_id"] or gene_id
            elif g["type"] == "gene" and gene_name == "-":
                gene_name = g["gene_name"] or "-"
                gene_id = g["gene_id"] or "-"
                if distance == "-":
                    distance = "I"
    return gene_name, gene_id, distance


def bowtie_genomic_hits(grna: str, tmp_fasta_path: str):
    with open(tmp_fasta_path, "w") as bf:
        bf.write(f">grna\n{grna}\n")

    result = subprocess.run(
        ["bowtie", "-a", "-v", "0", "--no-unal", "-f", config.BOWTIE_INDEX, tmp_fasta_path],
        capture_output=True, text=True,
    )

    hits = []
    if result.stdout.strip():
        for line in result.stdout.strip().split("\n"):
            cols = line.split("\t")
            if len(cols) >= 4:
                strand = "+" if cols[1] == "+" else "-"
                chrom = cols[2]
                start = int(cols[3])
                end = start + len(grna)
                gene_name, gene_id, distance = annotate_position(chrom, start, end)
                hits.append({
                    "coordinates": f"{chrom}:{start}-{end}",
                    "strand": strand,
                    "gene_name": gene_name,
                    "gene_id": gene_id,
                    "distance": distance,
                })
    return hits


def _parse_bed_positions(out_dir: str):
    """CCTop always writes a .bed file alongside the .xls, with one line per
    target: name, start, end, label (Tn), score, strand — this is the only
    place CCTop reports each target's position, so we parse it separately
    from the .xls and join by label."""
    bed_files = glob.glob(f"{out_dir}/*.bed")
    positions = {}
    if bed_files:
        with open(bed_files[0]) as f:
            for line in f:
                cols = line.rstrip("\n").split("\t")
                if len(cols) >= 6:
                    label = cols[3]
                    positions[label] = (int(cols[1]), cols[5])
    return positions


def run_cctop_window(window_fasta: str, out_dir: str, pam: str, target_length: int,
                      total_mm: int, core_length: int, core_mm: int,
                      five_prime: str = "NN", three_prime: str = "NN", pam_position: str = "3prime"):
    """Runs CCTop.py on a genomic window FASTA and parses its .xls output
    into a list of target dicts (Cell 8/9 logic)."""
    if os.path.exists(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)

    cmd = [
        config.SYSTEM_PYTHON3, os.path.join(config.CCTOP_DIR, "CCTop.py"),
        "--input", window_fasta,
        "--index", config.BOWTIE_INDEX,
        "--bowtie", config.BOWTIE_BIN_DIR,
        "--exonsFile", config.EXONS_BED,
        "--genesFile", config.GENES_BED,
        "--output", out_dir,
        "--pam", pam,
        "--targetSize", str(target_length),
        "--totalMM", str(total_mm),
        "--coreLength", str(core_length),
        "--coreMM", str(core_mm),
        "--sgRNA5", five_prime,
        "--sgRNA3", three_prime,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"CCTop failed: {result.stderr[:1000]}")

    xls_files = glob.glob(f"{out_dir}/*.xls")
    if not xls_files:
        return []

    with open(xls_files[0]) as f:
        lines = f.readlines()

    bed_positions = _parse_bed_positions(out_dir)
    pam_len = len(pam)
    is_5prime = pam_position == "5prime"

    targets = []
    j = 0
    target_num = 0
    while j < len(lines):
        line = lines[j].strip()
        tm = re.match(r"^(T\d+)\t([ATCGatcg]+)\t(\d+)", line)
        if tm:
            target_num += 1
            tid = tm.group(1)
            t_seq = tm.group(2).upper()
            t_score = int(tm.group(3))
            # CCTop's own code orders PAM before/after the guide depending on
            # whether the nuclease is 5'-PAM (Cpf1) or 3'-PAM (Cas9) — must
            # match that, not just special-case "NGG".
            if is_5prime:
                t_pam = t_seq[:pam_len]
                t_grna = t_seq[pam_len:]
            else:
                t_grna = t_seq[:-pam_len]
                t_pam = t_seq[-pam_len:]

            j += 1
            oligos = []
            off_targets = []
            while j < len(lines):
                ol = lines[j].strip()
                if ol == "" or re.match(r"^T\d+\t", ol):
                    break
                if ol.startswith("Oligo"):
                    parts = ol.split("\t")
                    if len(parts) >= 2:
                        label = parts[0].replace("Oligo", "").strip()
                        oligos.append({"label": label, "sequence": parts[1]})
                cols = ol.split("\t")
                if len(cols) >= 8 and cols[0] != "Chromosome" and not ol.startswith("Oligo"):
                    # Off-target column order also flips for 5'-PAM nucleases
                    # (CCTop writes "PAM\ttarget_seq" instead of "target_seq\tPAM").
                    seq_col, pam_col = (5, 6) if not is_5prime else (6, 5)
                    off_targets.append({
                        "coordinates": f"{cols[0]}:{cols[1]}-{cols[2]}" if len(cols) > 2 else cols[0],
                        "strand": cols[3] if len(cols) > 3 else "",
                        "mm": cols[4] if len(cols) > 4 else "",
                        "target_seq": cols[seq_col] if len(cols) > seq_col else "",
                        "pam": cols[pam_col] if len(cols) > pam_col else "",
                        "alignment": cols[7] if len(cols) > 7 else "",
                        "distance": cols[8] if len(cols) > 8 else "",
                        "position": cols[9] if len(cols) > 9 else "",
                        "gene_name": cols[10] if len(cols) > 10 else "",
                        "gene_id": cols[11] if len(cols) > 11 else "",
                    })
                j += 1

            bed_pos, bed_strand = bed_positions.get(tid, (None, None))
            targets.append({
                "target_id": tid,
                "rank": target_num,
                "grna": t_grna,
                "pam": t_pam,
                "score": t_score,
                "position": bed_pos,
                "strand": bed_strand,
                "off_targets": off_targets,
                "oligos": oligos,
            })
        else:
            j += 1

    return targets


def scan_sequence_for_targets(seq_clean: str, run_dir: str, pam: str, target_length: int,
                               total_mm: int, core_length: int, core_mm: int,
                               five_prime: str = "NN", three_prime: str = "NN", pam_position: str = "3prime"):
    """Runs CCTop across the ENTIRE sequence independently of CHOPCHOP,
    chunked into overlapping <=500bp windows (CCTop's own input limit),
    reassembling each chunk's local positions into positions in the original
    full sequence, and deduplicating guides found twice in overlap zones.

    Returns CCTop's own independent candidate list (not just a check against
    guides CHOPCHOP already picked), sorted by position.
    """
    chunks = []
    start = 0
    while start < len(seq_clean):
        end = min(start + config.CCTOP_MAX_LEN, len(seq_clean))
        chunks.append((start, end))
        if end == len(seq_clean):
            break
        start += config.CCTOP_MAX_LEN - config.CCTOP_OVERLAP

    scan_dir = os.path.join(run_dir, "cctop_scan")
    merged = {}
    for i, (chunk_start, chunk_end) in enumerate(chunks):
        chunk_seq = seq_clean[chunk_start:chunk_end]
        chunk_fasta = os.path.join(scan_dir, f"chunk{i}.fa")
        os.makedirs(scan_dir, exist_ok=True)
        with open(chunk_fasta, "w") as f:
            f.write(f">chunk{i}\n{chunk_seq}\n")

        targets = run_cctop_window(
            chunk_fasta, os.path.join(scan_dir, f"out{i}"),
            pam, target_length, total_mm, core_length, core_mm,
            five_prime, three_prime, pam_position,
        )

        for t in targets:
            if t["position"] is None:
                continue
            global_pos = chunk_start + t["position"]
            key = (global_pos, t["grna"], t["pam"])
            if key not in merged:
                merged[key] = {**t, "position": global_pos}

    return sorted(merged.values(), key=lambda t: t["position"])
