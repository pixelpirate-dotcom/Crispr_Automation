from typing import Optional

import requests
from Bio.Seq import Seq
from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import (
    ConfirmationPrimersIn,
    ConfirmationPrimersOut,
    HomologyArmsIn,
    HomologyArmsOut,
    JunctionPrimersIn,
    JunctionPrimersOut,
    OuterPrimersIn,
    OuterPrimersOut,
)
from ..services import ncbi_service

router = APIRouter(prefix="/api/runs/{run_id}/homology-arms", tags=["homology"])


def _cut_after_genomic(run: store.Run, local_offset: int) -> int:
    """Maps a 0-based local offset in run.seq_clean (the boundary between the
    guide's upstream/downstream local bases) to the last plus-strand genomic
    base before the cut, 1-based — the anchor fetch_homology_arms_at_cut_site
    needs. Derived from how fetch_by_gene_id built run.seq_clean:
    - plus-strand source: local index i == genomic position source_genomic_start + i.
    - minus-strand source: run.seq_clean is the reverse complement of the
      fetched plus-strand region, so local index i == genomic position
      source_genomic_start + (len - 1 - i) — increasing local index walks
      genomic coordinates DOWN, not up.
    """
    length = len(run.seq_clean)
    if run.source_strand == "minus":
        return run.source_genomic_start + (length - 1) - local_offset
    return run.source_genomic_start + local_offset - 1


def _build_arms(run: store.Run, payload: HomologyArmsIn) -> dict:
    """Resolves just the two arms (no full-donor combination, no
    persistence) — shared by both the preview and full-donor-build paths."""
    if payload.arm_strategy == "knock-in":
        if payload.cut_site_local_offset is None:
            raise HTTPException(400, "Pick a guide from Step 5 first (no cut site to anchor on)")
        local_offset = payload.cut_site_local_offset
        if local_offset < 0 or local_offset > len(run.seq_clean):
            raise HTTPException(400, "That guide's cut site falls outside the run's target sequence")

        if run.source_accession and run.source_genomic_start is not None:
            cut_after = _cut_after_genomic(run, local_offset)
            try:
                result = ncbi_service.fetch_homology_arms_at_cut_site(
                    run.source_accession, cut_after, run.source_strand,
                    payload.upstream_bp, payload.downstream_bp,
                )
            except requests.RequestException as e:
                raise HTTPException(502, f"Could not reach NCBI: {e}")
            except ValueError as e:
                raise HTTPException(400, str(e))
        else:
            # No known genomic anchor (sequence was pasted manually in Step
            # 2) — slice the arms straight out of the sequence already in
            # hand instead of a fresh NCBI fetch.
            seq = run.seq_clean
            up_start = max(0, local_offset - payload.upstream_bp)
            down_end = min(len(seq), local_offset + payload.downstream_bp)
            upstream_arm, downstream_arm = seq[up_start:local_offset], seq[local_offset:down_end]
            result = {
                "accession": "(local sequence — no genomic anchor available)",
                "strand": "plus",
                "cut_site": local_offset,
                "upstream_arm": upstream_arm,
                "downstream_arm": downstream_arm,
                "upstream_len": len(upstream_arm),
                "downstream_len": len(downstream_arm),
            }
        result["arm_strategy"] = "knock-in"
        result["guide_grna"] = payload.guide_grna
        result["guide_pam"] = payload.guide_pam
        return result

    # knock-out: arms flank a gene body (Gene ID, or Accession + coordinates).
    try:
        result = ncbi_service.fetch_homology_arms(
            gene_id=payload.gene_id, accession=payload.accession,
            gene_start=payload.gene_start, gene_end=payload.gene_end, strand=payload.strand,
            upstream_bp=payload.upstream_bp, downstream_bp=payload.downstream_bp,
        )
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach NCBI: {e}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    result["arm_strategy"] = "knock-out"
    return result


@router.post("", response_model=HomologyArmsOut)
def build_homology_arms(run_id: str, payload: HomologyArmsIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    result = _build_arms(run, payload)

    if not payload.build_full_donor:
        # Preview only — not saved to the run/SOP.
        return HomologyArmsOut(**result, insert_sequence=None, full_donor_sequence=None)

    insert_sequence = (payload.insert_sequence or "").strip().upper() or None
    if payload.arm_strategy == "knock-in" and not insert_sequence:
        raise HTTPException(400, "An insert/marker sequence is required for a knock-in donor")

    full_donor_sequence = result["upstream_arm"] + (insert_sequence or "") + result["downstream_arm"]
    run.homology_arms = {**result, "insert_sequence": insert_sequence, "full_donor_sequence": full_donor_sequence}
    return HomologyArmsOut(**run.homology_arms)


@router.post("/outer-primers", response_model=OuterPrimersOut)
def build_outer_primers(run_id: str, payload: OuterPrimersIn):
    """Designs the outer pair (like H741/H744) — spans the full arm-to-arm
    region, used to amplify/build the donor construct itself. Pure slicing
    of the already-saved arms, no NCBI call needed."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")

    upstream_arm, downstream_arm = arms["upstream_arm"], arms["downstream_arm"]
    if payload.forward_length_bp > len(upstream_arm):
        raise HTTPException(400, f"Forward primer length exceeds the upstream arm's length ({len(upstream_arm)}bp)")
    if payload.reverse_length_bp > len(downstream_arm):
        raise HTTPException(400, f"Reverse primer length exceeds the downstream arm's length ({len(downstream_arm)}bp)")

    outer = {
        "forward_primer": upstream_arm[:payload.forward_length_bp],
        "reverse_primer": str(Seq(downstream_arm[-payload.reverse_length_bp:]).reverse_complement()),
        "forward_length_bp": payload.forward_length_bp,
        "reverse_length_bp": payload.reverse_length_bp,
    }
    run.homology_arms = {**arms, "outer_primers": outer}
    return OuterPrimersOut(**outer)


@router.post("/junction-primers", response_model=JunctionPrimersOut)
def build_junction_primers(run_id: str, payload: JunctionPrimersIn):
    """Designs the junction/overlap pair (like H742/H743) for fusing the
    upstream arm directly to the downstream arm (no insert in between) via
    overlap-extension PCR / Gibson Assembly — each primer's tail is a copy
    of the OTHER arm's end, not something that binds the template."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")

    upstream_arm, downstream_arm = arms["upstream_arm"], arms["downstream_arm"]
    fwd_tail_len, fwd_bind_len = payload.forward_tail_length_bp, payload.forward_binding_length_bp
    rev_tail_len, rev_bind_len = payload.reverse_tail_length_bp, payload.reverse_binding_length_bp
    if fwd_tail_len > len(upstream_arm):
        raise HTTPException(400, f"Forward tail length exceeds the upstream arm's length ({len(upstream_arm)}bp)")
    if fwd_bind_len > len(downstream_arm):
        raise HTTPException(400, f"Forward binding length exceeds the downstream arm's length ({len(downstream_arm)}bp)")
    if rev_tail_len > len(downstream_arm):
        raise HTTPException(400, f"Reverse tail length exceeds the downstream arm's length ({len(downstream_arm)}bp)")
    if rev_bind_len > len(upstream_arm):
        raise HTTPException(400, f"Reverse binding length exceeds the upstream arm's length ({len(upstream_arm)}bp)")

    forward_tail = upstream_arm[-fwd_tail_len:]
    forward_binding = downstream_arm[:fwd_bind_len]
    reverse_tail = str(Seq(downstream_arm[:rev_tail_len]).reverse_complement())
    reverse_binding = str(Seq(upstream_arm[-rev_bind_len:]).reverse_complement())

    junction = {
        "forward_primer": forward_tail + forward_binding,
        "forward_tail": forward_tail,
        "forward_binding": forward_binding,
        "reverse_primer": reverse_tail + reverse_binding,
        "reverse_tail": reverse_tail,
        "reverse_binding": reverse_binding,
        "forward_tail_length_bp": fwd_tail_len,
        "forward_binding_length_bp": fwd_bind_len,
        "reverse_tail_length_bp": rev_tail_len,
        "reverse_binding_length_bp": rev_bind_len,
    }
    run.homology_arms = {**arms, "junction_primers": junction}
    return JunctionPrimersOut(**junction)


@router.post("/confirmation-primers", response_model=ConfirmationPrimersOut)
def build_confirmation_primers(run_id: str, payload: ConfirmationPrimersIn):
    """Designs the outer genotyping/confirmation primer pair (like H745/
    H746) — sitting a user-chosen distance OUTSIDE each homology arm's own
    boundary, in native genomic sequence unaffected by the edit itself, so
    the resulting amplicon size differs between the WT and edited allele.
    Reuses the exact same arm-fetching logic already verified for the arms
    themselves, just extended further out: the confirmation primer is the
    outermost primer_length_bp slice of an arm re-fetched with
    (offset_bp + primer_length_bp) added to its length."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")
    if not arms.get("accession") or arms["accession"].startswith("(local sequence"):
        raise HTTPException(
            400,
            "Confirmation primers need a genomic accession — these arms were built from a "
            "locally-pasted sequence with no NCBI anchor",
        )

    upstream_bp = arms["upstream_len"] + payload.forward_offset_bp + payload.forward_primer_length_bp
    downstream_bp = arms["downstream_len"] + payload.reverse_offset_bp + payload.reverse_primer_length_bp

    try:
        if arms["arm_strategy"] == "knock-in":
            extended = ncbi_service.fetch_homology_arms_at_cut_site(
                arms["accession"], arms["cut_site"], arms["strand"], upstream_bp, downstream_bp,
            )
        else:
            extended = ncbi_service.fetch_homology_arms(
                accession=arms["accession"], gene_start=arms["gene_start"], gene_end=arms["gene_end"],
                strand=arms["strand"], upstream_bp=upstream_bp, downstream_bp=downstream_bp,
            )
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach NCBI: {e}")
    except ValueError as e:
        raise HTTPException(400, str(e))

    forward_primer = extended["upstream_arm"][:payload.forward_primer_length_bp]
    reverse_primer = str(Seq(extended["downstream_arm"][-payload.reverse_primer_length_bp:]).reverse_complement())
    if len(forward_primer) < payload.forward_primer_length_bp or len(reverse_primer) < payload.reverse_primer_length_bp:
        raise HTTPException(400, "Ran off the end of the genomic record — reduce the offset or primer length")

    confirmation = {
        "forward_primer": forward_primer,
        "reverse_primer": reverse_primer,
        "forward_offset_bp": payload.forward_offset_bp,
        "forward_primer_length_bp": payload.forward_primer_length_bp,
        "reverse_offset_bp": payload.reverse_offset_bp,
        "reverse_primer_length_bp": payload.reverse_primer_length_bp,
    }
    run.homology_arms = {**arms, "confirmation_primers": confirmation}
    return ConfirmationPrimersOut(**confirmation)


@router.get("", response_model=Optional[HomologyArmsOut])
def get_homology_arms(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return HomologyArmsOut(**run.homology_arms) if run.homology_arms else None
