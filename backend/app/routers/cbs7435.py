from fastapi import APIRouter, HTTPException

from ..schemas import Cbs7435SearchIn, Cbs7435SearchOut
from ..services import cbs7435_service, ncbi_service

router = APIRouter(prefix="/api/cbs7435", tags=["cbs7435"])


@router.post("/search", response_model=Cbs7435SearchOut)
def search(payload: Cbs7435SearchIn):
    seq = payload.sequence.strip()
    if not seq:
        raise HTTPException(400, "Sequence is required")

    try:
        match = cbs7435_service.find_in_cbs7435(seq, payload.min_identity_pct)
        if not match:
            return Cbs7435SearchOut(found=False)
        gene_info = ncbi_service.resolve_gene_at_location(match["accession"], match["start"], match["end"])
    except Exception as e:
        raise HTTPException(502, f"CBS 7435 search failed: {e}")

    return Cbs7435SearchOut(
        found=True,
        accession=match["accession"], chromosome=match["chromosome"], strand=match["strand"],
        start=match["start"], end=match["end"],
        identity_pct=match["identity_pct"], coverage_pct=match["coverage_pct"],
        gene_symbol=gene_info["gene_symbol"], locus_tag=gene_info["locus_tag"], gene_id=gene_info["gene_id"],
    )
