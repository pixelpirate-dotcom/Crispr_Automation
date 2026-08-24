import re

from fastapi import APIRouter, HTTPException, Response

from ..schemas import SnapGeneBuildIn
from ..services import snapgene_service

router = APIRouter(prefix="/api/snapgene", tags=["snapgene"])


@router.post("/build")
def build(payload: SnapGeneBuildIn):
    try:
        data = snapgene_service.build_dna_file(payload.protospacer, payload.guide_name)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))

    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", payload.guide_name).strip("_") or "gRNA"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.dna"'},
    )
