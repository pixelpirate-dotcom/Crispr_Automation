import re

from fastapi import APIRouter, HTTPException, Response

from .. import store
from ..schemas import SnapGeneBuildIn
from ..services import snapgene_service

router = APIRouter(prefix="/api/snapgene", tags=["snapgene"])


@router.post("/build")
def build(payload: SnapGeneBuildIn):
    try:
        if payload.nuclease_family == "Cas9":
            data = snapgene_service.build_cas9_dna_file(payload.protospacer, payload.guide_name, payload.antibiotic)
        else:
            data = snapgene_service.build_dna_file(payload.protospacer, payload.guide_name, payload.antibiotic)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))

    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", payload.guide_name).strip("_") or "gRNA"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.dna"'},
    )


@router.post("/build-genbank")
def build_genbank(payload: SnapGeneBuildIn):
    """Same guide/antibiotic build as /build, but as plain GenBank text —
    for the in-app Vector Viewer, which can't read this app's generated .dna
    files. Both Cas9 and Cpf1 have their own GenBank template for this."""
    primers = None
    if payload.run_id:
        try:
            run = store.get(payload.run_id)
        except KeyError:
            raise HTTPException(404, "Run not found")
        if run.primer_set:
            primers = [{"name": p["name"], "sequence": p["sequence"]} for p in run.primer_set]

    try:
        if payload.nuclease_family == "Cas9":
            data = snapgene_service.build_cas9_genbank_file(payload.protospacer, payload.guide_name, payload.antibiotic, primers)
        else:
            data = snapgene_service.build_cpf1_genbank_file(payload.protospacer, payload.guide_name, payload.antibiotic, primers)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return Response(content=data, media_type="chemical/seq-na-genbank")


@router.get("/templates")
def list_templates():
    """Templates the Vector Viewer's own "Template" picker can load
    directly, independent of building a cassette."""
    return snapgene_service.list_viewer_templates()


@router.get("/templates/{key}")
def get_template(key: str):
    try:
        text = snapgene_service.load_viewer_template_genbank_text(key)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return Response(content=text, media_type="chemical/seq-na-genbank")
