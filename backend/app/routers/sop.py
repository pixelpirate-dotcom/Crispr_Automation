from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from .. import store
from ..services import sop_service

router = APIRouter(prefix="/api/runs/{run_id}/sop", tags=["sop"])


@router.get("/preview", response_class=HTMLResponse)
def preview_sop(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return HTMLResponse(sop_service.render_sop_html(run))


@router.get("/download")
def download_sop(run_id: str, request: Request):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    pdf_bytes = sop_service.render_sop_pdf(run, str(request.base_url))
    filename = f"SOP_{run.project_code or run.run_id}.pdf".replace(" ", "_")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
