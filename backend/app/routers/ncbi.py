from typing import List, Optional

import requests
from fastapi import APIRouter, HTTPException

from ..schemas import (
    GeneAtLocationOut,
    NcbiBlastHit,
    NcbiBlastStatusOut,
    NcbiBlastSubmitIn,
    NcbiBlastSubmitOut,
    NcbiFetchOut,
    NcbiGeneIdForAccessionOut,
    NcbiProteinForGeneOut,
    NcbiSearchCandidate,
)
from ..services import ncbi_service

router = APIRouter(prefix="/api/ncbi", tags=["ncbi"])


def _wrap(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach NCBI: {e}")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/fetch", response_model=NcbiFetchOut)
def fetch(accession: str, seq_start: Optional[int] = None, seq_stop: Optional[int] = None):
    return _wrap(ncbi_service.fetch_by_accession, accession, seq_start, seq_stop)


@router.get("/gene-id-for-accession", response_model=NcbiGeneIdForAccessionOut)
def gene_id_for_accession(accession: str):
    return {"gene_id": _wrap(ncbi_service.link_accession_to_gene_id, accession)}


@router.get("/search", response_model=List[NcbiSearchCandidate])
def search(term: str, organism: Optional[str] = None):
    return _wrap(ncbi_service.search_gene, term, organism)


@router.get("/gene/{gene_id}", response_model=NcbiFetchOut)
def fetch_gene(gene_id: str, flank_bp: int = 0):
    return _wrap(ncbi_service.fetch_by_gene_id, gene_id, flank_bp)


@router.get("/protein-for-gene/{gene_id}", response_model=NcbiProteinForGeneOut)
def protein_for_gene(gene_id: str):
    result = _wrap(ncbi_service.fetch_protein_for_gene_id, gene_id)
    return result or {}


@router.get("/protein-at-location", response_model=NcbiProteinForGeneOut)
def protein_at_location(accession: str, start: int, end: int):
    result = _wrap(ncbi_service.fetch_cds_translation_at_location, accession, start, end)
    return result or {}


@router.post("/blast/submit", response_model=NcbiBlastSubmitOut)
def blast_submit(payload: NcbiBlastSubmitIn):
    seq = payload.sequence.strip()
    if not seq:
        raise HTTPException(400, "Sequence is required")
    return _wrap(ncbi_service.blast_submit, seq, "blastn", "nt", payload.entrez_query)


@router.get("/gene-at-location", response_model=GeneAtLocationOut)
def gene_at_location(accession: str, start: int, stop: int):
    return _wrap(ncbi_service.resolve_gene_at_location, accession, start, stop)


@router.get("/blast/status/{rid}", response_model=NcbiBlastStatusOut)
def blast_status(rid: str):
    return {"status": _wrap(ncbi_service.blast_status, rid)}


@router.get("/blast/results/{rid}", response_model=List[NcbiBlastHit])
def blast_results(rid: str):
    return _wrap(ncbi_service.blast_results, rid)
