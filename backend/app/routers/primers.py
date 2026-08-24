import uuid
from typing import List

from fastapi import APIRouter, HTTPException

from .. import store
from ..schemas import AddPrimerIn, PrimerSetItem, RenamePrimerIn

router = APIRouter(prefix="/api/runs/{run_id}/primers", tags=["primers"])


@router.get("", response_model=List[PrimerSetItem])
def list_primers(run_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")
    return [PrimerSetItem(**p) for p in run.primer_set]


@router.post("", response_model=PrimerSetItem)
def add_primer(run_id: str, payload: AddPrimerIn):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    name = payload.name.strip()
    sequence = payload.sequence.strip().upper()
    if not name:
        raise HTTPException(400, "Primer name is required")
    if not sequence:
        raise HTTPException(400, "Primer sequence is required")

    entry = {"id": uuid.uuid4().hex[:12], "name": name, "sequence": sequence, "source": "manual"}
    run.primer_set.append(entry)
    return PrimerSetItem(**entry)


@router.patch("/{primer_id}", response_model=PrimerSetItem)
def update_primer(run_id: str, primer_id: str, payload: RenamePrimerIn):
    """Renames a primer and/or updates its sequence (e.g. toggling the gRNA
    Specific Primer between the guide as-is and its reverse complement)."""
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((p for p in run.primer_set if p["id"] == primer_id), None)
    if entry is None:
        raise HTTPException(404, "Primer not found")

    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(400, "Primer name is required")
        entry["name"] = name

    if payload.sequence is not None:
        sequence = payload.sequence.strip().upper()
        if not sequence:
            raise HTTPException(400, "Primer sequence is required")
        entry["sequence"] = sequence

    return PrimerSetItem(**entry)


@router.delete("/{primer_id}")
def delete_primer(run_id: str, primer_id: str):
    try:
        run = store.get(run_id)
    except KeyError:
        raise HTTPException(404, "Run not found")

    entry = next((p for p in run.primer_set if p["id"] == primer_id), None)
    if entry is None:
        raise HTTPException(404, "Primer not found")
    if entry["source"] != "manual":
        raise HTTPException(400, "Only manually-added primers can be removed")

    run.primer_set.remove(entry)
    return {"status": "deleted"}
