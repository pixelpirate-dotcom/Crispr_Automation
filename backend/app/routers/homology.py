import uuid
from typing import Optional

import requests
from Bio.Seq import Seq
from fastapi import APIRouter, HTTPException, Response

from .. import store
from ..schemas import (
    ConfirmationPrimersIn,
    ConfirmationPrimersOut,
    HomologyArmPatchIn,
    HomologyArmsIn,
    HomologyArmsOut,
    JunctionPrimersIn,
    JunctionPrimersOut,
    OuterPrimersIn,
    OuterPrimersOut,
)
from ..services import donor_snapgene_service, ncbi_service, tm_service

router = APIRouter(prefix="/api/runs/{run_id}/homology-arms", tags=["homology"])

# Once Confirmation Primers are designed (build_confirmation_primers below),
# the donor construct's own skeleton (full_donor_sequence) gets extended past
# each arm's boundary by that primer's own offset, plus this flat margin —
# so the confirmation primers actually fall inside the built donor file and
# can be located/annotated there, instead of sitting in flanking genomic
# sequence the donor construct never included at all.
_DONOR_MARGIN_BP = 30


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
        return HomologyArmsOut(
            **result, insert_sequence=None, insert_parts=None, full_donor_sequence=None,
            vector_backbone_sequence=None,
        )

    insert_parts = None
    if payload.insert_parts:
        insert_parts = [{"name": p.name.strip(), "sequence": p.sequence.strip().upper()} for p in payload.insert_parts]
        insert_sequence = "".join(p["sequence"] for p in insert_parts)
    else:
        insert_sequence = (payload.insert_sequence or "").strip().upper() or None

    if payload.arm_strategy == "knock-in" and not insert_sequence:
        raise HTTPException(400, "An insert/marker sequence is required for a knock-in donor")

    vector_backbone_sequence = (payload.vector_backbone_sequence or "").strip().upper() or None
    full_donor_sequence = result["upstream_arm"] + (insert_sequence or "") + result["downstream_arm"]
    run.homology_arms = {
        **result, "insert_sequence": insert_sequence, "insert_parts": insert_parts,
        "full_donor_sequence": full_donor_sequence, "vector_backbone_sequence": vector_backbone_sequence,
        "upstream_arm_name": (payload.upstream_arm_name or "").strip() or "Upstream homology arm",
        "downstream_arm_name": (payload.downstream_arm_name or "").strip() or "Downstream homology arm",
    }
    return HomologyArmsOut(**run.homology_arms)


def _replace_auto_primers(run: store.Run, category: str, entries: list) -> None:
    """Registers Step 9's designed primers in the run's shared Primer Set —
    same list Step 6's cassette primers live in, so they get the exact same
    rename/lock UI. Re-running this designer replaces its OWN previous
    entries (matched by `category`) — not Step 6's, nor a different Step 9
    designer's (e.g. re-running Outer Primers never touches Junction's).
    `entries` is a list of (default_name, sequence, role) tuples."""
    run.primer_set = [p for p in run.primer_set if p.get("category") != category]
    run.primer_set.extend([
        {"id": uuid.uuid4().hex[:12], "name": name, "sequence": sequence, "source": "auto", "category": category, "role": role}
        for name, sequence, role in entries
    ])


# Auto-length-by-Tm search bounds — a primer under 15bp is unlikely to be
# specific enough to be worth designing; 45bp comfortably covers realistic
# outer primers without scanning arbitrarily far into a 1000bp+ arm.
_AUTO_TM_MIN_LEN = 15
_AUTO_TM_MAX_LEN = 45


def _search_offset_and_length(window_fn, offset_min, offset_max, len_min, len_max,
                               polymerase, primer_conc_nM, tm_min, tm_max, clamp_from_start=False):
    """Confirmation Primers' 2D auto-design: both the offset (how far
    outside the arm) and the length are free to vary — tries offsets from
    offset_max down to offset_min (preferring the larger/safer distance
    first, only shrinking if needed), and at each offset searches length
    the same way Outer/Junction Primers already do (find_length_for_tm).
    Returns (offset, length, tm, clamp_ok) for the first combination whose
    Tm lands inside [tm_min, tm_max] AND passes the GC-clamp rule;
    otherwise the combination whose Tm was closest to the range's midpoint,
    across every offset tried."""
    mid = (tm_min + tm_max) / 2
    best = None
    for offset in range(offset_max, offset_min - 1, -1):
        length, tm, clamp_ok = tm_service.find_length_for_tm(
            lambda n, offset=offset: window_fn(offset, n),
            len_min, len_max, polymerase, primer_conc_nM, tm_min, tm_max,
            require_gc_clamp=True, clamp_from_start=clamp_from_start,
        )
        if tm_min <= tm <= tm_max and clamp_ok:
            return offset, length, tm, clamp_ok
        dist = abs(tm - mid)
        if best is None or dist < best[4]:
            best = (offset, length, tm, clamp_ok, dist)
    return best[:4]


@router.post("/outer-primers", response_model=OuterPrimersOut)
def build_outer_primers(run_id: str, payload: OuterPrimersIn):
    """Designs the outer pair (like H741/H744) — spans the full arm-to-arm
    region, used to amplify/build the donor construct itself. Either a fixed
    bp length per side (as before), or — when target_tm_min/target_tm_max
    are both given — the length is instead auto-picked to land the primer's
    own Tm (NEB's nearest-neighbor math, same as Step 7) inside that range."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")

    upstream_arm, downstream_arm = arms["upstream_arm"], arms["downstream_arm"]

    try:
        primer_conc_nM = payload.primer_conc_nM if payload.primer_conc_nM is not None else \
            tm_service.POLYMERASES[payload.polymerase]["conc"]
    except KeyError:
        raise HTTPException(400, f"Unknown polymerase '{payload.polymerase}'")

    warnings = []
    if payload.target_tm_min is not None and payload.target_tm_max is not None:
        if payload.target_tm_min > payload.target_tm_max:
            raise HTTPException(400, "target_tm_min must be <= target_tm_max")
        try:
            fwd_len, _, fwd_clamp_ok = tm_service.find_length_for_tm(
                lambda n: upstream_arm[:n], _AUTO_TM_MIN_LEN, min(_AUTO_TM_MAX_LEN, len(upstream_arm)),
                payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
                require_gc_clamp=True,
            )
            rev_len, _, rev_clamp_ok = tm_service.find_length_for_tm(
                lambda n: downstream_arm[-n:], _AUTO_TM_MIN_LEN, min(_AUTO_TM_MAX_LEN, len(downstream_arm)),
                payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
                require_gc_clamp=True, clamp_from_start=True,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        fwd_len, rev_len = payload.forward_length_bp, payload.reverse_length_bp
        if fwd_len > len(upstream_arm):
            raise HTTPException(400, f"Forward primer length exceeds the upstream arm's length ({len(upstream_arm)}bp)")
        if rev_len > len(downstream_arm):
            raise HTTPException(400, f"Reverse primer length exceeds the downstream arm's length ({len(downstream_arm)}bp)")
        fwd_clamp_ok = tm_service.gc_clamp_ok(upstream_arm[:fwd_len])
        rev_clamp_ok = tm_service.gc_clamp_ok(downstream_arm[-rev_len:], from_start=True)

    if not fwd_clamp_ok:
        warnings.append("Forward primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")
    if not rev_clamp_ok:
        warnings.append("Reverse primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")

    forward_binding = upstream_arm[:fwd_len]
    reverse_binding = str(Seq(downstream_arm[-rev_len:]).reverse_complement())

    # Ta/Tm are always computed on the binding portion only — a Gibson/
    # overlap tail doesn't anneal to the template in this first PCR, so it
    # shouldn't skew the annealing temperature used to run it.
    anneal_at, forward_tm, reverse_tm = tm_service._ta_at_conc(
        forward_binding, reverse_binding, payload.polymerase, primer_conc_nM,
    )
    poly_option = next((o for o in tm_service.polymerase_options() if o["key"] == payload.polymerase), None)

    backbone = arms.get("vector_backbone_sequence")
    forward_tail = reverse_tail = None
    if backbone:
        tail_len = payload.vector_tail_length_bp
        if tail_len > len(backbone):
            raise HTTPException(400, f"Vector tail length exceeds the backbone sequence's length ({len(backbone)}bp)")
        # The backbone is linearized at the insertion site: its own END sits
        # against the upstream arm's start, its own START sits against the
        # downstream arm's end (same backbone plays both outer seams) — so
        # each outer primer's tail is a copy of the backbone's matching end,
        # exactly like a Junction Primers pair, letting the donor PCR
        # product and the backbone PCR product be fused by Gibson Assembly.
        forward_tail = backbone[-tail_len:]
        reverse_tail = str(Seq(backbone[:tail_len]).reverse_complement())
    forward = (forward_tail or "") + forward_binding
    reverse = (reverse_tail or "") + reverse_binding

    outer = {
        "forward_primer": forward,
        "reverse_primer": reverse,
        "forward_length_bp": len(forward),
        "reverse_length_bp": len(reverse),
        "forward_tm": forward_tm,
        "reverse_tm": reverse_tm,
        "anneal_at": anneal_at,
        "primer_conc_nM": primer_conc_nM,
        "polymerase_description": poly_option["description"] if poly_option else payload.polymerase,
        "forward_tail": forward_tail,
        "forward_binding": forward_binding if backbone else None,
        "reverse_tail": reverse_tail,
        "reverse_binding": reverse_binding if backbone else None,
        "warnings": warnings,
    }
    run.homology_arms = {**arms, "outer_primers": outer}
    _replace_auto_primers(run, "outer", [
        ("Upstream Forward Primer", forward, "outer_fwd"),
        ("Downstream Reverse Primer", reverse, "outer_rev"),
    ])
    return OuterPrimersOut(**outer)


@router.post("/junction-primers", response_model=JunctionPrimersOut)
def build_junction_primers(run_id: str, payload: JunctionPrimersIn):
    """Designs a junction/overlap primer pair (like H742/H743) at EVERY seam
    along [upstream arm] -> [insert part(s), if any] -> [downstream arm], for
    fusing them via overlap-extension PCR / Gibson Assembly — each primer's
    tail is a copy of the OTHER segment's end, not something that binds the
    template. A knock-out (or a knock-in with no insert) has exactly one seam,
    matching the old single-pair behavior; a multi-part insert (e.g. promoter
    + gene + terminator) gets one seam per boundary — verified against a real
    donor plasmid's own primer set ("C11 ERV29 ... Homology for rad52"),
    which has a distinct junction pair at each of those boundaries."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")

    segments = [("Upstream arm", arms["upstream_arm"])]
    if arms.get("insert_parts"):
        segments += [(p["name"], p["sequence"]) for p in arms["insert_parts"]]
    elif arms.get("insert_sequence"):
        segments.append(("Insert", arms["insert_sequence"]))
    segments.append(("Downstream arm", arms["downstream_arm"]))

    fwd_tail_len, rev_tail_len = payload.forward_tail_length_bp, payload.reverse_tail_length_bp

    use_tm_target = payload.target_tm_min is not None and payload.target_tm_max is not None
    if use_tm_target and payload.target_tm_min > payload.target_tm_max:
        raise HTTPException(400, "target_tm_min must be <= target_tm_max")
    try:
        primer_conc_nM = payload.primer_conc_nM if payload.primer_conc_nM is not None else \
            tm_service.POLYMERASES[payload.polymerase]["conc"]
    except KeyError:
        raise HTTPException(400, f"Unknown polymerase '{payload.polymerase}'")

    pairs = []
    for (left_name, left_seq), (right_name, right_seq) in zip(segments, segments[1:]):
        if fwd_tail_len > len(left_seq):
            raise HTTPException(400, f"Forward tail length exceeds {left_name}'s length ({len(left_seq)}bp)")
        if rev_tail_len > len(right_seq):
            raise HTTPException(400, f"Reverse tail length exceeds {right_name}'s length ({len(right_seq)}bp)")

        seam = f"{left_name} → {right_name}"
        if use_tm_target:
            try:
                fwd_bind_len, forward_tm, fwd_clamp_ok = tm_service.find_length_for_tm(
                    lambda n: right_seq[:n], _AUTO_TM_MIN_LEN, min(_AUTO_TM_MAX_LEN, len(right_seq)),
                    payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
                    require_gc_clamp=True,
                )
                rev_bind_len, reverse_tm, rev_clamp_ok = tm_service.find_length_for_tm(
                    lambda n: left_seq[-n:], _AUTO_TM_MIN_LEN, min(_AUTO_TM_MAX_LEN, len(left_seq)),
                    payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
                    require_gc_clamp=True, clamp_from_start=True,
                )
            except ValueError as e:
                raise HTTPException(400, f"{seam}: {e}")
        else:
            fwd_bind_len, rev_bind_len = payload.forward_binding_length_bp, payload.reverse_binding_length_bp
            if fwd_bind_len > len(right_seq):
                raise HTTPException(400, f"Forward binding length exceeds {right_name}'s length ({len(right_seq)}bp)")
            if rev_bind_len > len(left_seq):
                raise HTTPException(400, f"Reverse binding length exceeds {left_name}'s length ({len(left_seq)}bp)")
            forward_tm = reverse_tm = None
            fwd_clamp_ok = tm_service.gc_clamp_ok(right_seq[:fwd_bind_len])
            rev_clamp_ok = tm_service.gc_clamp_ok(left_seq[-rev_bind_len:], from_start=True)

        forward_tail = left_seq[-fwd_tail_len:]
        forward_binding = right_seq[:fwd_bind_len]
        reverse_tail = str(Seq(right_seq[:rev_tail_len]).reverse_complement())
        reverse_binding = str(Seq(left_seq[-rev_bind_len:]).reverse_complement())
        forward_primer = forward_tail + forward_binding
        reverse_primer = reverse_tail + reverse_binding

        pair_warnings = []
        if not fwd_clamp_ok:
            pair_warnings.append("Forward primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")
        if not rev_clamp_ok:
            pair_warnings.append("Reverse primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")

        pairs.append({
            "seam_name": seam,
            "forward_primer": forward_primer,
            "forward_tail": forward_tail,
            "forward_binding": forward_binding,
            "forward_tail_length_bp": fwd_tail_len,
            "forward_binding_length_bp": fwd_bind_len,
            "forward_tm": forward_tm,
            "reverse_primer": reverse_primer,
            "reverse_tail": reverse_tail,
            "reverse_binding": reverse_binding,
            "reverse_tail_length_bp": rev_tail_len,
            "reverse_binding_length_bp": rev_bind_len,
            "reverse_tm": reverse_tm,
            "warnings": pair_warnings,
        })

    poly_option = next((o for o in tm_service.polymerase_options() if o["key"] == payload.polymerase), None)
    junction = {
        "pairs": pairs,
        "primer_conc_nM": primer_conc_nM,
        "polymerase_description": poly_option["description"] if poly_option else payload.polymerase,
    }
    run.homology_arms = {**arms, "junction_primers": junction}
    junction_entries = []
    for i, pair in enumerate(pairs):
        junction_entries.append((f"Downstream Forward ({pair['seam_name']})", pair["forward_primer"], f"junction_fwd_{i}"))
        junction_entries.append((f"Upstream Reverse ({pair['seam_name']})", pair["reverse_primer"], f"junction_rev_{i}"))
    _replace_auto_primers(run, "junction", junction_entries)
    return JunctionPrimersOut(**junction)


@router.post("/confirmation-primers", response_model=ConfirmationPrimersOut)
def build_confirmation_primers(run_id: str, payload: ConfirmationPrimersIn):
    """Designs the outer genotyping/confirmation primer pair (like H745/
    H746) — sitting a user-chosen distance OUTSIDE each homology arm's own
    boundary, in native genomic sequence unaffected by the edit itself, so
    the resulting amplicon size differs between the WT and edited allele.
    Fixed mode takes an exact offset and length for each side. Target-Tm
    mode instead lets BOTH the offset (searched across a min/max range,
    preferring the larger/safer distance) and the length float freely
    (NEB nearest-neighbor math, same engine as Step 7/Outer/Junction
    Primers) until a combination is found whose Tm lands in
    [target_tm_min, target_tm_max] and passes the GC-clamp rule."""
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

    use_tm_target = payload.target_tm_min is not None and payload.target_tm_max is not None
    if use_tm_target:
        if payload.target_tm_min > payload.target_tm_max:
            raise HTTPException(400, "target_tm_min must be <= target_tm_max")
        if payload.forward_offset_min_bp > payload.forward_offset_max_bp:
            raise HTTPException(400, "forward_offset_min_bp must be <= forward_offset_max_bp")
        if payload.reverse_offset_min_bp > payload.reverse_offset_max_bp:
            raise HTTPException(400, "reverse_offset_min_bp must be <= reverse_offset_max_bp")
    try:
        primer_conc_nM = payload.primer_conc_nM if payload.primer_conc_nM is not None else \
            tm_service.POLYMERASES[payload.polymerase]["conc"]
    except KeyError:
        raise HTTPException(400, f"Unknown polymerase '{payload.polymerase}'")

    # Fetch enough padding to cover the worst case: the largest offset this
    # request could ever need, plus the longest primer it could ever need,
    # plus _DONOR_MARGIN_BP extra — that last bit is never used for the
    # primer windows themselves, only so the donor construct's own skeleton
    # (below) can always be extended out to offset + _DONOR_MARGIN_BP on
    # each side regardless of how short the actual primer/offset turn out
    # to be.
    fwd_offset_ceiling = payload.forward_offset_max_bp if use_tm_target else payload.forward_offset_bp
    rev_offset_ceiling = payload.reverse_offset_max_bp if use_tm_target else payload.reverse_offset_bp
    fwd_cap = _AUTO_TM_MAX_LEN if use_tm_target else payload.forward_primer_length_bp
    rev_cap = _AUTO_TM_MAX_LEN if use_tm_target else payload.reverse_primer_length_bp
    fwd_extra = fwd_offset_ceiling + fwd_cap + _DONOR_MARGIN_BP
    rev_extra = rev_offset_ceiling + rev_cap + _DONOR_MARGIN_BP
    upstream_bp = arms["upstream_len"] + fwd_extra
    downstream_bp = arms["downstream_len"] + rev_extra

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

    ext_up, ext_down = extended["upstream_arm"], extended["downstream_arm"]
    if len(ext_up) < fwd_extra or len(ext_down) < rev_extra:
        raise HTTPException(400, "Ran off the end of the genomic record — reduce the offset/offset range or primer length")

    # Forward primer's 3' end (the biologically critical end) sits at
    # exactly `offset` bp outside the arm — only the far (5') end moves as
    # length grows.
    def _forward_window(offset, n):
        return ext_up[fwd_extra - offset - n: fwd_extra - offset]

    # Reverse primer's TEMPLATE window (before reverse-complementing): its
    # 3' end after revcomp is the window's START, at exactly `offset` bp
    # outside the arm — hence from_start=True below, same convention as
    # Outer/Junction Primers' reverse side.
    def _reverse_window(offset, n):
        return ext_down[arms["downstream_len"] + offset: arms["downstream_len"] + offset + n]

    if use_tm_target:
        try:
            fwd_offset, fwd_len, _, fwd_clamp_ok = _search_offset_and_length(
                _forward_window, payload.forward_offset_min_bp, payload.forward_offset_max_bp,
                _AUTO_TM_MIN_LEN, _AUTO_TM_MAX_LEN,
                payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
            )
            rev_offset, rev_len, _, rev_clamp_ok = _search_offset_and_length(
                _reverse_window, payload.reverse_offset_min_bp, payload.reverse_offset_max_bp,
                _AUTO_TM_MIN_LEN, _AUTO_TM_MAX_LEN,
                payload.polymerase, primer_conc_nM, payload.target_tm_min, payload.target_tm_max,
                clamp_from_start=True,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        fwd_offset, rev_offset = payload.forward_offset_bp, payload.reverse_offset_bp
        fwd_len, rev_len = payload.forward_primer_length_bp, payload.reverse_primer_length_bp
        fwd_clamp_ok = tm_service.gc_clamp_ok(_forward_window(fwd_offset, fwd_len))
        rev_clamp_ok = tm_service.gc_clamp_ok(_reverse_window(rev_offset, rev_len), from_start=True)

    forward_primer = _forward_window(fwd_offset, fwd_len)
    reverse_template = _reverse_window(rev_offset, rev_len)
    reverse_primer = str(Seq(reverse_template).reverse_complement())

    conf_warnings = []
    if not fwd_clamp_ok:
        conf_warnings.append("Forward primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")
    if not rev_clamp_ok:
        conf_warnings.append("Reverse primer doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")

    # Tm/Ta are always reported (same as Outer Primers) regardless of mode —
    # useful to see even in fixed-length mode, not just when auto-picked.
    anneal_at, forward_tm, reverse_tm = tm_service._ta_at_conc(
        forward_primer, reverse_primer, payload.polymerase, primer_conc_nM,
    )

    poly_option = next((o for o in tm_service.polymerase_options() if o["key"] == payload.polymerase), None)
    confirmation = {
        "forward_primer": forward_primer,
        "reverse_primer": reverse_primer,
        "forward_offset_bp": fwd_offset,
        "forward_primer_length_bp": fwd_len,
        "forward_tm": forward_tm,
        "reverse_offset_bp": rev_offset,
        "reverse_primer_length_bp": rev_len,
        "reverse_tm": reverse_tm,
        "anneal_at": anneal_at,
        "primer_conc_nM": primer_conc_nM,
        "polymerase_description": poly_option["description"] if poly_option else payload.polymerase,
        "warnings": conf_warnings,
    }

    # Extends the donor skeleton past each arm's own boundary by that side's
    # actual confirmation-primer offset + primer length + _DONOR_MARGIN_BP,
    # so the primer itself (plus a little buffer past it) is genuinely part
    # of the built donor construct and can be located/annotated in it —
    # sliced straight out of the same extended fetch already pulled above,
    # never a fresh one. Must include the primer's own length here (not just
    # the offset) or a primer longer than _DONOR_MARGIN_BP falls partly
    # outside this margin and can't be found/annotated in the built file.
    # Kept as its own field (not merged into upstream_arm/downstream_arm
    # themselves) since build_donor_genbank_file only adds these as separate
    # "offset region" segments when there's no vector backbone (this native
    # genomic flanking sequence has no business inside an otherwise-circular
    # vector construct — see there).
    upstream_margin = ext_up[fwd_extra - (fwd_offset + fwd_len + _DONOR_MARGIN_BP): fwd_extra]
    downstream_margin = ext_down[arms["downstream_len"]: arms["downstream_len"] + rev_offset + rev_len + _DONOR_MARGIN_BP]

    # full_donor_sequence itself is deliberately left untouched — it's the
    # OUTER-primer PCR product's own substrate (see sop_service.py's
    # "Expected amplicon size"), which the outer primers don't actually
    # amplify any further than the arms themselves; these margins are a
    # separate, dedicated pair of fields instead (see build_donor_genbank_file).
    run.homology_arms = {
        **arms, "confirmation_primers": confirmation,
        "confirmation_upstream_margin": upstream_margin,
        "confirmation_downstream_margin": downstream_margin,
    }
    _replace_auto_primers(run, "confirmation", [
        ("Locus Specific Forward Primer", forward_primer, "confirmation_fwd"),
        ("Locus Specific Reverse Primer", reverse_primer, "confirmation_rev"),
    ])
    return ConfirmationPrimersOut(**confirmation)


@router.get("/snapgene")
def download_donor_snapgene(run_id: str):
    """A GenBank (.gb) file for this run's full donor construct — the
    arm/insert/backbone segments as named features and every Outer/Junction
    primer actually designed for it annotated with its real binding site.
    Written as plain GenBank rather than SnapGene's own binary .dna blocks
    so that restriction-enzyme cut sites are always computed live from the
    sequence when opened, instead of relying on a precomputed cache block a
    from-scratch file has no way to populate."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms or not arms.get("full_donor_sequence"):
        raise HTTPException(400, "Build the full donor construct first")

    data = donor_snapgene_service.build_donor_genbank_file(arms, primer_set=run.primer_set)
    return Response(
        content=data,
        media_type="chemical/seq-na-genbank",
        headers={"Content-Disposition": 'attachment; filename="Donor_Construct.gb"'},
    )


@router.get("", response_model=Optional[HomologyArmsOut])
def get_homology_arms(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return HomologyArmsOut(**run.homology_arms) if run.homology_arms else None


@router.patch("", response_model=HomologyArmsOut)
def patch_homology_arms(run_id: str, payload: HomologyArmPatchIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    arms = run.homology_arms
    if not arms:
        raise HTTPException(400, "Build the homology arms first")

    updated = dict(arms)
    if payload.upstream_arm_name is not None:
        updated["upstream_arm_name"] = payload.upstream_arm_name.strip() or "Upstream homology arm"
    if payload.downstream_arm_name is not None:
        updated["downstream_arm_name"] = payload.downstream_arm_name.strip() or "Downstream homology arm"

    arm_edited = False
    if payload.upstream_arm is not None:
        seq = payload.upstream_arm.strip().upper()
        if not seq:
            raise HTTPException(400, "Upstream arm sequence can't be empty")
        updated["upstream_arm"], updated["upstream_len"] = seq, len(seq)
        arm_edited = True
    if payload.downstream_arm is not None:
        seq = payload.downstream_arm.strip().upper()
        if not seq:
            raise HTTPException(400, "Downstream arm sequence can't be empty")
        updated["downstream_arm"], updated["downstream_len"] = seq, len(seq)
        arm_edited = True

    if arm_edited:
        # Keep the saved full-donor sequence consistent with the (now
        # hand-edited) arm(s) — same arm+insert+arm assembly build_homology_arms
        # itself uses.
        updated["full_donor_sequence"] = updated["upstream_arm"] + (updated.get("insert_sequence") or "") + updated["downstream_arm"]

    run.homology_arms = updated
    return HomologyArmsOut(**updated)
