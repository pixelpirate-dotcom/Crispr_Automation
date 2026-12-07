import uuid

from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import PrimerBuildIn, PrimerBuildOut
from ..services import cassette_service, tm_service

router = APIRouter(prefix="/api/runs/{run_id}/primer", tags=["primer"])


@router.post("", response_model=PrimerBuildOut)
def build_primer(run_id: str, payload: PrimerBuildIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    grna = payload.sequence.upper().strip()
    if run.nuclease_family == "Cas9":
        if len(grna) != 20:
            raise HTTPException(400, f"Guide must be exactly 20bp for Cas9, got {len(grna)}")
        try:
            conc = payload.primer_conc_nM if payload.primer_conc_nM is not None else \
                tm_service.POLYMERASES[payload.polymerase]["conc"]
        except KeyError:
            raise HTTPException(400, f"Unknown polymerase '{payload.polymerase}'")
        try:
            forward, reverse, grna_specific, grna_specific_tm = cassette_service.build_cas9_primers(
                grna, payload.target_tm_min, payload.target_tm_max, payload.polymerase, conc,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        if len(grna) != 23:
            raise HTTPException(400, f"Guide must be exactly 23bp for Cpf1, got {len(grna)}")
        forward, reverse, grna_specific, grna_specific_tm = cassette_service.build_cpf1_primers(grna)

    third_name = "Confirmation Primer" if run.nuclease_family == "Cas9" else "gRNA Specific Primer"

    forward_tail = forward_binding = reverse_tail = reverse_binding = None
    if run.nuclease_family == "Cas9":
        forward_tail = cassette_service.HH_FIXED[-cassette_service.CAS9_FWD_HH_ANCHOR_LEN:] + grna
        forward_binding = cassette_service.SCAFFOLD[:cassette_service.CAS9_FWD_SCAFFOLD_ANCHOR_LEN]
        htx1_anchor_len = cassette_service.CAS9_REV_HTX1_ANCHOR_LEN
        reverse_tail = reverse[:-htx1_anchor_len]
        reverse_binding = reverse[-htx1_anchor_len:]
    else:
        # Cpf1's forward primer is Direct Repeat + protospacer + a fixed 15bp
        # suffix (CPF1_FWD_PRIMER_SUFFIX) anchoring back into the constant
        # HDV region — only that suffix actually anneals to already-present
        # template regardless of which guide is used, so Step 7 should default
        # to just that, same "binding region only" idea as Cas9's split above.
        # Reverse is already the same fixed sequence for every guide, so it's
        # left as a plain full-primer prefill (no tail/binding split needed).
        suffix_len = len(cassette_service.CPF1_FWD_PRIMER_SUFFIX)
        forward_tail = forward[:-suffix_len]
        forward_binding = forward[-suffix_len:]

    # Forward/reverse are always fixed by the cassette template's flanking
    # sequences (no length to grow/shrink) — only the Cas9 Confirmation
    # Primer's 5' anchor can grow, and only in target-Tm mode — so we can
    # otherwise only warn when the GC-clamp rule isn't met, not enforce it.
    warnings = []
    for label, seq in (("Forward primer", forward), ("Reverse primer", reverse), (third_name, grna_specific)):
        if not tm_service.gc_clamp_ok(seq):
            warnings.append(f"{label} doesn't meet the GC-clamp rule (3' base G/C, last 5bp >=30% GC).")

    # Re-running Step 4 (e.g. for a different guide) replaces this
    # designer's OWN previous entries (category "cassette") — manually-added
    # ones, and auto entries from Step 9's Outer/Junction/Confirmation
    # designers (different categories), are untouched.
    run.primer_set = [p for p in run.primer_set if p.get("category") != "cassette"]
    run.primer_set.extend([
        {"id": uuid.uuid4().hex[:12], "name": "Forward Primer", "sequence": forward, "source": "auto", "category": "cassette", "role": "forward"},
        {"id": uuid.uuid4().hex[:12], "name": "Reverse Primer", "sequence": reverse, "source": "auto", "category": "cassette", "role": "reverse"},
        {"id": uuid.uuid4().hex[:12], "name": third_name, "sequence": grna_specific, "source": "auto", "category": "cassette", "role": "confirmation"},
    ])

    out = PrimerBuildOut(
        grna=grna, forward_primer=forward, reverse_primer=reverse, grna_specific_primer=grna_specific,
        grna_specific_tm=grna_specific_tm, forward_tail=forward_tail, forward_binding=forward_binding,
        reverse_tail=reverse_tail, reverse_binding=reverse_binding, warnings=warnings,
    )
    run.primer_result = out.model_dump()
    return out
