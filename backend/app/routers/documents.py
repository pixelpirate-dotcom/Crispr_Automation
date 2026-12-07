import os
import uuid
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import store
from ..schemas import DocumentOut
from ..services import idt_extract_service, mhtml_service

router = APIRouter(prefix="/api/runs/{run_id}/documents", tags=["documents"])


def _to_out(run_id: str, entry: dict) -> DocumentOut:
    return DocumentOut(
        id=entry["id"],
        caption=entry["caption"],
        source_filename=entry["source_filename"],
        url=f"/api/runs/{run_id}/documents/{entry['id']}",
        has_idt_data=bool(entry.get("idt_data")),
        primer_slot=entry.get("primer_slot", ""),
    )


@router.post("", response_model=DocumentOut)
async def upload_document(
    run_id: str, file: UploadFile = File(...), caption: str = Form(""), primer_slot: str = Form("")
):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    if not (file.filename or "").lower().endswith((".mhtml", ".mht")):
        raise HTTPException(400, "Only .mhtml/.mht page snapshots are supported right now")

    raw = await file.read()
    try:
        pdf_bytes = mhtml_service.mhtml_to_pdf_bytes(raw)
    except Exception as e:
        raise HTTPException(400, f"Could not convert this .mhtml file to PDF: {e}")

    # Best-effort: pull real IDT OligoAnalyzer values (GC%, Tm, hairpin,
    # dimers) out of the same file, so the SOP can show native tables
    # instead of just linking out to the converted PDF. Never blocks the
    # upload if this fails or the page isn't an IDT OligoAnalyzer result.
    try:
        idt_data = idt_extract_service.extract_idt_data(raw)
    except Exception:
        idt_data = {}

    documents_dir = os.path.join(run.run_dir, "documents")
    os.makedirs(documents_dir, exist_ok=True)

    doc_id = uuid.uuid4().hex[:12]
    filename = f"{doc_id}.pdf"
    with open(os.path.join(documents_dir, filename), "wb") as f:
        f.write(pdf_bytes)

    entry = {
        "id": doc_id,
        "filename": filename,
        "source_filename": file.filename or "upload.mhtml",
        "caption": caption,
        "primer_slot": primer_slot,
        "idt_data": idt_data,
    }
    run.documents.append(entry)

    return _to_out(run_id, entry)


@router.get("", response_model=List[DocumentOut])
def list_documents(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    return [_to_out(run_id, d) for d in run.documents]


@router.get("/{document_id}")
def get_document(run_id: str, document_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((d for d in run.documents if d["id"] == document_id), None)
    if entry is None:
        raise HTTPException(404, "Document not found")

    path = os.path.join(run.run_dir, "documents", entry["filename"])
    if not os.path.exists(path):
        raise HTTPException(404, "Document file missing")

    return FileResponse(path, media_type="application/pdf")


@router.delete("/{document_id}")
def delete_document(run_id: str, document_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((d for d in run.documents if d["id"] == document_id), None)
    if entry is None:
        raise HTTPException(404, "Document not found")

    path = os.path.join(run.run_dir, "documents", entry["filename"])
    if os.path.exists(path):
        os.remove(path)
    run.documents.remove(entry)
    return {"status": "deleted"}
