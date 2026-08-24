import re

from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import CctopDetailIn, CctopDetailOut, CctopOffTarget, CctopOligo, CctopScanGuide, CctopScanIn, CctopScanOut
from ..services import cctop_service, sequence

router = APIRouter(prefix="/api/runs/{run_id}/cctop", tags=["cctop"])


def _require_chopchop(run):
    if run.chopchop_df is None or run.chopchop_df.empty:
        raise HTTPException(400, "Run CHOPCHOP first for this run_id")


def _position_from_location(loc: str):
    m = re.search(r":(\d+)", str(loc))
    return int(m.group(1)) if m else None


@router.post("/scan", response_model=CctopScanOut)
def scan(run_id: str, payload: CctopScanIn):
    """Runs CCTop independently across the whole sequence — does not require
    CHOPCHOP to have run first, since this is CCTop's own candidate list,
    not a check against CHOPCHOP's picks."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    scan_seq = run.seq_clean
    if payload.sequence_override and payload.sequence_override.strip():
        scan_seq = sequence.clean_sequence(payload.sequence_override)
        if len(scan_seq) < 23:
            raise HTTPException(400, "sequence_override too short after cleaning")

    try:
        targets = cctop_service.scan_sequence_for_targets(
            scan_seq, run.run_dir, run.cctop_pam, run.target_size,
            payload.total_mm, payload.core_length, payload.core_mm,
            payload.five_prime_limitation, payload.three_prime_limitation, run.pam_position,
        )
    except RuntimeError as e:
        raise HTTPException(500, f"CCTop scan failed: {e}")

    guides = []
    for t in targets:
        cr_score = cctop_service.crisprater_score(t["grna"])
        guides.append(CctopScanGuide(
            grna=t["grna"],
            pam=t["pam"],
            position=t["position"],
            strand=t.get("strand"),
            gc_percent=round(sequence.gc_percent(t["grna"]), 2),
            cctop_score=t["score"],
            cctop_off_targets=len(t["off_targets"]),
            crisprater_score=cr_score,
            crisprater_label=cctop_service.crisprater_label(cr_score),
            oligos=[CctopOligo(label=o["label"], sequence=o["sequence"]) for o in t["oligos"]],
            off_target_details=[
                CctopOffTarget(
                    coordinates=ot["coordinates"], strand=ot["strand"], mm=ot["mm"],
                    target_seq=ot["target_seq"], pam=ot["pam"],
                    alignment=ot.get("alignment", ""), distance=ot.get("distance", ""),
                    position=ot.get("position", ""),
                    gene_name=ot["gene_name"], gene_id=ot["gene_id"],
                )
                for ot in t["off_targets"]
            ],
        ))

    out = CctopScanOut(
        run_id=run_id,
        total_guides=len(guides),
        cctop_pam_used=run.cctop_pam,
        cctop_pam_exact=run.cctop_pam_exact,
        species="Komagataella phaffii CBS 7435 (GCA_000223565.1)",
        input_length=len(scan_seq),
        target_site_length=run.target_size,
        five_prime_limitation=payload.five_prime_limitation,
        three_prime_limitation=payload.three_prime_limitation,
        core_length=payload.core_length,
        core_mm=payload.core_mm,
        total_mm=payload.total_mm,
        guides=guides,
    )
    run.cctop_scan_result = out.model_dump()
    return out


@router.post("/detail", response_model=CctopDetailOut)
def detail(run_id: str, payload: CctopDetailIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    _require_chopchop(run)

    df = run.chopchop_df
    match = df[df["Rank"] == payload.rank]
    if match.empty:
        raise HTTPException(404, f"CHOPCHOP rank {payload.rank} not found in this run")
    r = match.iloc[0]

    grna = r["gRNA (20-mer)"]
    pam = r["PAM"]
    pos = _position_from_location(r.get("Genomic location", ""))
    if pos is None:
        raise HTTPException(400, "Could not parse genomic position for this hit")

    win_start, win_end, window_seq = sequence.extract_window(run.seq_clean, pos, payload.window_size)
    window_fasta = f"{run.run_dir}/cctop_detail_rank{payload.rank}.fa"
    sequence.write_fasta(window_fasta, f"rank{payload.rank}_bp{win_start}-{win_end}", window_seq)

    targets = cctop_service.run_cctop_window(
        window_fasta, f"{run.run_dir}/cctop_detail/rank{payload.rank}",
        payload.pam, payload.target_length, payload.total_mm,
        payload.core_length, payload.core_mm,
        payload.five_prime_limitation, payload.three_prime_limitation, run.pam_position,
    )
    our_target = next((t for t in targets if t["grna"] == grna), None)

    if our_target is None:
        return CctopDetailOut(run_id=run_id, rank=payload.rank, grna=grna, pam=pam, found_in_window=False)

    cr_score = cctop_service.crisprater_score(grna)
    cr_label = cctop_service.crisprater_label(cr_score)

    genomic_hits = cctop_service.bowtie_genomic_hits(grna, f"{run.run_dir}/bowtie_query_{payload.rank}.fa")
    overhangs = cctop_service.OVERHANG_CONFIG[payload.in_vitro_tx]
    oligo_fwd = f"{overhangs['fwd']}{grna}" if genomic_hits else None
    oligo_rev = None
    if genomic_hits:
        from Bio.Seq import Seq
        oligo_rev = f"{overhangs['rev']}{str(Seq(grna).reverse_complement())}"

    off_targets = [
        CctopOffTarget(
            coordinates=ot["coordinates"], strand=ot["strand"], mm=ot["mm"],
            target_seq=ot["target_seq"], pam=ot["pam"],
            gene_name=ot["gene_name"], gene_id=ot["gene_id"],
        )
        for ot in our_target["off_targets"]
    ]

    return CctopDetailOut(
        run_id=run_id,
        rank=payload.rank,
        grna=grna,
        pam=pam,
        found_in_window=True,
        cctop_rank_in_window=our_target["rank"],
        total_targets_in_window=len(targets),
        cctop_score=our_target["score"],
        crisprater_score=cr_score,
        crisprater_label=cr_label,
        genomic_coordinates=genomic_hits[0]["coordinates"] if genomic_hits else None,
        gene_name=genomic_hits[0]["gene_name"] if genomic_hits else None,
        oligo_fwd=oligo_fwd,
        oligo_rev=oligo_rev,
        off_targets=off_targets,
    )
