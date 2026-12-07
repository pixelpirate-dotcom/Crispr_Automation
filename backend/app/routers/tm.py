import uuid
from typing import List

from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import PolymeraseOption, TmBuildIn, TmBuildOut
from ..services import tm_service

router = APIRouter(prefix="/api", tags=["tm"])


@router.get("/tm/polymerases", response_model=List[PolymeraseOption])
def polymerases():
    return tm_service.polymerase_options()


@router.get("/runs/{run_id}/tm", response_model=List[TmBuildOut])
def list_tm_results(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return [TmBuildOut(**r) for r in run.tm_results]


@router.post("/runs/{run_id}/tm", response_model=TmBuildOut)
def build_tm(run_id: str, payload: TmBuildIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    try:
        result = tm_service.compute_tm(
            payload.primer1, payload.primer2, payload.polymerase, payload.primer_conc_nM
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except KeyError:
        raise HTTPException(400, f"Unknown polymerase '{payload.polymerase}'")

    poly_option = next((o for o in tm_service.polymerase_options() if o["key"] == payload.polymerase), None)
    used_conc = payload.primer_conc_nM if payload.primer_conc_nM is not None else (
        poly_option["primer_conc_nM"] if poly_option else None
    )

    out = TmBuildOut(
        id=uuid.uuid4().hex[:12],
        anneal_at=result["ta"],
        primer1_length=result["fwd_length"],
        primer1_gc=result["gc_fwd"],
        primer1_tm=result["fwd_tm"],
        primer2_length=result["rev_length"],
        primer2_gc=result["gc_rev"],
        primer2_tm=result["rev_tm"],
        compatible=result["compatible"],
        warnings=result["warnings"],
        primer_conc_nM=used_conc,
        polymerase_description=poly_option["description"] if poly_option else payload.polymerase,
        primer1_label=payload.primer1_label,
        primer2_label=payload.primer2_label,
        slot_key=payload.slot_key,
    )

    # Recalculating the same Step 7 box (same slot_key) replaces its own
    # entry in place instead of piling up a new SOP table row every click.
    existing_idx = next(
        (i for i, r in enumerate(run.tm_results) if payload.slot_key and r.get("slot_key") == payload.slot_key),
        None,
    )
    if existing_idx is not None:
        run.tm_results[existing_idx] = out.model_dump()
    else:
        run.tm_results.append(out.model_dump())
    return out
