import uuid

from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import PrimerBuildIn, PrimerBuildOut
from ..services import cassette_service

router = APIRouter(prefix="/api/runs/{run_id}/primer", tags=["primer"])


@router.post("", response_model=PrimerBuildOut)
def build_primer(run_id: str, payload: PrimerBuildIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    if run.nuclease_family != "Cpf1":
        raise HTTPException(
            400,
            "Primer designing only supports Cpf1 (Magenta 2) — the Direct Repeat/HDV "
            "junction design is specific to the PRISM-2 cassette.",
        )

    grna = payload.sequence.upper().strip()
    if len(grna) != 23:
        raise HTTPException(400, f"Guide must be exactly 23bp, got {len(grna)}")

    forward, reverse, grna_specific = cassette_service.build_cpf1_primers(grna)

    # Re-running Step 4 (e.g. for a different guide) replaces the previous
    # auto-generated entries — manually-added ones (B101, B945, ...) are untouched.
    run.primer_set = [p for p in run.primer_set if p["source"] != "auto"]
    run.primer_set.extend([
        {"id": uuid.uuid4().hex[:12], "name": "Forward Primer", "sequence": forward, "source": "auto"},
        {"id": uuid.uuid4().hex[:12], "name": "Reverse Primer", "sequence": reverse, "source": "auto"},
        {"id": uuid.uuid4().hex[:12], "name": "gRNA Specific Primer", "sequence": grna_specific, "source": "auto"},
    ])

    out = PrimerBuildOut(
        grna=grna, forward_primer=forward, reverse_primer=reverse, grna_specific_primer=grna_specific
    )
    run.primer_result = out.model_dump()
    return out
