from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from .. import store
from ..services import sop_service

router = APIRouter(prefix="/api/runs/{run_id}/sop", tags=["sop"])

_RENDERERS = {
    "grna": sop_service.render_grna_sop_html,
    "homology": sop_service.render_homology_sop_html,
}


@router.get("/{kind}/preview", response_class=HTMLResponse)
def preview_sop(run_id: str, kind: str):
    if kind not in _RENDERERS:
        raise HTTPException(404, f"Unknown SOP kind '{kind}'")
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return HTMLResponse(_RENDERERS[kind](run))


@router.get("/{kind}/download")
def download_sop(run_id: str, kind: str, request: Request):
    if kind not in _RENDERERS:
        raise HTTPException(404, f"Unknown SOP kind '{kind}'")
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    pdf_bytes = sop_service.render_sop_pdf(run, kind, str(request.base_url))
    filename = f"SOP_{kind}_{run.project_code or run.run_id}.pdf".replace(" ", "_")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
